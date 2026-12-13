"""Real services: pooling, commit wakeups, dispatch reservations and recovery."""

from __future__ import annotations

import asyncio
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
from algoos_config import Settings
from algoos_control.aggregator import handle_eval_results
from algoos_control.control_service import ControlService
from algoos_control.scheduler import dispatch_once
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
        log_dir=tmp_path_factory.mktemp("performance-logs"),
    ) as running:
        yield running


def settings(cluster):
    return Settings(db_dsn=cluster.env["ALGOOS_DB_DSN"])


def code(name):
    return (ROOT / "tests/fixtures/submissions" / name).read_text()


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


def test_two_dispatchers_reserve_at_most_capacity_and_release_without_heartbeat(cluster):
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
        with ThreadPoolExecutor(max_workers=2) as threads:
            counts = list(threads.map(lambda _: dispatch_once(database, load_policy()), range(2)))
        assert sum(counts) == 2
        assert (
            cluster.query(
                "SELECT count(*) FROM submission_cases WHERE file_id=ANY(%s::uuid[]) AND state='DISPATCHED'", (ids,)
            )[0][0]
            == 2
        )
        with database.transaction() as conn:
            conn.execute(
                "UPDATE submission_cases SET state='DONE' WHERE file_id=ANY(%s::uuid[]) AND state='DISPATCHED'", (ids,)
            )
            conn.execute("UPDATE eval_nodes SET slots_used=2,last_heartbeat=now() WHERE role='eval'")
        assert dispatch_once(database, load_policy()) == 2
    finally:
        with database.transaction() as conn:
            conn.execute("DELETE FROM outbox WHERE file_id=ANY(%s::uuid[])", (ids,))
            conn.execute("DELETE FROM submissions WHERE file_id=ANY(%s::uuid[])", (ids,))
        database.close()
        cluster.start_process("control", [sys.executable, "-m", "algoos_cli.main", "control"])


@pytest.mark.parametrize(("strategy", "order"), [("cache_aware", [2, 3]), ("fcfs", [1, 2])])
def test_dispatch_prefix_and_cache_affinity_in_postgres(
    cluster: LocalCluster, monkeypatch: pytest.MonkeyPatch, strategy: str, order: list[int]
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
        assert dispatch_once(database, load_policy()) == 2
        events = conn.execute("SELECT payload FROM outbox WHERE file_id=%s ORDER BY event_id", (file_id,)).fetchall()
        assert [e["sequence"] for (e,) in events] == order
        assert [e["target_node_id"] for (e,) in events] == ["eval-warm", "eval-cold"]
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
