"""Regressions for verified object staging, heartbeat bounds and local-only timing."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from algoos_nodes.cache import CacheError, LocalCache, digest_bytes
from algoos_nodes.native_client import NativeClient
from algoos_nodes.worker_trace import WorkerTrace, current
from algoos_protocol import Heartbeat
from algoos_protocol.models import HEARTBEAT_HASH_LIMIT


class Store:
    def __init__(self, *values: bytes) -> None:
        self.values = {digest_bytes(value): value for value in values}
        self.calls = 0

    def fetch_verified(self, _key: str, digest: str, *, suffix: str, cap: int) -> bytes:
        self.calls += 1
        return self.values[digest]


def test_cold_hit_and_repaired_batch_have_truthful_hits(tmp_path: Path) -> None:
    cache = LocalCache(tmp_path / "cache", 16)
    store = Store(b"binary", b"1 2", b"3")
    objects = {
        "binary": ("bin", digest_bytes(b"binary"), 8),
        "input": ("input", digest_bytes(b"1 2"), 4),
        "answer": ("answer", digest_bytes(b"3"), 1),
    }
    with cache.job():
        paths, hit = cache.fetch_many(store, objects)
        assert not hit and store.calls == 3
        assert Path(paths["binary"]).read_bytes() == b"binary"
    assert not Path(paths["binary"]).exists()
    with cache.job():
        paths, hit = cache.fetch_many(store, objects)
        assert hit and store.calls == 3
    answer = cache.path_for("answer", digest_bytes(b"3"))
    answer.chmod(0o600)
    answer.write_bytes(b"4")
    with cache.job():
        paths, hit = cache.fetch_many(store, objects)
        assert not hit and store.calls == 4
        assert Path(paths["answer"]).read_bytes() == answer.read_bytes() == b"3"
    with cache.job(), pytest.raises(CacheError, match="exceeds request cap"):
        cache.fetch_many(store, {"binary": ("bin", digest_bytes(b"binary"), 4)})
    assert cache.stats() == {"bytes": 10, "files": 3}


def test_fifo_index_survives_restart_and_replacement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = LocalCache(tmp_path / "cache", 6)
    for value in (b"111", b"222"):
        cache.put("input", digest_bytes(value), value)
    reopened = LocalCache(tmp_path / "cache", 6)

    def unexpected_scan() -> None:
        pytest.fail("an insertion or heartbeat scanned the persistent cache")

    with monkeypatch.context() as patch:
        patch.setattr(reopened, "_entries", unexpected_scan)
        reopened.put("input", digest_bytes(b"111"), b"111")
        assert len(reopened.hashes()) == 2
        reopened.put("input", digest_bytes(b"333"), b"333")
        assert set(reopened.hashes()) == {digest_bytes(b"111"), digest_bytes(b"333")}
    assert reopened.stats() == {"files": 2, "bytes": 6}
    assert not reopened.has("input", digest_bytes(b"222"))
    reopened.evict()
    assert reopened.stats() == {"files": 2, "bytes": 6}


def test_heartbeat_retains_recent_hashes_without_evicting_data(tmp_path: Path) -> None:
    cache = LocalCache(tmp_path / "cache", 1 << 20)
    for i in range(HEARTBEAT_HASH_LIMIT + 1):
        data = str(i).encode()
        cache.put("bin", digest_bytes(data), data)
    reported = cache.hashes(HEARTBEAT_HASH_LIMIT)
    sample = Heartbeat(
        node_id="eval-test",
        role="eval",
        version="1",
        slots_total=1,
        slots_used=0,
        load_score=0,
        cached_hashes=reported,
        sent_at_ms=1,
    )
    assert len(sample.cached_hashes) == 4096
    assert digest_bytes(b"0") not in reported and digest_bytes(b"4096") in reported
    assert cache.has("bin", digest_bytes(b"0"))
    assert len(cache.hashes()) == 4097


async def test_concurrent_trace_isolation_and_reply_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    trace = WorkerTrace(tmp_path, "eval-a", "eval", 2)
    client = NativeClient("unused")

    def reply(request: dict[str, Any]) -> dict[str, Any]:
        response = {"wall_ms": request["number"]}
        if request.get("trace"):
            response["_timing"] = {"run_us": request["number"] * 1000}
        return response

    monkeypatch.setattr(client, "_call", reply)

    async def run(number: int) -> None:
        record = {"number": number}
        token = current.set(record)
        try:
            response = await asyncio.to_thread(client.call, {"cmd": "run", "number": number})
            assert response == {"wall_ms": number}
            trace.write(record)
        finally:
            current.reset(token)

    await asyncio.gather(run(2), run(3))
    rows = [json.loads(line) for line in trace.path.read_text().splitlines()]
    assert {r["number"]: r["sandbox"]["run_us"] for r in rows} == {2: 2000, 3: 3000}
    assert current.get() is None
    assert client.call({"cmd": "run", "number": 5}) == {"wall_ms": 5}


def test_trace_io_error_does_not_fail_task_or_follow_symlink(tmp_path: Path) -> None:
    trace = WorkerTrace(tmp_path, "eval-a", "eval", 1)
    target = tmp_path / "unrelated"
    target.write_bytes(b"unchanged")
    trace.path.symlink_to(target)
    trace.write({"event": "task"})
    assert trace.failed and target.read_bytes() == b"unchanged"
