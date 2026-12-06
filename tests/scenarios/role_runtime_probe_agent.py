"""Private user-systemd probe process; no broker, database or business submissions."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from algoos_config import load_node_config
from algoos_nodes.cache import LocalCache, digest_bytes
from algoos_nodes.native_client import NativeClient


class ProbeStore:
    def __init__(self):
        self.values = {digest_bytes(data): data for data in [b"first", b"second!!"]}

    def fetch_verified(self, _category, digest, **_kwargs):
        return self.values[digest]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = load_node_config(args.config)
    native = NativeClient(config.native_socket)
    deadline = time.monotonic() + 15
    while True:
        try:
            assert native.call({"cmd": "ping"})["status"] == "ready"
            break
        except (OSError, RuntimeError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
    cache = LocalCache(config.cache_root, 8, staging_root=Path(config.work_root) / "snapshots")
    with cache.job():
        first = cache.fetch(ProbeStore(), "input", digest_bytes(b"first"), 32)
        second = cache.fetch(ProbeStore(), "answer", digest_bytes(b"second!!"), 32)
        assert first.read_bytes() == b"first" and second.read_bytes() == b"second!!"
        assert cache.stats()["bytes"] <= 8
    assert not first.exists() and not second.exists()
    zero = LocalCache(Path(config.cache_root).parent / "zero-cache", 0)
    with zero.job():
        path = zero.fetch(ProbeStore(), "input", digest_bytes(b"first"), 32)
        assert path.read_bytes() == b"first" and zero.stats()["bytes"] == 0
    assert not path.exists()
    relative = next(line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::"))
    group = Path("/sys/fs/cgroup") / relative.lstrip("/")
    budget = group.parent
    cpu = tuple(map(int, (budget / "cpu.max").read_text().split()))
    memory = int((budget / "memory.max").read_text())
    assert cpu == (500000, 1000000) and memory == 384 * 1024 * 1024
    worker = budget / f"algoos-eval-worker@{config.node_id}.service"
    assert {"cpu", "memory", "pids"} <= set((worker / "jobs/cgroup.subtree_control").read_text().split())
    busy = "import time\ne=time.monotonic()+2.5\nwhile time.monotonic()<e: pass\n"
    subprocess.run([sys.executable, "-c", busy], check=True, timeout=15)
    hog = (
        "import time\na=[]\nfor _ in range(160):\n"
        " b=bytearray(4*1024*1024)\n"
        " for i in range(0,len(b),4096): b[i]=1\n"
        " a.append(b)\ntime.sleep(1)\n"
    )
    killed = subprocess.run([sys.executable, "-c", hog], check=False, timeout=30)
    events = dict(line.split() for line in (budget / "memory.events").read_text().splitlines())
    stats = dict(line.split() for line in (budget / "cpu.stat").read_text().splitlines())
    assert killed.returncode != 0 and int(events["oom_kill"]) >= 1
    assert native.call({"cmd": "ping"})["status"] == "ready"
    data = {
        "status": "PASSED",
        "real_native_ping": True,
        "cache_eviction_snapshot": True,
        "zero_cache": True,
        "snapshot_cleanup": True,
        "cpu_max": cpu,
        "memory_max": memory,
        "memory_events": events,
        "cpu_stat": stats,
        "child_returncode": killed.returncode,
        "agent_cgroup": relative,
        "worker_job_root": str(worker / "jobs"),
    }
    args.output.write_text(json.dumps(data, indent=2) + "\n")
    # Keep both service memberships inspectable until the parent cleans up.
    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
