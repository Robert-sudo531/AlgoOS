"""Real services: pooling, commit wakeups, dispatch reservations and recovery."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from uuid import uuid4
from zlib import crc32

import psycopg
import pytest
from algoos_config import Settings
from algoos_control.adaptive import AdaptiveWindow
from algoos_control.aggregator import handle_eval_results
from algoos_control.control_service import ControlService
from algoos_control.scheduler import _reserve_batch, dispatch_once
from algoos_control.submission_state import recompute_status
from algoos_data.database import Database
from algoos_protocol import load_policy
from algoos_testing.local_cluster import ROOT, LocalCluster
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def cluster(tmp_path_factory):
    with LocalCluster(
        compile_nodes=1,
        eval_nodes=1,
        special_nodes=1,
        strategy="cache_aware",
        extra_env={"ALGOOS_RESULT_WORKERS": "2", "ALGOOS_EVAL_ADAPTIVE": "1"},
        log_dir=tmp_path_factory.mktemp("performance-logs"),
    ) as running:
        yield running


def settings(cluster):
    return Settings(db_dsn=cluster.env["ALGOOS_DB_DSN"])


def code(name):
    return (ROOT / "tests/fixtures/submissions" / name).read_text()


def test_independent_result_writes_survive_blocked_submission(cluster: LocalCluster) -> None:
    """Hold one real parent lock. Another lane must commit before it is released."""
    keys = [str(uuid4())]
    while len(keys) == 1:
        candidate = str(uuid4())
        if crc32(candidate.encode()) % 2 != crc32(keys[0].encode()) % 2:
            keys.append(candidate)
    db = Database(settings(cluster))
    template = json.loads((ROOT / "protocol/golden/eval_result.json").read_bytes())
    results = []
    with db.transaction() as conn:
        for key in keys:
            judge = f"{key}:01:1"
            conn.execute(
                "INSERT INTO submissions(file_id,problem_id,source_hash,status,evaluation_mode) "
                "VALUES (%s,'a_plus_b',%s,'EVALUATING','all_cases')",
                (key, "sha256:" + "a" * 64),
            )
            conn.execute(
                "INSERT INTO submission_cases(file_id,test_id,sequence,judge_id,state,limits) "
                "VALUES (%s,'01',1,%s,'DISPATCHED','{}')",
                (key, judge),
            )
            results.append(
                template | {"file_id": key, "correlation_id": key, "judge_id": judge, "msg_id": judge + ":runner:eval"}
            )

    def wait_for_row(sql: str, value: int | str) -> None:
        deadline = time.monotonic() + 5
        while not cluster.query(sql, (value,)):
            if time.monotonic() >= deadline:
                pytest.fail(f"timed out: {sql}")
            time.sleep(0.025)

    complete = "SELECT file_id FROM submissions WHERE file_id=%s AND status='FINAL' AND verdict='AC'"
    subject = load_policy()["transport"]["eval_result_subject"]
    with db.transaction() as conn:
        pid = conn.execute(
            "SELECT pg_backend_pid() FROM submissions WHERE file_id=%s FOR UPDATE", (keys[0],)
        ).fetchone()[0]
        cluster.publish(subject, results[0])
        wait_for_row("SELECT pid FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", pid)
        cluster.publish(subject, results[1])
        wait_for_row(complete, keys[1])
        assert not cluster.query("SELECT 1 FROM eval_results WHERE file_id=%s", (keys[0],))
    wait_for_row(complete, keys[0])
    assert cluster.query("SELECT count(*) FROM eval_results WHERE file_id=ANY(%s::uuid[])", (keys,)) == [(2,)]


def test_pool_reuses_connection_and_resets_failed_transaction_and_row_factory(cluster):
    database = Database(settings(cluster), pool_size=1)
    try:
        with database.transaction(row_factory=dict_row) as conn:
            pid = conn.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
        with pytest.raises(psycopg.errors.DivisionByZero), database.transaction() as conn:
            conn.execute("SELECT 1/0")
        with database.transaction() as conn:
            assert conn.execute("SELECT pg_backend_pid(), 1").fetchone() == (pid, 1)
    finally:
        database.close()


def test_commit_notifications_and_rollback_suppression(cluster):
    async def check():
        service = ControlService(replace(settings(cluster), control_poll_seconds=10))
        listener = asyncio.create_task(service._notification_loop())
        try:
            async with asyncio.timeout(3):
                await service.outbox_ready.wait()
            service.outbox_ready.clear()
            writer = await psycopg.AsyncConnection.connect(cluster.env["ALGOOS_DB_DSN"])
            async with writer:
                async with writer.transaction():
                    await writer.execute("SELECT pg_notify('algoos_work', 'outbox')")
                    await asyncio.sleep(0.05)
                    assert not service.outbox_ready.is_set()
                async with asyncio.timeout(1):
                    await service.outbox_ready.wait()
                service.outbox_ready.clear()
                try:
                    async with writer.transaction():
                        await writer.execute("SELECT pg_notify('algoos_work', 'outbox')")
                        raise ValueError("rollback")
                except ValueError:
                    pass
                await asyncio.sleep(0.08)
                assert not service.outbox_ready.is_set()
        finally:
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)
            service.db.close()

    asyncio.run(check())


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a_plus_b.cpp", "AC"),
        ("compile_error.cpp", "CE"),
        ("wrong_answer.cpp", "WA"),
        ("runtime_error.cpp", "RE"),
        ("time_limit.cpp", "TLE"),
        ("output_limit.cpp", "WA"),
    ],
)
def test_verdicts_with_event_dispatch_and_batch_results(cluster, name, expected):
    identifier = cluster.submit("a_plus_b", code(name), evaluation_mode="all_cases")
    view = cluster.wait_cases_terminal(identifier, timeout=30)
    assert view["verdict"] == expected, view


def test_burst_and_batch_duplicate_conflict_do_not_add_rows(cluster):
    identifiers = [cluster.submit("a_plus_b", code("a_plus_b.cpp"), evaluation_mode="all_cases") for _ in range(12)]
    for identifier in identifiers:
        assert cluster.wait_cases_terminal(identifier, timeout=45)["verdict"] == "AC"
    before = cluster.query("SELECT count(*) FROM eval_results")[0][0]
    payload = cluster.query("SELECT result FROM eval_results WHERE file_id=%s LIMIT 1", (identifiers[0],))[0][0]
    duplicate = {**payload, "msg_id": payload["msg_id"] + ":perf-duplicate"}
    conflict = {**payload, "msg_id": payload["msg_id"] + ":perf-conflict", "verdict": "WA", "reason": "ANSWER_MISMATCH"}
    database = Database(settings(cluster), pool_size=2)
    try:
        assert handle_eval_results(database, load_policy(), [duplicate, conflict]) == [False, False]
        assert cluster.query("SELECT count(*) FROM eval_results")[0][0] == before
        assert cluster.view(identifiers[0])["verdict"] == "AC"
    finally:
        database.close()


def test_batched_failure_rolls_back_every_message(cluster):
    identifier = cluster.submit("a_plus_b", code("a_plus_b.cpp"), evaluation_mode="all_cases")
    assert cluster.wait_cases_terminal(identifier)["verdict"] == "AC"
    payload = cluster.query("SELECT result FROM eval_results WHERE file_id=%s LIMIT 1", (identifier,))[0][0]
    duplicate = {**payload, "msg_id": payload["msg_id"] + ":rollback-check"}
    invalid = {
        **payload,
        "test_id": "missing",
        "judge_id": f"{identifier}:missing:1",
        "sequence": 999,
        "msg_id": payload["msg_id"] + ":unknown",
    }
    database = Database(settings(cluster), pool_size=2)
    try:
        with pytest.raises(ValueError, match="unknown case"):
            handle_eval_results(database, load_policy(), [duplicate, invalid])
        assert cluster.query("SELECT 1 FROM processed_messages WHERE msg_id=%s", (duplicate["msg_id"],)) == []
    finally:
        database.close()


def test_cancel_and_control_restart_finish_and_accept_new_work(cluster):
    identifier = cluster.submit(
        "short_circuit_probe", code("short_circuit_probe.cpp"), evaluation_mode="ordered_short_circuit"
    )
    assert cluster.wait_cases_terminal(identifier, timeout=30)["verdict"] != "AC"
    cancelled = cluster.submit("a_plus_b", code("time_limit.cpp"), evaluation_mode="all_cases")
    cluster.cancel(cancelled)
    assert cluster.wait_cases_terminal(cancelled, timeout=30)["status"] == "CANCELLED"
    cluster.stop_process("control", force=True)
    try:
        identifier = cluster.submit("a_plus_b", code("a_plus_b.cpp"), evaluation_mode="all_cases")
    finally:
        cluster.start_process("control", [sys.executable, "-m", "algoos_cli.main", "control"])
    assert cluster.wait_cases_terminal(identifier, timeout=30)["verdict"] == "AC"


@pytest.mark.parametrize(("name", "expected"), [("special_correct.cpp", "AC"), ("special_wrong.cpp", "WA")])
def test_special_results_keep_forwarding_and_aggregation(cluster, name, expected):
    identifier = cluster.submit("special_pair", code(name), evaluation_mode="all_cases")
    view = cluster.wait_cases_terminal(identifier, timeout=30)
    assert view["verdict"] == expected
    assert all(point["source"] == "special" for point in view["per_test"])


@pytest.mark.parametrize(("prefetch", "adaptive_on", "capacity"), [(0, False, 2), (1, False, 4), (1, True, 8)])
def test_two_dispatchers_reserve_at_most_capacity_and_release_without_heartbeat(
    cluster: LocalCluster, prefetch: int, adaptive_on: bool, capacity: int
) -> None:
    # Isolated synthetic rows in the real test database; no messages published.
    cluster.stop_process("control")
    database = Database(settings(cluster), pool_size=4)
    ids = [str(uuid4()) for _ in range(6)]
    try:
        with database.transaction() as conn:
            for file_id in ids:
                conn.execute(
                    "INSERT INTO submissions(file_id,problem_id,source_hash,status,evaluation_mode) "
                    "VALUES (%s,'a_plus_b',%s,'EVALUATING','all_cases')",
                    (file_id, "sha256:" + "a" * 64),
                )
                conn.execute(
                    "INSERT INTO compile_jobs(file_id,task,result) VALUES (%s,%s,%s)",
                    (
                        file_id,
                        Jsonb({"enqueue_seq": 1, "source_hash": "sha256:" + "b" * 64}),
                        Jsonb({"status": "COMPILED", "bin_hash": "sha256:" + "c" * 64}),
                    ),
                )
                for seq in range(1, 4):
                    limits = {"cpu_ms": 1000, "wall_ms": 2000, "mem_bytes": 256 << 20, "out_bytes": 10}
                    conn.execute(
                        "INSERT INTO submission_cases(file_id,test_id,sequence,judge_id,limits) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        (file_id, str(seq), seq, f"{file_id}:{seq}:1", Jsonb(limits)),
                    )
            conn.execute("UPDATE eval_nodes SET slots_used=0,last_heartbeat=now() WHERE role='eval'")
        adaptive = AdaptiveWindow() if adaptive_on else None
        if adaptive:
            for key in ids:
                for i in range(2):
                    adaptive.observe(
                        {
                            "file_id": key,
                            "node_id": cluster.eval_node_ids[0],
                            "source": "runner",
                            "wall_ms": 2,
                            "verdict": "AC",
                            "sequence": i + 1,
                        }
                    )

        def dispatch() -> int:
            return dispatch_once(database, load_policy(), prefetch=prefetch, adaptive=adaptive)

        with ThreadPoolExecutor(max_workers=2) as threads:
            counts = list(threads.map(lambda _: dispatch(), range(2)))
        assert sum(counts) == capacity
        assert dispatch() == 0
        assert cluster.query(
            "SELECT count(*),count(DISTINCT payload->>'judge_id') FROM outbox "
            "WHERE file_id=ANY(%s::uuid[]) AND published_at IS NULL",
            (ids,),
        ) == [(capacity, capacity)]
        assert (
            cluster.query(
                "SELECT count(*) FROM submission_cases WHERE file_id=ANY(%s::uuid[]) AND state='DISPATCHED'", (ids,)
            )[0][0]
            == capacity
        )
        with database.transaction() as conn:
            conn.execute(
                "UPDATE submission_cases SET state='DONE' WHERE file_id=ANY(%s::uuid[]) AND state='DISPATCHED'", (ids,)
            )
            conn.execute("UPDATE eval_nodes SET slots_used=2,last_heartbeat=now() WHERE role='eval'")
        assert dispatch() == capacity
    finally:
        with database.transaction() as conn:
            conn.execute("DELETE FROM outbox WHERE file_id=ANY(%s::uuid[])", (ids,))
            conn.execute("DELETE FROM submissions WHERE file_id=ANY(%s::uuid[])", (ids,))
        database.close()
        cluster.start_process("control", [sys.executable, "-m", "algoos_cli.main", "control"])


@pytest.mark.parametrize(
    ("strategy", "order", "prefetch"),
    [("cache_aware", [2, 3], 0), ("fcfs", [1, 2], 0), ("cache_aware", [2, 3, 4, 1], 1)],
)
def test_dispatch_prefix_and_cache_affinity_in_postgres(
    cluster: LocalCluster, monkeypatch: pytest.MonkeyPatch, strategy: str, order: list[int], prefetch: int
) -> None:
    """Exercise real SQL in an uncommitted fixture, including cost ties and cache location."""
    database = Database(settings(cluster))
    file_id = str(uuid4())
    binary = "sha256:" + "c" * 64
    source = "sha256:" + "a" * 64
    with database.connect() as conn, conn.transaction(force_rollback=True):
        monkeypatch.setattr(database, "transaction", lambda: nullcontext(conn))
        conn.execute("UPDATE eval_nodes SET status='DEAD' WHERE role='eval'")
        for node, hashes in [("eval-cold", []), ("eval-warm", [binary])]:
            conn.execute(
                "INSERT INTO eval_nodes(node_id,role,cached_hashes) VALUES (%s,'eval',%s)", (node, Jsonb(hashes))
            )
        conn.execute(
            "INSERT INTO submissions(file_id,problem_id,source_hash,status,evaluation_mode,scheduling_strategy) "
            "VALUES (%s,'a_plus_b',%s,'EVALUATING','all_cases',%s)",
            (file_id, source, strategy),
        )
        conn.execute(
            "INSERT INTO compile_jobs(file_id,task,result) VALUES (%s,%s,%s)",
            (
                file_id,
                Jsonb({"enqueue_seq": 1, "source_hash": source}),
                Jsonb({"status": "COMPILED", "bin_hash": binary}),
            ),
        )
        for seq, cost in enumerate([1500, 500, 500, 500], 1):
            limits = {"cpu_ms": cost, "wall_ms": 2000, "mem_bytes": 256 << 20, "out_bytes": 1}
            conn.execute(
                "INSERT INTO submission_cases(file_id,test_id,sequence,judge_id,limits) VALUES (%s,%s,%s,%s,%s)",
                (file_id, str(seq), seq, f"{file_id}:{seq}:1", Jsonb(limits)),
            )
        assert dispatch_once(database, load_policy(), prefetch=prefetch) == len(order)
        events = conn.execute("SELECT payload FROM outbox WHERE file_id=%s ORDER BY event_id", (file_id,)).fetchall()
        assert [e["sequence"] for (e,) in events] == order
        assert [e["target_node_id"] for (e,) in events] == ["eval-warm", "eval-cold"] * (1 + prefetch)
        # Simulate a stale reservation. The outbox insert preceding the
        # rejected update must roll back with it, including any valid points.
        retry = [("tasks", payload | {"msg_id": payload["msg_id"] + ":retry"}) for (payload,) in events]
        with pytest.raises(RuntimeError, match="reservation"), conn.transaction():
            conn.execute("UPDATE submission_cases SET state='READY' WHERE judge_id=%s", (events[0][0]["judge_id"],))
            _reserve_batch(conn, events[0][0]["file_id"], retry)
        assert conn.execute("SELECT count(*) FROM outbox WHERE file_id=%s", (file_id,)).fetchone() == (len(order),)
        assert conn.execute(
            "SELECT count(*) FROM submission_cases WHERE file_id=%s AND state='DISPATCHED'", (file_id,)
        ).fetchone() == (len(order),)
        assert recompute_status(conn, file_id, locked_status="EVALUATING") == "EVALUATING"
        conn.execute(
            "UPDATE submission_cases SET state='DONE',verdict=CASE sequence WHEN 1 THEN 'WA' "
            "WHEN 2 THEN 'RE' ELSE 'AC' END WHERE file_id=%s",
            (file_id,),
        )
        assert recompute_status(conn, file_id, locked_status="EVALUATING") == "FINAL"
        assert conn.execute("SELECT verdict FROM submissions WHERE file_id=%s", (file_id,)).fetchone() == ("WA",)


def test_compact_receipt_terminal_ids_and_fresh_batch(cluster, monkeypatch):
    response = cluster.client.post(
        "/api/v1/submissions",
        json={"problem_id": "a_plus_b", "source": code("a_plus_b.cpp"), "evaluation_mode": "all_cases"},
    )
    assert response.status_code == 202
    receipt = response.json()
    assert set(receipt) == {"ver", "file_id", "status", "submitted_at"} and receipt["status"] == "QUEUED"
    key = receipt["file_id"]
    view = cluster.wait_cases_terminal(key)
    assert view["submitted_at"] == receipt["submitted_at"]
    url = "/api/v1/submissions/terminal"
    assert cluster.client.post(url, json=[key] * 1001).status_code == 422
    assert cluster.client.post(url, json=[]).status_code == 422
    items = cluster.client.post(url, json=[key, key, str(uuid4())]).json()["items"]
    assert len(items) == 1 and items[0]["file_id"] == key and items[0]["verdict"] == "AC"
    database = Database(settings(cluster))
    with database.connect() as conn, conn.transaction(force_rollback=True):
        monkeypatch.setattr(database, "transaction", lambda: nullcontext(conn))
        pair = [
            row[0]
            for row in conn.execute("SELECT result FROM eval_results WHERE file_id=%s ORDER BY sequence DESC", (key,))
        ]
        assert len(pair) == 2
        conn.execute("DELETE FROM eval_results WHERE file_id=%s", (key,))
        conn.execute("UPDATE submission_cases SET state='DISPATCHED' WHERE file_id=%s", (key,))
        conn.execute("UPDATE submissions SET status='EVALUATING' WHERE file_id=%s", (key,))
        for result in pair:
            result["msg_id"] += ":fresh"
        assert handle_eval_results(database, load_policy(), pair) == [True, True]
        assert handle_eval_results(database, load_policy(), pair) == [False, False]
        assert conn.execute("SELECT count(*) FROM eval_results WHERE file_id=%s", (key,)).fetchone() == (2,)
