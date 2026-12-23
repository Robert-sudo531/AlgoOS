"""Submission state machine and final aggregation helpers."""

from __future__ import annotations

import psycopg


def submission_cancelled_by_user(connection: psycopg.Connection, file_id: str) -> bool:
    row = connection.execute("SELECT status FROM submissions WHERE file_id=%s", (file_id,)).fetchone()
    return row is not None and row[0] == "CANCELLED"


def recompute_status(connection: psycopg.Connection, file_id: str, *, locked_status: str) -> str:
    """Recompute once per batch under the parent lock held by the aggregator."""
    # Non-final results need only two flags. Keep the ordering decision in
    # PostgreSQL and retrieve the first non-AC only once the submission drains.
    terminal, special, cancel = connection.execute(
        "SELECT bool_and(state IN ('DONE','CANCELLED')), "
        "bool_or(judge_mode='special' AND state IN ('DISPATCHED','PENDING_SPECIAL')), "
        "(SELECT reason FROM cancel_events WHERE file_id=%s ORDER BY event_id DESC LIMIT 1) "
        "FROM submission_cases WHERE file_id=%s",
        (file_id, file_id),
    ).fetchone()
    if terminal is None or (locked_status == "CANCELLED" and cancel == "USER_CANCELLED"):
        return locked_status
    if terminal:
        first = connection.execute(
            "SELECT verdict, reason FROM submission_cases WHERE file_id=%s "
            "AND verdict IS DISTINCT FROM 'AC' ORDER BY sequence LIMIT 1",
            (file_id,),
        ).fetchone()
        verdict, reason = first or ("AC", "NONE")
        if cancel == "USER_CANCELLED":
            verdict, reason = "CANCELLED", "USER_CANCELLED"
        status = "CANCELLED" if verdict == "CANCELLED" else "FINAL"
        connection.execute(
            "UPDATE submissions SET status=%s, verdict=%s, reason=%s, finalized_at=now() WHERE file_id=%s",
            (status, verdict, reason or "NONE", file_id),
        )
        return status
    if special:
        next_status = "PENDING_SPECIAL"
    elif "SHORT_CIRCUITED" in (locked_status, cancel):
        next_status = "SHORT_CIRCUITED"
    else:
        next_status = "EVALUATING"
    if next_status != locked_status:
        connection.execute("UPDATE submissions SET status=%s WHERE file_id=%s", (next_status, file_id))
    return next_status
