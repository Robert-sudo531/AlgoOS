"""Backpressure, acknowledgement and cancellation across the eval slot boundary."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from algoos_config import Settings
from algoos_eval.agent import EvalAgent
from algoos_nodes.cache import LocalCache
from algoos_nodes.native_client import NodeHealth
from algoos_protocol import load_policy

GOLDEN = Path(__file__).resolve().parents[2] / "protocol/golden/eval_task.json"


def delivery(*, mode: str = "all_cases") -> SimpleNamespace:
    task = json.loads(GOLDEN.read_bytes()) | {"evaluation_mode": mode}
    return SimpleNamespace(data=json.dumps(task).encode(), ack=AsyncMock(), nak=AsyncMock(), in_progress=AsyncMock())


def make_agent(tmp_path: Path, *, asynchronous: int = 1) -> EvalAgent:
    agent = object.__new__(EvalAgent)
    agent.config = SimpleNamespace(node_id="eval-01", max_parallel=1, resource_profile=None)
    agent.settings = Settings(eval_async_results=asynchronous)
    agent.cache = LocalCache(tmp_path / "cache", 0, max_jobs=1)
    agent.semaphore = asyncio.Semaphore(1)
    agent.health = NodeHealth(1)
    agent.cancels = {}
    agent._tasks = set()
    agent.stop = asyncio.Event()
    agent.policy = load_policy()
    agent._paths = AsyncMock(return_value=({}, False))
    agent.native = SimpleNamespace(call=Mock(return_value={"type": "eval_result", "msg_id": "one", "verdict": "AC"}))
    agent.broker = SimpleNamespace(publish=AsyncMock())
    return agent


@pytest.mark.parametrize(
    ("mode", "asynchronous", "running"),
    [
        ("all_cases", 1, 0),
        ("all_cases", 0, 1),
        ("ordered_short_circuit", 1, 1),
    ],
)
async def test_result_ack_after_publish_and_slot_release(
    tmp_path: Path, mode: str, asynchronous: int, running: int
) -> None:
    agent = make_agent(tmp_path, asynchronous=asynchronous)
    message = delivery(mode=mode)
    publishing, release = asyncio.Event(), asyncio.Event()

    async def publish(subject: str, response: dict, msg_id: str) -> None:
        publishing.set()
        await release.wait()

    agent.broker.publish.side_effect = publish
    handler = asyncio.create_task(agent._run_handler(message, agent._handle))
    try:
        await asyncio.wait_for(publishing.wait(), 2)
        message.ack.assert_not_awaited()
        assert agent.health.running == running and agent.semaphore.locked() == bool(running)
    finally:
        release.set()
        await handler
    message.ack.assert_awaited_once()
    message.nak.assert_not_awaited()
    assert agent.health.running == 0


@pytest.mark.parametrize("asynchronous", [0, 1])
async def test_transport_failure_retries_without_fabricating_se(tmp_path: Path, asynchronous: int) -> None:
    agent = make_agent(tmp_path, asynchronous=asynchronous)
    message = delivery()
    agent.broker.publish.side_effect = [TimeoutError("publish"), None]
    await agent._run_handler(message, agent._handle)
    message.ack.assert_not_awaited()
    message.nak.assert_awaited_once()
    assert agent.health.running == 0
    retry = delivery()
    await agent._run_handler(retry, agent._handle)
    retry.ack.assert_awaited_once()
    assert [(c.args[1]["verdict"], c.args[2]) for c in agent.broker.publish.await_args_list] == [("AC", "one")] * 2


async def test_queued_case_renews_lease_and_observes_cancellation(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    message = delivery()
    renewed = asyncio.Event()
    message.in_progress.side_effect = renewed.set
    async with agent.semaphore:
        handler = asyncio.create_task(agent._run_handler(message, agent._handle, ack_wait=1))
        await asyncio.wait_for(renewed.wait(), 2)
        agent.cancels["sub-0001"] = {"all": True, "reason": "USER_CANCELLED"}
    await handler
    agent.native.call.assert_not_called()
    assert agent.broker.publish.await_args.args[1]["verdict"] == "CANCELLED"
    message.ack.assert_awaited_once()


@pytest.mark.parametrize(("role", "limit"), [("eval", 2), ("compile", 1), ("special", 1)])
async def test_pull_stops_at_limit_and_drains_on_shutdown(tmp_path: Path, role: str, limit: int) -> None:
    agent = make_agent(tmp_path)
    agent.role = role
    messages = [delivery() for _ in range(limit + 1)]
    subscription = SimpleNamespace(fetch=AsyncMock(side_effect=[[m] for m in messages]))
    agent.broker.pull = AsyncMock(return_value=subscription)
    release, reached = asyncio.Event(), asyncio.Event()

    async def publish(subject: str, response: dict, msg_id: str) -> None:
        if agent.broker.publish.await_count == limit:
            reached.set()
        await release.wait()

    agent.broker.publish.side_effect = publish
    consumer = asyncio.create_task(agent._consume("tasks", "agents", agent._handle))
    try:
        # With one eval slot the next case can run while the first publish is pending.
        await asyncio.wait_for(reached.wait(), 2)
        assert subscription.fetch.await_count == limit
        assert all(m.ack.await_count == 0 for m in messages)
    finally:
        agent.stop.set()
        release.set()
        await asyncio.wait_for(consumer, 2)
    assert [m.ack.await_count for m in messages] == [1] * limit + [0]
    assert not agent._tasks
