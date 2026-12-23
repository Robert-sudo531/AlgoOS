"""Long-running control plane: ETL loops around the outbox and results."""

from __future__ import annotations

import asyncio
import os
import signal
import time
from contextlib import suppress
from pathlib import Path
from typing import Any
from zlib import crc32

import psycopg
from algoos_config import Settings, load_policy
from algoos_data.broker import Broker, wait_for_message
from algoos_data.database import Database
from algoos_data.object_store import ObjectStore
from algoos_protocol import loads

from .adaptive import AdaptiveWindow
from .aggregator import fallback_to_eval_result, handle_eval_result, handle_eval_results
from .compile_flow import handle_compile_result
from .deployment_mode import DeploymentMode
from .heartbeat import mark_stale, record_heartbeat
from .outbox import publish_pending
from .problem import import_problem, load_problem
from .reaper import reap_once
from .role_binding import RoleBindingError, decode_json
from .scheduler import DISPATCH_BATCH, dispatch_once
from .submissions import upsert_problem


def import_all_problems(database: Database, store: ObjectStore, settings: Settings) -> list[str]:
    imported = []
    for path in sorted(Path(settings.problems_dir).glob("*/problem.json")):
        problem = load_problem(path)
        upsert_problem(database, import_problem(problem, store))
        imported.append(problem.problem_id)
    return imported


