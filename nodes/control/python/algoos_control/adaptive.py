"""Bounded feedback for the number of normal cases reserved per eval slot."""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock

# The local control round trip between short cases was about 11 ms. Cover
# roughly one such interval, without creating an unbounded node-local backlog.
TARGET_MS = 12
MAX_EXTRA = 3
MAX_FILES = 256


class AdaptiveWindow:
    """Estimate service time separately for each compiled file and eval node.

    Results are observed by the event loop after commit. The scheduling thread
    reads a small snapshot and still enforces the database reservation limits.
    Eviction or a controller restart simply restores one extra point per slot.
    """

    def __init__(self) -> None:
        self._estimates: OrderedDict[str, dict[str, tuple[float, int]]] = OrderedDict()
        self._lock = Lock()

    def observe(self, result: dict) -> None:
        wall = result.get("wall_ms")
        if result.get("source") != "runner" or result.get("verdict") in ("SE", "CANCELLED") or wall is None:
            return
        key, node = result["file_id"], result["node_id"]
        # Millisecond rounding can produce zero. Respond immediately to slow
        # points, but require several fast observations to grow again.
        sample = max(1, wall)
        with self._lock:
            estimates = self._estimates.setdefault(key, {})
            self._estimates.move_to_end(key)
            if len(self._estimates) > MAX_FILES:
                self._estimates.popitem(last=False)
            previous, count = estimates.get(node, (sample, 0))
            smoothed = max(sample, (3 * previous + sample) / 4)
            estimates[node] = (smoothed, count + 1)

    def extras(self, file_id: str) -> dict[str, int]:
        """Return overrides of the cold-start depth, in extra cases per slot."""
        with self._lock:
            return {
                node: min(MAX_EXTRA, int(TARGET_MS / cost))
                for node, (cost, count) in self._estimates.get(file_id, {}).items()
                if count >= 2 or cost > TARGET_MS
            }
