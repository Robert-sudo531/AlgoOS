"""Bounded persistent cache plus per-job snapshots that survive eviction."""

from __future__ import annotations

import contextvars
import os
import tempfile
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from algoos_data.object_store import ObjectStore, hex_of

CACHE_JOB_API = 1


class CacheError(RuntimeError):
    pass


CATEGORY_SUFFIX = {"bin": "", "bundle": ".zip", "checker": ".bin", "input": ".in", "answer": ".out", "output": ".out"}
CATEGORY_PREFIX = {
    "bin": "bin",
    "bundle": "tests",
    "checker": "checker",
    "input": "input",
    "answer": "answer",
    "output": "outobj",
}
_ACTIVE_JOB: contextvars.ContextVar[CacheJob | None] = contextvars.ContextVar("algoos_cache_job", default=None)


def digest_bytes(data: bytes) -> str:
    return "sha256:" + sha256(data).hexdigest()


class CacheJob:
    """Private immutable copies; closing never waits on an object-store request."""

    def __init__(self, cache: LocalCache):
        self.cache = cache
        self._lock = threading.RLock()
        self._directory: tempfile.TemporaryDirectory | None = None
        self._closed = False
        self._holders = 0
        self._finished = False
        self.bytes_used = 0

    def snapshot(self, category: str, digest: str, data: bytes) -> Path:
        with self._lock:
            if self._closed:
                raise CacheError("job closed while an object fetch was in flight")
            if self._directory is None:
                self._directory = tempfile.TemporaryDirectory(prefix="algoos-job-", dir=self.cache.staging_root)
            path = Path(self._directory.name) / f"{category}-{hex_of(digest)}{CATEGORY_SUFFIX[category]}"
            if path.is_file():
                return path
            if self.bytes_used + len(data) > self.cache.staging_max_bytes_per_job:
                raise CacheError("job staging byte budget exceeded")
            with path.open("xb") as stream:
                stream.write(data)
            path.chmod(0o500 if category in {"bin", "checker"} else 0o400)
            self.bytes_used += len(data)
            return path

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._finish()

    def _finish(self) -> None:
        if self._closed and self._holders == 0 and not self._finished:
            try:
                if self._directory is not None:
                    self._directory.cleanup()
                    self._directory = None
            finally:
                self._finished = True
                with self.cache._lock:
                    self.cache._jobs -= 1

    @contextmanager
    def hold(self) -> Iterator[None]:
        with self._lock:
            if self._closed:
                raise CacheError("job closed before native operation began")
            self._holders += 1
        try:
            yield
        finally:
            with self._lock:
                self._holders -= 1
                self._finish()


