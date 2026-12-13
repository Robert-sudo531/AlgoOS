"""Shared NATS/Redis/cache plumbing for compile, eval and special agents."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

import redis.asyncio as redis
from algoos_config import NodeConfig, Settings, load_policy
from algoos_data.broker import Broker
from algoos_data.object_store import ObjectStore
from algoos_protocol.models import HEARTBEAT_HASH_LIMIT

from algoos_nodes.cache import LocalCache
from algoos_nodes.native_client import NativeClient, NodeHealth
from algoos_nodes.resource_runtime import runtime_identity
from algoos_nodes.worker_trace import WorkerTrace, current, now_us

HEARTBEAT_INTERVAL_S = 2.0
HEARTBEAT_TTL_S = 6
Handler = Callable[[Any], Awaitable[tuple[str, dict] | None]]


class NodeAgentBase:
    role: str = "eval"
    trace: WorkerTrace | None = None

    def __init__(self, config: NodeConfig, settings: Settings | None = None):
        self.config = config
        self.settings = settings or Settings()
        self.policy = load_policy(self.settings)
        self.store = ObjectStore(self.settings)
        self.cache = LocalCache(
            config.cache_root,
            config.cache_max_bytes,
            staging_root=Path(config.work_root) / "cache_staging",
            staging_max_bytes_per_job=config.staging_max_bytes_per_job,
            max_jobs=config.max_parallel,
        )
        if os.environ.get("ALGOOS_WORKER_TRACE") == "1":
            self.trace = WorkerTrace(Path(config.work_root), self.node_id, self.role, config.max_parallel)
        self.native = NativeClient(config.native_socket)
        runtime_identity(config)
        self.broker = Broker(self.settings, self.policy)
        self.redis: redis.Redis | None = None
        self.health = NodeHealth(config.max_parallel)
        self.semaphore = asyncio.Semaphore(config.max_parallel)
        self.stop = asyncio.Event()
        # file_id -> {"all": bool, "boundary": int|None, "judges": set[str],
        #             "generation": int, "reason": str}
        self.cancels: dict[str, dict[str, Any]] = {}
        self.session = f"{config.node_id}-{uuid4().hex[:8]}"
        self._tasks: set[asyncio.Task] = set()

    @property
    def node_id(self) -> str:
        return self.config.node_id

    async def setup(self) -> None:
        self.store.ensure_bucket()
        await self.broker.connect()
        self.redis = redis.from_url(self.settings.redis_url, decode_responses=True)

    async def teardown(self) -> None:
        await self.broker.close()
        if self.redis is not None:
            await self.redis.aclose()
            self.redis = None

    # ---- cancellation ------------------------------------------------
    def check_cancelled(self, file_id: str, judge_id: str, sequence: int) -> bool:
        state = self.cancels.get(file_id)
        if not state:
            return False
        if state.get("all"):
            return True
        boundary = state.get("boundary")
        if boundary is not None and sequence > boundary:
            return True
        return judge_id in state.get("judges", set())

    def cancel_reason(self, file_id: str, judge_id: str, sequence: int) -> str:
        state = self.cancels.get(file_id, {})
        if state.get("all") or (state.get("boundary") is not None and sequence > state["boundary"]):
            return state.get("reason", "SHORT_CIRCUITED")
        if judge_id in state.get("judges", set()):
            return state.get("reason", "USER_CANCELLED")
        return "USER_CANCELLED"

    async def on_cancel(self, message) -> None:
        try:
            from algoos_protocol import loads

            cancel = loads(message.data, self.policy)
            file_id = cancel["file_id"]
            state = self.cancels.setdefault(
                file_id, {"all": False, "boundary": None, "judges": set(), "generation": 0, "reason": "SHORT_CIRCUITED"}
            )
            if cancel["cancel_generation"] < state["generation"]:
                await message.ack()
                return
            state["generation"] = cancel["cancel_generation"]
            state["reason"] = cancel["reason"]
            if cancel["scope"] == "case":
                state["judges"].add(cancel["judge_id"])
            elif cancel["sequence_boundary"] is not None:
                boundary = int(cancel["sequence_boundary"])
                state["boundary"] = boundary if state["boundary"] is None else min(boundary, state["boundary"])
            else:
                state["all"] = True
            if self.role == "eval":
                try:
                    self.native.call(
                        {
                            "cmd": "cancel",
                            "file_id": file_id,
                            "judge_id": cancel.get("judge_id"),
                            "sequence_boundary": cancel.get("sequence_boundary"),
                            "reason": cancel["reason"],
                        }
                    )
                except Exception as error:
                    print(f"[{self.node_id}] native cancel failed: {error}", flush=True)
            await message.ack()
        except Exception as error:
            print(f"[{self.node_id}] cancel handling failed: {error}", flush=True)
            with contextlib.suppress(Exception):
                await message.ack()

    # ---- heartbeat ---------------------------------------------------
    async def heartbeat_loop(self) -> None:
        assert self.redis is not None
        transport = self.policy["transport"]
        while not self.stop.is_set():
            sampled = now_us()
            payload = {
                "node_id": self.node_id,
                "role": self.role,
                "version": "1.0.0",
                "slots_total": self.config.max_parallel,
                "slots_used": self.health.running,
                "load_score": self.health.load_ms,
                "cached_hashes": await asyncio.to_thread(self.cache.hashes, HEARTBEAT_HASH_LIMIT),
                "sent_at_ms": int(asyncio.get_running_loop().time() * 1000),
                "endpoint": self.native.socket_path,
            }
            try:
                if self.config.resource_profile is not None:
                    try:
                        payload["runtime_identity"] = runtime_identity(self.config, strict=False)
                    except (ValueError, OSError) as error:
                        payload["runtime_identity_error"] = str(error)
                await self.redis.setex(f"algoos:heartbeat:{self.node_id}", HEARTBEAT_TTL_S, json.dumps(payload))
                assert self.broker.client is not None
                await self.broker.client.publish(
                    transport["heartbeat_subject"], json.dumps(payload, separators=(",", ":")).encode("utf-8")
                )
                if self.trace:
                    self.trace.write(
                        {
                            "event": "heartbeat",
                            "at_us": sampled,
                            "running": payload["slots_used"],
                            "send_us": now_us() - sampled,
                        }
                    )
            except Exception as error:
                print(f"[{self.node_id}] heartbeat failed: {error}", flush=True)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stop.wait(), timeout=HEARTBEAT_INTERVAL_S)

    # ---- helpers -----------------------------------------------------
    async def publish(self, subject: str, message: dict) -> None:
        if self.config.resource_profile is not None:
            message = message | {"runtime_identity": runtime_identity(self.config)}
        record = current.get()
        if record is not None:
            started = now_us()
            record.update(file_id=message["file_id"], judge_id=message.get("judge_id"), kind=message["type"])
        await self.broker.publish(subject, message, message["msg_id"])
        if record is not None:
            record["publish_us"] = now_us() - started

    def install_signals(self) -> None:
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            with suppress(NotImplementedError):  # pragma: no cover
                loop.add_signal_handler(signum, self.stop.set)

    async def run(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    async def _consume(self, subject: str, durable: str, handler: Handler, ack_wait: int | None = None) -> None:
        from algoos_data.broker import wait_for_message

        lease = ack_wait or self.settings.eval_ack_wait
        if lease <= 0:
            raise ValueError("task acknowledgement timeout must be positive")
        subscription = await self.broker.pull(subject, durable, ack_wait=lease)
        # Eval has a dedicated subject. Shared compile/checker consumers must
        # leave queued work in JetStream for other idle agents to pull.
        limit = self.config.max_parallel * (2 if self.role == "eval" else 1)
        try:
            while not self.stop.is_set():
                if len(self._tasks) >= limit:
                    await asyncio.wait(self._tasks, return_when=asyncio.FIRST_COMPLETED)
                    continue
                message = await wait_for_message(subscription, 1.0)
                if message is None:
                    continue
                task = asyncio.create_task(self._run_handler(message, handler, ack_wait=lease))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        finally:
            if self._tasks:
                await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _run_handler(self, message: Any, handler: Handler, *, ack_wait: int = 60) -> None:
        # asyncio.wait leaves work alive if this wrapper is cancelled. Keep
        # snapshots until native calls finish and renew queued deliveries too.
        work = asyncio.create_task(self._execute(message, handler))
        cancelled = False
        while not work.done():
            try:
                await asyncio.wait({work}, timeout=ack_wait / 3)
                if not work.done():
                    with suppress(Exception):
                        await message.in_progress()
            except asyncio.CancelledError:
                cancelled = True
        work.result()
        if cancelled:
            raise asyncio.CancelledError

    async def _execute(self, message: Any, handler: Handler) -> None:
        arrived = now_us() if self.trace else 0
        token = None
        try:
            async with self.semaphore:
                if self.trace:
                    record = {"event": "task", "received_us": arrived, "start_us": now_us(), "completed": False}
                    token = current.set(record)
                estimate = 1500.0
                self.health.start(estimate)
                try:
                    with self.cache.job():
                        deferred = await handler(message)
                finally:
                    self.health.finish(estimate)
                    if self.trace:
                        record["end_us"] = now_us()
            # The handler may return a self-contained result. Its publish
            # still counts against the pull limit, but needs no native slot.
            if deferred is not None:
                await self.publish(*deferred)
                await message.ack()
            if self.trace:
                record["completed"] = True
        except Exception as error:
            print(f"[{self.node_id}] message failed: {error}", flush=True)
            with suppress(Exception):
                await message.nak()
        finally:
            if self.trace and token is not None:
                current.reset(token)
                record["finished_us"] = now_us()
                self.trace.write(record)
