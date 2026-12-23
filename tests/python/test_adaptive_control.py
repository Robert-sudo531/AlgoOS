"""Committed feedback and ordered parallelism for eval-result ingestion."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zlib import crc32

import pytest
from algoos_config import Settings
from algoos_control.adaptive import MAX_EXTRA, MAX_FILES, AdaptiveWindow
from algoos_control.control_service import ControlService

GOLDEN = json.loads((Path(__file__).resolve().parents[2] / "protocol/golden/eval_result.json").read_bytes())


def result(file: str = "sub-0001", seq: int = 1, wall: int = 2, node: str = "eval-01") -> dict:
    judge_id = f"{file}:{seq}:1"
    return GOLDEN | {
        "file_id": file,
        "correlation_id": file,
        "node_id": node,
        "sequence": seq,
        "test_id": str(seq),
        "judge_id": judge_id,
        "msg_id": judge_id + ":runner:eval",
        "wall_ms": wall,
    }


def test_adaptation_is_per_submission_and_node_and_shrinks_immediately() -> None:
    model = AdaptiveWindow()
    model.observe(result(wall=0))
    assert model.extras("sub-0001") == {}
    model.observe(result(seq=2))
    assert model.extras("sub-0001") == {"eval-01": MAX_EXTRA}
    for i in (3, 4):
        model.observe(result(seq=i, wall=6, node="eval-02"))
    model.observe(result(seq=5, wall=120, node="eval-03"))
    assert model.extras("sub-0001") == {"eval-01": 3, "eval-02": 2, "eval-03": 0}
    assert not model.extras("sub-0002")
    model.observe(result(seq=6, wall=100))
    model.observe(result(seq=7))
    assert model.extras("sub-0001")["eval-01"] == 0
    for i in range(8, 25):
        model.observe(result(seq=i))
    assert model.extras("sub-0001")["eval-01"] == 3


def test_ignore_non_runner_and_evict_old_estimates() -> None:
    model = AdaptiveWindow()
    for overrides in (
        {"wall_ms": None},
        {"source": "special"},
        {"source": "fallback"},
        {"verdict": "CANCELLED"},
        {"verdict": "SE"},
    ):
        model.observe(result(wall=300) | overrides)
    assert not model.extras("sub-0001")
    for i in range(MAX_FILES + 1):
        model.observe(result(str(i), wall=100))
    assert not model.extras("0") and model.extras("1") == {"eval-01": 0}


def test_option_ranges_and_prefetch_override() -> None:
    for settings in [Settings(eval_adaptive=2), Settings(result_workers=0), Settings(result_workers=9)]:
        with pytest.raises(ValueError):
            ControlService(settings)
    control = ControlService(Settings(eval_adaptive=1, eval_prefetch=0))
    assert control.adaptive is None
    control.db.close()


async def test_ordered_writers_commit_independently(monkeypatch: pytest.MonkeyPatch) -> None:
    service = ControlService(Settings(result_workers=2, result_batch_size=1, eval_adaptive=1))
    first = "sub-0001"
    second = next(k for k in ("sub-0002", "sub-0003", "sub-0004") if crc32(k.encode()) % 2 != crc32(first.encode()) % 2)
    records = [result(first, 1), result(first, 2), result(second, 1)]
    messages = [SimpleNamespace(data=json.dumps(r).encode(), ack=AsyncMock(), nak=AsyncMock()) for r in records]
    deliveries = asyncio.Queue()
    for message in messages:
        deliveries.put_nowait(message)
    blocked, release = threading.Event(), threading.Event()
    calls: list[tuple[str, int]] = []

    async def fetch(count: int, timeout: float) -> list:
        return [await deliveries.get()]

    def commit(db: object, policy: dict, batch: list[dict]) -> list[bool]:
        item = batch[0]
        key = (item["file_id"], item["sequence"])
        calls.append(key)
        if key == (first, 1):
            blocked.set()
            if not release.wait(5):
                raise RuntimeError("commit stayed blocked")
        return [True]

    broker = SimpleNamespace(pull=AsyncMock(return_value=SimpleNamespace(fetch=fetch)))
    monkeypatch.setattr("algoos_control.control_service.handle_eval_results", commit)
    consumer = asyncio.create_task(service._consume_eval(broker))
    try:
        async with asyncio.timeout(3):
            while not (blocked.is_set() and messages[2].ack.await_count):
                await asyncio.sleep(0.005)
        assert (first, 2) not in calls
        messages[0].ack.assert_not_awaited()
        assert service.adaptive and not service.adaptive.extras(first)
        release.set()
        async with asyncio.timeout(3):
            while not messages[1].ack.await_count:
                await asyncio.sleep(0.005)
        assert [seq for file, seq in calls if file == first] == [1, 2]
        assert all(m.ack.await_count == 1 and m.nak.await_count == 0 for m in messages)
        assert service.adaptive.extras(first) == {"eval-01": 3}
        broker.pull.assert_awaited_once()
    finally:
        release.set()
        consumer.cancel()
        await asyncio.gather(consumer, return_exceptions=True)
        service.db.close()


async def test_failed_batch_retries_each_and_only_fresh_commits_train(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = ControlService(Settings(eval_adaptive=1))
    queue = asyncio.Queue()
    messages = [SimpleNamespace(ack=AsyncMock(), nak=AsyncMock()) for _ in range(3)]
    for i, m in enumerate(messages, 1):
        queue.put_nowait((m, result(seq=i)))

    def fail_batch(*args: object) -> list[bool]:
        raise ValueError("rollback")

    def commit_one(db: object, policy: dict, payload: dict) -> bool:
        if payload["sequence"] == 3:
            raise ValueError("invalid")
        return payload["sequence"] == 1

    monkeypatch.setattr("algoos_control.control_service.handle_eval_results", fail_batch)
    monkeypatch.setattr("algoos_control.control_service.handle_eval_result", commit_one)
    writer = asyncio.create_task(service._write_results(queue, 0))
    try:
        async with asyncio.timeout(2):
            while not messages[2].nak.await_count:
                await asyncio.sleep(0.005)
        assert [m.ack.await_count for m in messages] == [1, 1, 0]
        assert [m.nak.await_count for m in messages] == [0, 0, 1]
        assert service.adaptive and not service.adaptive.extras("sub-0001")
        service.adaptive.observe(result(seq=4))
        assert service.adaptive.extras("sub-0001") == {"eval-01": 3}
    finally:
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)
        service.db.close()