class LocalCache:
    def __init__(
        self,
        root: str | Path,
        max_bytes: int = 4 << 30,
        *,
        staging_root: str | Path | None = None,
        staging_max_bytes_per_job: int = 64 << 20,
        max_jobs: int = 4,
    ):
        if type(max_bytes) is not int or max_bytes < 0:
            raise CacheError("cache capacity must be a nonnegative integer")
        if type(staging_max_bytes_per_job) is not int or staging_max_bytes_per_job < 1:
            raise CacheError("staging budget must be a positive integer")
        if type(max_jobs) is not int or max_jobs < 1:
            raise CacheError("max_jobs must be a positive integer")
        self.root = Path(root)
        self.max_bytes = max_bytes
        self.staging_root = Path(staging_root) if staging_root else self.root.parent / (self.root.name + "-jobs")
        if self.staging_root.resolve() == self.root.resolve() or self.staging_root.resolve().is_relative_to(
            self.root.resolve()
        ):
            raise CacheError("job staging must be outside persistent cache")
        self.staging_max_bytes_per_job = staging_max_bytes_per_job
        self.max_jobs = max_jobs
        self._jobs = 0
        self._lock = threading.RLock()
        for category in CATEGORY_SUFFIX:
            (self.root / category).mkdir(parents=True, exist_ok=True)
        self.staging_root.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def job(self) -> Iterator[CacheJob]:
        with self._lock:
            if self._jobs >= self.max_jobs:
                raise CacheError("concurrent job staging limit exceeded")
            self._jobs += 1
        lease = CacheJob(self)
        token = _ACTIVE_JOB.set(lease)
        try:
            yield lease
        finally:
            _ACTIVE_JOB.reset(token)
            lease.close()

    def path_for(self, category: str, digest: str) -> Path:
        if category not in CATEGORY_SUFFIX:
            raise CacheError("unknown cache category")
        return self.root / category / f"{hex_of(digest)}{CATEGORY_SUFFIX[category]}"

    def has(self, category: str, digest: str) -> bool:
        with self._lock:
            path = self.path_for(category, digest)
            return path.is_file() and not path.is_symlink()

    def fetch(self, store: ObjectStore, category: str, digest: str, cap: int) -> Path:
        lease = _ACTIVE_JOB.get()
        if lease is None or lease.cache is not self:
            raise CacheError("fetch requires this cache's job() context")
        if type(cap) is not int or cap < 0:
            raise CacheError("object cap must be a nonnegative integer")
        path = self.path_for(category, digest)
        data = None
        with self._lock:
            if path.is_symlink():
                path.unlink()
            if path.is_file():
                if path.stat().st_size > cap:
                    raise CacheError("cached object exceeds request cap")
                data = path.read_bytes()
                if digest_bytes(data) != digest:
                    path.unlink()
                    data = None
        # Do not hold a cache/job lock over network IO: cancellation can close
        # the lease immediately, and a late response cannot recreate snapshots.
        if data is None:
            data = store.fetch_verified(CATEGORY_PREFIX[category], digest, suffix=CATEGORY_SUFFIX[category], cap=cap)
            if len(data) > cap or digest_bytes(data) != digest:
                raise CacheError("fetched object violates size/hash contract")
            snapshot = lease.snapshot(category, digest, data)
            if self.max_bytes > 0 and len(data) <= self.max_bytes:
                with self._lock:
                    self._write_atomic(path, data)
                    self.evict()
            return snapshot
        return lease.snapshot(category, digest, data)

    def put(self, category: str, digest: str, data: bytes) -> Path:
        if digest_bytes(data) != digest:
            raise CacheError("content hash mismatch before caching")
        if self.max_bytes == 0 or len(data) > self.max_bytes:
            raise CacheError("object cannot be retained within persistent cache budget")
        path = self.path_for(category, digest)
        with self._lock:
            self._write_atomic(path, data)
            self.evict()
        return path

    def _write_atomic(self, path: Path, data: bytes) -> None:
        descriptor, temporary = tempfile.mkstemp(prefix=".part-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                os.fchmod(stream.fileno(), 0o500 if path.parent.name in {"bin", "checker"} else 0o400)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _entries(self):
        for category in CATEGORY_SUFFIX:
            for path in (self.root / category).iterdir():
                if path.is_file() and not path.is_symlink() and not path.name.startswith(".part-"):
                    yield path

    def evict(self) -> None:
        with self._lock:
            entries = [(p.stat().st_mtime_ns, p.stat().st_size, p) for p in self._entries()]
            total = sum(size for _, size, _ in entries)
            for _, size, path in sorted(entries):
                if total <= self.max_bytes:
                    break
                path.unlink()
                total -= size

    def hashes(self) -> list[str]:
        with self._lock:
            result = []
            for path in self._entries():
                name = path.stem if path.suffix else path.name
                if len(name) == 64 and all(c in "0123456789abcdef" for c in name):
                    result.append(f"sha256:{name}")
            return sorted(result)

    def stats(self) -> dict[str, int]:
        with self._lock:
            paths = list(self._entries())
            return {"files": len(paths), "bytes": sum(p.stat().st_size for p in paths)}


def cached_entries(paths: Iterable[Path]) -> list[str]:  # pragma: no cover - helper
    return [digest_bytes(path.read_bytes()) for path in paths]


@contextmanager
def native_job_files() -> Iterator[None]:
    """Keep snapshots and their staging slot until a blocking native call ends."""
    lease = _ACTIVE_JOB.get()
    if lease is None:
        yield
    else:
        with lease.hold():
            yield
