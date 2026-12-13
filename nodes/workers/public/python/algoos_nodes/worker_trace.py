"""Optional local monotonic measurements. Never transport traces on the judge protocol."""

from __future__ import annotations

import json
import os
from contextvars import ContextVar
from pathlib import Path
from time import monotonic_ns
from typing import Any

# asyncio tasks and to_thread inherit this reference. Each handler owns one record.
current: ContextVar[dict[str, Any] | None] = ContextVar("worker_trace", default=None)


def now_us() -> int:
    return monotonic_ns() // 1000


class WorkerTrace:
    def __init__(self, root: Path, node_id: str, role: str, slots: int) -> None:
        self.path = root / "worker-trace.jsonl"
        self.identity = {"node": node_id, "role": role, "slots": slots}
        self.failed = False

    def write(self, record: dict[str, Any]) -> None:
        if self.failed:
            return
        try:
            line = json.dumps(self.identity | record, separators=(",", ":")).encode() + b"\n"
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                if os.write(descriptor, line) != len(line):
                    raise OSError("short trace write")
            finally:
                os.close(descriptor)
        except OSError as error:
            self.failed = True
            print(f"[{self.identity['node']}] worker tracing disabled: {error}", flush=True)