class ControlService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.deployment = DeploymentMode.load(self.settings)
        self.placement_plan_id = self.deployment.placement_id
        self.placement_plan = self.deployment.placement
        self.role_roster = self.deployment.roster
        self.policy = load_policy(self.settings)
        if not 0 <= self.settings.db_pool_size <= 64:
            raise ValueError("ALGOOS_DB_POOL_SIZE must be in 0..64")
        if not 0.05 <= self.settings.control_poll_seconds <= 60:
            raise ValueError("ALGOOS_CONTROL_POLL_SECONDS must be in 0.05..60")
        if not 1 <= self.settings.result_batch_size <= 128:
            raise ValueError("ALGOOS_RESULT_BATCH_SIZE must be in 1..128")
        if not 1 <= self.settings.outbox_parallel <= 64:
            raise ValueError("ALGOOS_OUTBOX_PARALLEL must be in 1..64")
        if self.settings.eval_prefetch not in (0, 1):
            raise ValueError("ALGOOS_EVAL_PREFETCH must be 0 or 1")
        if self.settings.eval_adaptive not in (0, 1):
            raise ValueError("ALGOOS_EVAL_ADAPTIVE must be 0 or 1")
        if not 1 <= self.settings.result_workers <= 8:
            raise ValueError("ALGOOS_RESULT_WORKERS must be in 1..8")
        self.adaptive = AdaptiveWindow() if self.settings.eval_adaptive and self.settings.eval_prefetch else None
        self.db = Database(self.settings, pool_size=self.settings.db_pool_size)
        self.store = ObjectStore(self.settings)
        self.stop = asyncio.Event()
        self.trace_dispatch = os.getenv("ALGOOS_TRACE_DISPATCH") == "1"
        self.dispatch_ready = asyncio.Event()
        self.outbox_ready = asyncio.Event()

    async def _consume_compile(self, broker: Broker) -> None:
        subject = self.policy["transport"]["compile_result_subject"]
        subscription = await broker.pull(subject, f"control-compile-{self.settings.control_node_id}")
        while not self.stop.is_set():
            message = await wait_for_message(subscription, 1.0)
            if message is None:
                continue
            try:
                payload = loads(message.data, self.policy)
                if self.role_roster:
                    self.role_roster.validate_identity(
                        payload.get("runtime_identity"), node_id=payload["node_id"], role="compile"
                    )
                await asyncio.to_thread(handle_compile_result, self.db, self.policy, payload)
                self.dispatch_ready.set()
                await message.ack()
            except RoleBindingError as error:
                print(f"[control] rejected compile producer: {error}", flush=True)
                await message.ack()
            except Exception as error:  # keep the stream moving, surface the error
                print(f"[control] compile result error: {error}", flush=True)
                await message.nak()

    async def _consume_eval(self, broker: Broker) -> None:
        subject = self.policy["transport"]["eval_result_subject"]
        subscription = await broker.pull(subject, f"control-eval-{self.settings.control_node_id}")
        # One durable reader avoids duplicate deliveries to independent
        # consumers. Keep the order of *every* result for a given submission.
        queues = [
            asyncio.Queue(maxsize=self.settings.result_batch_size * 2) for _ in range(self.settings.result_workers)
        ]

        async def read_results() -> None:
            while not self.stop.is_set():
                try:
                    # An outstanding backlog permits a short bounded pull.
                    # When idle, deliver the first result immediately.
                    if self.settings.result_batch_size > 1 and any(not q.empty() for q in queues):
                        messages = await subscription.fetch(self.settings.result_batch_size, timeout=0.005)
                    else:
                        message = await wait_for_message(subscription, 1.0)
                        messages = [message] if message is not None else []
                except TimeoutError:
                    continue
                except Exception as error:
                    print(f"[control] eval subscription retry: {error}", flush=True)
                    await self._wait_for_work(self.stop)
                    continue
                for message in messages:
                    try:
                        payload = loads(message.data, self.policy)
                        if self.role_roster:
                            self.role_roster.validate_identity(
                                payload.get("runtime_identity"), node_id=payload["node_id"], role="eval"
                            )
                            if payload.get("source") == "special":
                                self.role_roster.validate_identity(
                                    payload.get("special_runtime_identity"), role="special"
                                )
                        lane = crc32(payload["file_id"].encode()) % len(queues) if len(queues) > 1 else 0
                        await queues[lane].put((message, payload))
                    except RoleBindingError as error:
                        print(f"[control] rejected eval producer: {error}", flush=True)
                        with suppress(Exception):
                            await message.ack()
                    except Exception as error:
                        print(f"[control] eval result error: {error}", flush=True)
                        with suppress(Exception):
                            await message.nak()

        async with asyncio.TaskGroup() as group:
            group.create_task(read_results(), name="eval-reader")
            for lane, queue in enumerate(queues):
                group.create_task(self._write_results(queue, lane), name=f"eval-writer-{lane}")

    async def _write_results(self, queue: asyncio.Queue[tuple[Any, dict]], lane: int) -> None:
        while not self.stop.is_set():
            batch = [await queue.get()]
            # Never wait for more messages to fill a batch.
            while len(batch) < self.settings.result_batch_size and not queue.empty():
                batch.append(queue.get_nowait())
            started = time.monotonic_ns() if self.trace_dispatch else 0
            try:
                accepted = await asyncio.to_thread(handle_eval_results, self.db, self.policy, [p for _, p in batch])
            except Exception as error:
                print(f"[control] eval batch retry individually: {error}", flush=True)
                for message, payload in batch:
                    try:
                        fresh = await asyncio.to_thread(handle_eval_result, self.db, self.policy, payload)
                    except Exception as individual:
                        print(f"[control] eval result error: {individual}", flush=True)
                        with suppress(Exception):
                            await message.nak()
                    else:
                        await self._confirm_result(message, payload, fresh)
            else:
                for (message, payload), fresh in zip(batch, accepted, strict=True):
                    await self._confirm_result(message, payload, fresh)
            if self.trace_dispatch:
                elapsed = (time.monotonic_ns() - started) // 1000
                print(f"result_lane={lane} batch={len(batch)} elapsed_us={elapsed} queued={queue.qsize()}", flush=True)

    async def _confirm_result(self, message: Any, payload: dict, fresh: bool) -> None:
        # A redelivery after a lost ACK must not train the estimator twice.
        if fresh:
            if self.adaptive is not None:
                self.adaptive.observe(payload)
            self.dispatch_ready.set()
        try:
            await message.ack()
        except Exception as error:
            print(f"[control] eval ack retry: {error}", flush=True)
            with suppress(Exception):
                await message.nak()

    async def _consume_fallback(self, broker: Broker) -> None:
        subject = self.policy["transport"]["fallback_subject"]
        subscription = await broker.pull(subject, f"control-fallback-{self.settings.control_node_id}")
        while not self.stop.is_set():
            message = await wait_for_message(subscription, 1.0)
            if message is None:
                continue
            try:
                fallback = loads(message.data, self.policy)
                if self.role_roster:
                    self.role_roster.validate_identity(fallback.get("runtime_identity"), role="special")
                result = fallback_to_eval_result(self.policy, fallback)
                if fallback.get("runtime_identity") is not None:
                    result["special_runtime_identity"] = fallback["runtime_identity"]
                await asyncio.to_thread(handle_eval_result, self.db, self.policy, result)
                self.dispatch_ready.set()
                await message.ack()
            except RoleBindingError as error:
                print(f"[control] rejected fallback producer: {error}", flush=True)
                await message.ack()
            except Exception as error:
                print(f"[control] fallback error: {error}", flush=True)
                await message.nak()

    async def _consume_heartbeat(self, broker: Broker) -> None:
        subject = self.policy["transport"]["heartbeat_subject"]
        subscription = await broker.pull(subject, f"control-heartbeat-{self.settings.control_node_id}")
        while not self.stop.is_set():
            message = await wait_for_message(subscription, 1.0)
            if message is None:
                continue
            try:
                payload = decode_json(message.data)
                await asyncio.to_thread(record_heartbeat, self.db, payload, self.role_roster)
                self.dispatch_ready.set()
                await message.ack()
            except Exception as error:
                print(f"[control] heartbeat error: {error}", flush=True)
                await message.ack()

    async def _control_heartbeat_loop(self) -> None:
        """Keep the control plane visible as one node in the cluster view."""
        while not self.stop.is_set():
            payload = {
                "node_id": self.settings.control_node_id,
                "role": "control",
                "version": "1.0.0",
                "slots_total": 1,
                "slots_used": 0,
                "load_score": 0.0,
                "cached_hashes": [],
                "sent_at_ms": int(time.time() * 1000),
            }
            try:
                await asyncio.to_thread(record_heartbeat, self.db, payload, self.role_roster)
            except Exception as error:
                print(f"[control] heartbeat failed: {error}", flush=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(self.stop.wait(), timeout=5.0)

    async def _wait_for_work(self, event: asyncio.Event) -> None:
        with suppress(TimeoutError):
            await asyncio.wait_for(event.wait(), timeout=self.settings.control_poll_seconds)

    async def _notification_loop(self) -> None:
        """Cross-process wakeups arrive only after the writer commits.

        Dedicated autocommit LISTEN connection; reconnect plus a periodic
        inspection makes notification loss safe.
        """
        while not self.stop.is_set():
            try:
                connection = await psycopg.AsyncConnection.connect(
                    self.settings.db_dsn,
                    autocommit=True,
                    connect_timeout=5,
                )
                async with connection:
                    await connection.execute("LISTEN algoos_work")
                    self.dispatch_ready.set()
                    self.outbox_ready.set()
                    while not self.stop.is_set():
                        async for notification in connection.notifies(timeout=1.0):
                            if notification.payload == "outbox":
                                self.outbox_ready.set()
                            else:
                                self.dispatch_ready.set()
            except Exception as error:
                print(f"[control] work notifications reconnecting: {error}", flush=True)
                with suppress(TimeoutError):
                    await asyncio.wait_for(self.stop.wait(), timeout=self.settings.control_poll_seconds)

    async def _publish_loop(self, broker: Broker) -> None:
        while not self.stop.is_set():
            self.outbox_ready.clear()
            try:
                published = await publish_pending(self.db, broker, self.policy, parallel=self.settings.outbox_parallel)
            except Exception as error:
                print(f"[control] outbox error: {error}", flush=True)
                published = 0
            if published >= 128:
                await asyncio.sleep(0)
                continue
            await self._wait_for_work(self.outbox_ready)

    async def _dispatch_loop(self) -> None:
        while not self.stop.is_set():
            self.dispatch_ready.clear()
            dispatched = 0
            try:
                dispatched = await asyncio.to_thread(
                    dispatch_once,
                    self.db,
                    self.policy,
                    alive_seconds=self.settings.stale_seconds,
                    plan=self.placement_plan,
                    plan_id=self.placement_plan_id,
                    roster=self.role_roster,
                    prefetch=self.settings.eval_prefetch,
                    adaptive=self.adaptive,
                )
            except Exception as error:
                print(f"[control] dispatch error: {error}", flush=True)
            if self.trace_dispatch:
                print(f"dispatch_count={dispatched}", flush=True)
            if dispatched >= DISPATCH_BATCH:
                await asyncio.sleep(0)
                continue
            await self._wait_for_work(self.dispatch_ready)

    async def _stale_loop(self) -> None:
        while not self.stop.is_set():
            try:
                await asyncio.to_thread(mark_stale, self.db, self.settings.stale_seconds)
                reaped = await asyncio.to_thread(reap_once, self.db, stale_seconds=self.settings.stale_seconds)
                if reaped:
                    self.dispatch_ready.set()
                    print(f"[control] re-queued {reaped} stranded case(s)", flush=True)
            except Exception as error:
                print(f"[control] stale/reaper error: {error}", flush=True)
            await asyncio.sleep(self.settings.reaper_interval)

    async def run(self) -> None:
        self.db.wait_ready()
        print(f"[control] migrations: {self.db.migrate()}", flush=True)
        self.store.ensure_bucket()
        imported = import_all_problems(self.db, self.store, self.settings)
        print(f"[control] problems ready: {', '.join(imported) or '(none)'}", flush=True)
        broker = Broker(self.settings, self.policy)
        await broker.connect()
        print(f"[control] connected to {self.settings.nats_url}", flush=True)
        tasks = [
            asyncio.create_task(self._notification_loop(), name="notifications"),
            asyncio.create_task(self._publish_loop(broker), name="outbox"),
            asyncio.create_task(self._dispatch_loop(), name="dispatch"),
            asyncio.create_task(self._consume_compile(broker), name="compile"),
            asyncio.create_task(self._consume_eval(broker), name="eval"),
            asyncio.create_task(self._consume_fallback(broker), name="fallback"),
            asyncio.create_task(self._consume_heartbeat(broker), name="heartbeat"),
            asyncio.create_task(self._control_heartbeat_loop(), name="control-heartbeat"),
            asyncio.create_task(self._stale_loop(), name="stale"),
        ]
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            with suppress(NotImplementedError):  # pragma: no cover - non-main thread
                loop.add_signal_handler(signum, self.stop.set)
        await self.stop.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await broker.close()
        self.db.close()
        print("[control] stopped", flush=True)

    def request_stop(self) -> None:
        self.stop.set()
