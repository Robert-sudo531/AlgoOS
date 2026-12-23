"""Capacity, bounded publishing and wakeup regression tests for short tasks."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest
from algoos_algorithms import assign
from algoos_config import Settings
from algoos_control.adaptive import AdaptiveWindow
from algoos_control.control_service import ControlService
from algoos_control.outbox import publish_pending
from algoos_control.scheduler import DISPATCH_BATCH, dispatch_once
from algoos_protocol import load_policy

ROOT = Path(__file__).resolve().parents[2]
POLICY = load_policy()


class Rows:
    def __init__(self, values: list, rowcount: int = 0) -> None:
        self.values = values
        self.rowcount = rowcount

    def fetchall(self):
        return self.values

    def fetchone(self):
        return self.values[0] if self.values else None


class SchedulerDB:
    slots = 2
    candidates = 64

    def __init__(
        self,
        reserved: int = 0,
        heartbeat_used: int = 0,
        mode: str = "all_cases",
        window: int = 4,
        judge: str = "normal",
    ) -> None:
        self.judge = judge
        self.writes = 0
        self.reserved = reserved
        self.heartbeat_used = heartbeat_used
        self.mode, self.window = mode, window
        self.reads = Counter()
        self.case_rows = 0
        self.messages = []
        self.states = {i: "READY" for i in range(1, 77)}

    @contextmanager
    def transaction(self):
        yield self

    @contextmanager
    def pipeline(self) -> Iterator[None]:
        yield

    def execute(self, sql, params=()):
        if sql.startswith("SELECT node_id,"):
            self.reads["nodes"] += 1
            assert "FOR UPDATE SKIP LOCKED" in sql
            assert "cached_hashes" not in sql
            return Rows([("eval-01", self.slots, self.heartbeat_used, 0.0)])
        if sql.startswith("SELECT sc.target_node_id,"):
            self.reads["reserved"] += 1
            assert "CANCELLED" in sql and "eval_results" in sql
            return Rows([("eval-01", self.reserved)])
        if sql.startswith("SELECT s.file_id FROM"):
            self.reads["candidates"] += 1
            assert "FOR UPDATE" not in sql
            return Rows([(UUID(int=i),) for i in range(1, self.candidates + 1)])
        if sql.startswith("SELECT s.file_id,s.problem_id"):
            self.reads["submission"] += 1
            assert "FOR UPDATE OF s SKIP LOCKED" in sql
            assert params[0] == ["eval-01"] and "cached_hashes ?|" in sql
            return Rows(
                [
                    (
                        params[1],
                        "a_plus_b",
                        "cache_aware",
                        self.mode,
                        self.window,
                        datetime(2026, 12, 13, tzinfo=UTC),
                        {"status": "COMPILED", "bin_hash": "sha256:" + "a" * 64},
                        {"enqueue_seq": 1, "source_hash": "sha256:" + "b" * 64},
                        "sha256:" + "c" * 64,
                        "special" if self.judge == "special" else "common",
                        [],
                    )
                ]
            )
        if sql.startswith("SELECT test_id,"):
            self.reads["cases"] += 1
            limits = {
                "cpu_ms": 1000,
                "wall_ms": 2000,
                "mem_bytes": 256 << 20,
                "out_bytes": 100,
                "input_hash": "sha256:" + "d" * 64,
                "answer_hash": "sha256:" + "e" * 64,
                "checker_hash": "sha256:" + "f" * 64 if self.judge == "special" else None,
            }
            rows = [
                (f"{i:03}", i, f"{params[0]}:{i:03}:1", state, self.judge, limits, 0)
                for i, state in self.states.items()
                if state not in {"DONE", "CANCELLED"}
            ]
            if "LIMIT %s" in sql:
                assert "state='READY'" in sql and "cpu_ms" in sql
                rows = [r for r in rows if r[3] == "READY"][: params[1]]
            self.case_rows += len(rows)
            return Rows(rows)
        if sql.startswith("INSERT INTO outbox"):
            self.writes += 1
            if "jsonb_array_elements" in sql:
                self.messages.extend(message for _, message in params[-1].obj)
            else:
                self.messages.append(params[-1].obj)
            return Rows([])
        if sql.startswith("UPDATE submission_cases"):
            self.writes += 1
            ids = params[0] if "unnest" in sql else [params[-1]]
            self.reserved += len(ids)
            for key in ids:
                self.states[int(key)] = "DISPATCHED"
            return Rows([], len(ids))
        if sql.startswith("UPDATE submissions SET status='PENDING_SPECIAL'"):
            return Rows([])
        raise AssertionError(sql)


def test_saturated_dispatch_does_not_read_backlog():
    database = SchedulerDB(reserved=2)
    assert dispatch_once(database, POLICY) == 0
    assert database.reads == {"nodes": 1, "reserved": 1}
    assert database.case_rows == 0


def test_prefetch_uses_one_bounded_batch_then_refills_one_point() -> None:
    database = SchedulerDB()
    assert dispatch_once(database, POLICY, prefetch=1) == 4
    assert database.writes == 2 and database.case_rows == 4
    assert dispatch_once(database, POLICY, prefetch=1) == 0
    assert database.reads["candidates"] == 1
    database.states[1] = "DONE"
    database.reserved -= 1
    assert dispatch_once(database, POLICY, prefetch=1) == 1
    assert [m["sequence"] for m in database.messages] == [1, 2, 3, 4, 5]
    assert len({m["msg_id"] for m in database.messages}) == 5


@pytest.mark.parametrize(
    ("mode", "judge", "window", "expected"),
    [
        ("ordered_short_circuit", "normal", 1, 1),
        ("ordered_short_circuit", "normal", 4, 2),
        ("all_cases", "special", 4, 2),
    ],
)
def test_prefetch_respects_window_and_special_capacity(mode: str, judge: str, window: int, expected: int) -> None:
    database = SchedulerDB(mode=mode, judge=judge, window=window)
    assert dispatch_once(database, POLICY, prefetch=1) == expected
    assert dispatch_once(database, POLICY, prefetch=1) == 0
    assert len(database.messages) == expected


def test_prefetch_rejects_excessive_depth() -> None:
    with pytest.raises(ValueError, match="PREFETCH"):
        ControlService(Settings(eval_prefetch=2))
    with pytest.raises(ValueError, match="prefetch"):
        dispatch_once(SchedulerDB(), POLICY, prefetch=-1)


@pytest.mark.parametrize(
    ("wall", "prefetch", "mode", "judge", "expected"),
    [
        (1, 1, "all_cases", "normal", 8),
        (6, 1, "all_cases", "normal", 6),
        (100, 1, "all_cases", "normal", 2),
        (1, 0, "all_cases", "normal", 2),
        (1, 1, "ordered_short_circuit", "normal", 2),
        (1, 1, "all_cases", "special", 2),
    ],
)
def test_adaptive_dispatch_respects_modes(wall: int, prefetch: int, mode: str, judge: str, expected: int) -> None:
    database = SchedulerDB(mode=mode, judge=judge)
    database.candidates = 1
    adaptive = AdaptiveWindow()
    for i in range(2):
        adaptive.observe(
            {
                "source": "runner",
                "file_id": str(UUID(int=1)),
                "node_id": "eval-01",
                "verdict": "AC",
                "wall_ms": wall,
                "sequence": i + 1,
            }
        )
    assert dispatch_once(database, POLICY, prefetch=prefetch, adaptive=adaptive) == expected
    assert dispatch_once(database, POLICY, prefetch=prefetch, adaptive=adaptive) == 0
    assert len(database.messages) == expected


def test_large_sorted_batch_scores_only_one_point_per_assignment() -> None:
    database = SchedulerDB()
    database.slots = 40
    with patch("algoos_control.scheduler.assign", wraps=assign) as score:
        assert dispatch_once(database, POLICY, prefetch=1) == DISPATCH_BATCH
    assert [len(call.args[0]) for call in score.call_args_list] == [1] * DISPATCH_BATCH
    assert [m["sequence"] for m in database.messages] == list(range(1, DISPATCH_BATCH + 1))
    assert database.writes == 2


def test_dispatch_stops_when_two_slots_fill():
    database = SchedulerDB()
    assert dispatch_once(database, POLICY) == 2
    assert sum(database.reads.values()) == 5
    assert database.reads["submission"] == 1 and database.case_rows == 2
    assert len({m["judge_id"] for m in database.messages}) == 2
    assert dispatch_once(database, POLICY) == 0
    assert len(database.messages) == 2


def test_finished_reservations_do_not_wait_for_old_busy_heartbeat():
    database = SchedulerDB(heartbeat_used=2)
    assert dispatch_once(database, POLICY) == 2


def test_short_circuit_window_does_not_dispatch_past_pending_prefix():
    database = SchedulerDB(mode="ordered_short_circuit", window=1)
    database.states[1] = "DISPATCHED"
    database.reserved = 1
    assert dispatch_once(database, POLICY) == 0
    assert not database.messages


class OutboxDB:
    def __init__(self):
        self.marked = set()
        self.acked = set()
        self.thread_ids = set()
        self.transactions = 0

    @contextmanager
    def transaction(self, **kwargs):
        self.transactions += 1
        self.thread_ids.add(threading.get_ident())
        yield self

    def execute(self, sql, params):
        if sql.startswith("SELECT event_id,"):
            return Rows([(i, "test", {"msg_id": str(i)}) for i in range(12) if i not in self.marked])
        assert sql.startswith("UPDATE outbox")
        assert set(params[0]) <= self.acked
        self.marked.update(params[0])
        return Rows([])


@pytest.mark.asyncio
async def test_outbox_bounded_parallel_and_one_confirmation_transaction():
    database = OutboxDB()
    active, peak = 0, 0

    class Broker:
        async def publish(self, _subject, payload, _msg_id):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            database.acked.add(int(payload["msg_id"]))
            active -= 1

    assert await publish_pending(database, Broker(), POLICY, parallel=3) == 12
    assert peak == 3 and len(database.marked) == 12
    assert database.transactions == 2
    assert threading.get_ident() not in database.thread_ids


@pytest.mark.asyncio
async def test_outbox_partial_failure_confirms_only_success_and_retries_same_id():
    database = OutboxDB()
    fail = True

    class Broker:
        async def publish(self, _subject, payload, msg_id):
            if fail and msg_id == "4":
                raise RuntimeError("injected publish failure")
            database.acked.add(int(payload["msg_id"]))

    with pytest.raises(RuntimeError, match="injected"):
        await publish_pending(database, Broker(), POLICY, parallel=2)
    assert database.marked == set(range(12)) - {4}
    fail = False
    assert await publish_pending(database, Broker(), POLICY) == 1
    assert database.marked == set(range(12))


@pytest.mark.asyncio
async def test_dispatch_event_during_work_is_not_lost(monkeypatch):
    service = ControlService(Settings(control_poll_seconds=10))
    loop = asyncio.get_running_loop()
    calls = 0

    def dispatch(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            loop.call_soon_threadsafe(service.dispatch_ready.set)
        else:
            loop.call_soon_threadsafe(service.stop.set)
        return 0

    monkeypatch.setattr("algoos_control.control_service.dispatch_once", dispatch)
    task = asyncio.create_task(service._dispatch_loop())
    try:
        async with asyncio.timeout(1):
            await service.stop.wait()
        assert calls == 2
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        service.db.close()


@pytest.mark.asyncio
async def test_dispatch_polling_backstop_without_notifications(monkeypatch):
    service = ControlService(Settings(control_poll_seconds=0.05))
    calls = 0

    def dispatch(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return 0

    monkeypatch.setattr("algoos_control.control_service.dispatch_once", dispatch)
    task = asyncio.create_task(service._dispatch_loop())
    try:
        await asyncio.sleep(0.13)
        assert 2 <= calls <= 4
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        service.db.close()


def test_eval_slot_pair_preserves_quota_and_roles(tmp_path):
    from experiments.runner.eval_slot_profiles import prepare_profiles

    planner = ROOT / "build/planning/algoos-plan"
    if not planner.is_file():
        pytest.skip("build planner for offline role validation")
    source = ROOT / "experiments/profiles/eval_slot_pair"
    output = tmp_path / "pair"
    result = prepare_profiles(
        source / "input.json", source / "baseline_plan.json", source / "inventory.json", planner, output
    )
    assert result["performance_measured"] is False
    plans = [json.loads((output / f"eval{s}/sources/deployment_plan.json").read_bytes()) for s in (2, 4)]
    before, after = plans
    for machine_a, machine_b in zip(before["machines"], after["machines"], strict=True):
        for a, b in zip(machine_a["allocations"], machine_b["allocations"], strict=True):
            expected = {**a, "slots": a["slots"] * 2} if a["role"] == "eval" else a
            assert b == expected
    with pytest.raises(FileExistsError):
        prepare_profiles(
            source / "input.json", source / "baseline_plan.json", source / "inventory.json", planner, output
        )
