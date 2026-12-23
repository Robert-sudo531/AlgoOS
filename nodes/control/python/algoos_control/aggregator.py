"""Result aggregation, de-duplication and ordered short circuit."""

from __future__ import annotations

import psycopg
from algoos_data.database import Database
from algoos_protocol import normalize, utc_now
from psycopg.types.json import Jsonb

from .submission_state import recompute_status
from .submissions import publish_cancel


def _existing_cancel_boundary(connection: psycopg.Connection, file_id: str) -> int | None:
    row = connection.execute(
        "SELECT MIN(sequence_boundary) FROM cancel_events WHERE file_id=%s AND reason='SHORT_CIRCUITED'", (file_id,)
    ).fetchone()
    return row[0] if row else None


IGNORED_DUPLICATE_FIELDS = {"msg_id", "emitted_at"}


def _equivalent(left: dict, right: dict) -> bool:
    return {key: value for key, value in left.items() if key not in IGNORED_DUPLICATE_FIELDS} == {
        key: value for key, value in right.items() if key not in IGNORED_DUPLICATE_FIELDS
    }


def handle_eval_result(database: Database, policy: dict, payload: dict) -> bool:
    """Persist one result, using the same idempotency rules as batch intake."""
    return handle_eval_results(database, policy, [payload])[0]


def handle_eval_results(database: Database, policy: dict, payloads: list[dict]) -> list[bool]:
    """Commit a bounded result batch and recompute each touched file once.

    All-or-nothing: callers acknowledge only after return. Sorted parent locks
    match cancellation/dispatch ordering and serialize duplicates safely.
    """
    if not 1 <= len(payloads) <= 128:
        raise ValueError("eval result batch must contain 1..128 messages")
    results = [normalize(payload, policy) for payload in payloads]
    if any(result["type"] != "eval_result" or result["stage"] != "eval" for result in results):
        raise ValueError("expected eval-stage results")
    with database.transaction() as connection:
        identifiers = sorted({result["file_id"] for result in results})
        rows = connection.execute(
            "SELECT file_id,status,evaluation_mode FROM submissions WHERE file_id=ANY(%s::uuid[]) "
            "ORDER BY file_id FOR UPDATE",
            (identifiers,),
        ).fetchall()
        submissions = {str(key): (status, mode) for key, status, mode in rows}
        if len(submissions) != len(identifiers):
            raise ValueError("result for an unknown submission")
        if len(results) > 1 and _persist_fresh_batch(connection, results, submissions):
            touched = set(identifiers)
            changed = [True] * len(results)
        else:
            changed = []
            touched = set()
            for result in results:
                accepted = _persist_eval_result(connection, policy, result, submissions[result["file_id"]])
                changed.append(accepted)
                if accepted:
                    touched.add(result["file_id"])
        for file_id in sorted(touched):
            recompute_status(connection, file_id, locked_status=submissions[file_id][0])
    return changed


def _persist_fresh_batch(connection, results, submissions):
    """Batch only distinct first deliveries. Replay and short-circuit keep ordered semantics."""
    if any(mode != "all_cases" or status == "CANCELLED" for status, mode in submissions.values()):
        return False
    judges = [r["judge_id"] for r in results]
    messages = [r["msg_id"] for r in results]
    if len(set(judges)) != len(results) or len(set(messages)) != len(results):
        return False
    with connection.pipeline():
        duplicate = connection.execute("SELECT 1 FROM processed_messages WHERE msg_id=ANY(%s) LIMIT 1", (messages,))
        cases = connection.execute(
            "SELECT c.judge_id,c.file_id,c.sequence,c.judge_mode FROM submission_cases c "
            "WHERE c.judge_id=ANY(%s) AND c.file_id=ANY(%s::uuid[]) "
            "AND NOT EXISTS (SELECT 1 FROM eval_results e WHERE e.judge_id=c.judge_id) "
            "ORDER BY c.judge_id FOR UPDATE OF c",
            (judges, list(submissions)),
        )
    if duplicate.fetchone():
        return False
    known = {judge: (str(file_id), seq, mode) for judge, file_id, seq, mode in cases.fetchall()}
    for r in results:
        case = known.get(r["judge_id"])
        if not case or case[:2] != (r["file_id"], r["sequence"]) or (r["source"] == "special" and case[2] != "special"):
            return False
    # Each writer holds all parent and case locks for this batch. Four
    # set-based statements, independent of the number of distinct points.
    with connection.pipeline():
        connection.execute(
            "INSERT INTO eval_results(judge_id,file_id,test_id,sequence,judge_mode,result) "
            "SELECT item->1->>'judge_id', (item->1->>'file_id')::uuid, item->1->>'test_id', "
            "(item->1->>'sequence')::integer, item->>0, item->1 FROM jsonb_array_elements(%s) AS batch(item)",
            (Jsonb([(known[r["judge_id"]][2], r) for r in results]),),
        )
        connection.execute(
            "UPDATE submission_cases AS c SET state=CASE WHEN b.verdict='CANCELLED' THEN 'CANCELLED' ELSE 'DONE' END,"
            " verdict=b.verdict,reason=b.reason FROM unnest(%s::text[],%s::text[],%s::text[]) "
            "AS b(judge_id,verdict,reason) WHERE c.judge_id=b.judge_id",
            (judges, [r["verdict"] for r in results], [r["reason"] for r in results]),
        )
        connection.execute(
            "INSERT INTO processed_messages(msg_id,consumer) SELECT id,'eval' FROM unnest(%s::text[]) AS t(id)",
            (messages,),
        )
        connection.execute(
            "INSERT INTO processed_messages(msg_id,consumer) SELECT id || ':agg','aggregate' "
            "FROM unnest(%s::text[]) AS t(id) ON CONFLICT (msg_id) DO NOTHING",
            (messages,),
        )
    return True


