"""Transactional outbox: persist an event first, publish it afterwards."""

from __future__ import annotations

import asyncio
from typing import Any

import psycopg
from algoos_data.broker import Broker
from algoos_data.database import Database
from algoos_protocol import normalize
from psycopg.types.json import Jsonb


def add_event(connection: psycopg.Connection, file_id: str, subject: str, payload: dict,
              policy: dict) -> str:
    normalized = normalize(payload, policy)
    connection.execute(
        "INSERT INTO outbox(msg_id, file_id, subject, payload) VALUES (%s,%s,%s,%s)",
        (normalized["msg_id"], file_id, subject, Jsonb(normalized)))
    return normalized["msg_id"]


def pending_events(database: Database, limit: int = 128) -> list[dict[str, Any]]:
    with database.transaction(row_factory=None) as connection:
        rows = connection.execute(
            "SELECT event_id, subject, payload FROM outbox "
            "WHERE published_at IS NULL ORDER BY event_id LIMIT %s", (limit,)).fetchall()
    return [{"event_id": row[0], "subject": row[1], "payload": row[2]} for row in rows]


def mark_published(database: Database, event_ids: list[int]) -> None:
    if event_ids:
        with database.transaction() as connection:
            connection.execute("UPDATE outbox SET published_at=now() WHERE event_id = ANY(%s)", (event_ids,))


async def publish_pending(database: Database, broker: Broker, policy: dict,
                          limit: int = 128, *, parallel: int = 8) -> int:
    """Publish at most ``limit`` pending events; return the number published.

    A crash between publish and the ``published_at`` update can re-publish an
    event.  ``msg_id`` is stable, so JetStream de-duplicates within its
    duplicate window and consumers remain idempotent beyond it.
    """
    if not 1 <= parallel <= 64 or not 1 <= limit <= 1024:
        raise ValueError("outbox parallel/limit out of range")
    events = await asyncio.to_thread(pending_events, database, limit)
    semaphore = asyncio.Semaphore(parallel)

    async def publish(event):
        async with semaphore:
            await broker.publish(event["subject"], event["payload"], event["payload"]["msg_id"])

    results = await asyncio.gather(*(publish(event) for event in events), return_exceptions=True)
    succeeded = [event["event_id"] for event, result in zip(events, results, strict=True)
                 if not isinstance(result, BaseException)]
    # Confirm only acknowledged publishes. A crash before this commit safely
    # republishes stable msg_ids; failed publishes stay pending for retry.
    await asyncio.to_thread(mark_published, database, succeeded)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return len(succeeded)
