"""Read-only A2 preflight checks from the isolated replay VM."""
import asyncio
import json
import os

import httpx
import psycopg
from algoos_config import Settings
from algoos_data.broker import Broker
from algoos_protocol import load_policy

s = Settings()
with httpx.Client(base_url=os.environ["ALGOOS_API"], headers={"Authorization": "Bearer " + s.api_token},
                  trust_env=False, timeout=5) as client:
    def get(path):
        r = client.get(path)
        r.raise_for_status()
        return r.json()

    health = get("/healthz")
    assert health["status"] == "ok" and health["planning_mode"] == "roles"
    nodes = get("/api/v1/nodes")["items"]
    expected = {
        "compile-80-a2-01": ("compile", 12),
        "eval-80-a2-01": ("eval", 12),
        "eval-80-a2-02": ("eval", 18),
        "special-80-a2-01": ("special", 6),
    }
    observed = {
        n["node_id"]: (n["role"], n["slots_total"])
        for n in nodes
        if n["node_id"] in expected and n["admitted"] and n["status"] == "ALIVE"
        and n["slots_used"] == 0 and n["cached_hashes"] == 0
    }
    assert observed == expected, observed
    problems = {p["problem_id"]: len(p["tests"]) for p in get("/api/v1/problems")["items"]}
    assert problems == dict(zip(("cf991" + n for n in "ABCDEF"), (76, 61, 69, 72, 61, 222), strict=True)), problems

with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
    counts = {}
    for table in ("submissions", "compile_jobs", "submission_cases", "eval_results", "outbox"):
        count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        counts[table] = count
        assert count == 0, counts
    migrations = [v for (v,) in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
    assert migrations[-1] == "006_dispatch_notifications.sql", migrations


async def stream():
    from dataclasses import replace
    policy = load_policy(s.policy_path)
    broker = Broker(replace(s, ensure_stream=False), policy)
    await broker.connect()
    try:
        info = await broker.js.stream_info(policy["transport"]["stream_name"])
        return {"messages": info.state.messages, "bytes": info.state.bytes}
    finally:
        await broker.close()


print(json.dumps(dict(health=health, nodes=nodes, problems=problems, counts=counts, migrations=migrations, stream=asyncio.run(stream())),
                 indent=2))