def _persist_eval_result(connection: psycopg.Connection, policy: dict, result: dict, submission: tuple) -> bool:
    file_id, judge_id = result["file_id"], result["judge_id"]
    # The submission is already locked. Queue independent reads together,
    # then consume their answers in the same order as the idempotency checks.
    with connection.pipeline():
        duplicate = connection.execute("SELECT 1 FROM processed_messages WHERE msg_id=%s", (result["msg_id"],))
        case_query = connection.execute(
            "SELECT sequence, judge_mode FROM submission_cases WHERE judge_id=%s AND file_id=%s FOR UPDATE",
            (judge_id, file_id),
        )
        prior_query = connection.execute("SELECT result FROM eval_results WHERE judge_id=%s", (judge_id,))
    if duplicate.fetchone():
        return False
    case = case_query.fetchone()
    if case is None:
        raise ValueError(f"result for an unknown case: {judge_id}")
    prior = prior_query.fetchone()
    if prior is not None:
        if not _equivalent(prior[0], result):
            # A late/duplicate result that disagrees with the committed one
            # must not poison the durable consumer.  Keep the first result,
            # record the message as processed, and surface the conflict.
            print(f"[aggregator] conflicting duplicate ignored: {judge_id}", flush=True)
        connection.execute(
            "INSERT INTO processed_messages(msg_id,consumer) VALUES (%s,'eval') ON CONFLICT (msg_id) DO NOTHING",
            (result["msg_id"],),
        )
        return False
    sequence, judge_mode = case
    if result["sequence"] != sequence:
        raise ValueError("result sequence does not match the frozen plan")
    if result["source"] == "special" and judge_mode != "special":
        raise ValueError("special result for a normal case")
    with connection.pipeline():
        connection.execute(
            "INSERT INTO eval_results(judge_id,file_id,test_id,sequence,judge_mode,result) VALUES (%s,%s,%s,%s,%s,%s)",
            (judge_id, file_id, result["test_id"], sequence, judge_mode, Jsonb(result)),
        )
        connection.execute(
            "UPDATE submission_cases SET state=%s, verdict=%s, reason=%s WHERE judge_id=%s",
            (
                "CANCELLED" if result["verdict"] == "CANCELLED" else "DONE",
                result["verdict"],
                result["reason"],
                judge_id,
            ),
        )
        connection.execute("INSERT INTO processed_messages(msg_id,consumer) VALUES (%s,'eval')", (result["msg_id"],))
        connection.execute(
            "INSERT INTO processed_messages(msg_id,consumer) VALUES (%s,'aggregate') ON CONFLICT (msg_id) DO NOTHING",
            (result["msg_id"] + ":agg",),
        )

    status, mode = submission
    if status == "CANCELLED":
        pass
    elif mode == "ordered_short_circuit" and result["verdict"] not in ("AC", "CANCELLED"):
        boundary = _existing_cancel_boundary(connection, file_id)
        if boundary is None or sequence < boundary:
            publish_cancel(
                connection,
                policy,
                file_id=file_id,
                origin=result["node_id"],
                scope="submission",
                reason="SHORT_CIRCUITED",
                sequence_boundary=sequence,
            )
    return True


def fallback_to_eval_result(policy: dict, fallback: dict) -> dict:
    """Translate a fallback event into an eval result handled by the aggregator."""
    timestamp = utc_now()
    return normalize(
        {
            "ver": 1,
            "type": "eval_result",
            "msg_id": fallback["msg_id"] + ":result",
            "file_id": fallback["file_id"],
            "correlation_id": fallback["file_id"],
            "problem_id": fallback["problem_id"],
            "test_id": fallback["test_id"],
            "judge_id": fallback["judge_id"],
            "sequence": fallback["sequence"],
            "attempt": fallback["attempt"],
            "emitted_at": timestamp,
            "stage": "eval",
            "status": "FINAL",
            "node_id": fallback["reply_to"]["eval_node_id"],
            "source": "fallback",
            "verdict": fallback["verdict"],
            "reason": fallback["reason"],
            "cpu_ms": None,
            "wall_ms": None,
            "mem_bytes": None,
            "memory_source": None,
            "out_bytes": None,
            "exit_code": None,
            "signal": None,
            "wall_timeout": False,
            "short_circuited": False,
            "stderr_tail": fallback.get("stderr_tail", ""),
            "detail": fallback.get("detail", "") or fallback.get("fallback_reason", ""),
        },
        policy,
    )
