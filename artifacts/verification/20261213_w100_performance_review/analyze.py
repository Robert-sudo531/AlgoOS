"""Read-only W100 review; usage: python analyze.py REPO [OUTPUT_JSON].

Imports the reviewed checkout with bytecode disabled. Scheduler probes use a
synthetic in-memory connection, never a PostgreSQL connection or live service.
The SQL counts describe this fixture, not observed cloud timings.
"""

import collections
import contextlib
import gzip
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
import sys
from uuid import UUID

sys.dont_write_bytecode = True
repo = Path(sys.argv[1]).resolve()
evidence = repo / "artifacts/verification/20261212T031448Z_server16_kvm"


def read_json(path):
    return json.loads(path.read_text())


def quantile(values, q):
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


groups = {
    "A1": "a1-patched-w100",
    "A2": "rehearsal-handoff/results/T2/a2",
    "D1_single": "d1-single-w100",
    "D1_four": "d1-four-w100",
    "D2": "d2-w100",
    "D4": "d4-w100",
}
out = {"review_date": "2026-12-13", "reviewed_commit": "2413d3c871dbf9b419f986f269734d496ca2b6c4",
       "scope": "archived data and synthetic SQL counts; no live service",
       "groups": {}, "inputs_sha256": {}}
for name, sub in groups.items():
    directory = evidence / sub
    summary = read_json(directory / "summary.json")
    out["groups"][name] = summary
    for filename in ("summary.json", "run.json", "events.jsonl", "source-manifest.json"):
        path = directory / filename
        if path.is_file():
            out["inputs_sha256"][str(path.relative_to(repo))] = hashlib.sha256(path.read_bytes()).hexdigest()
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    acceptance = [x for x in events if x["event"] == "accepted"]
    assert len(acceptance) == 100 and summary["terminal"] == 100
    summary["unique_sources"] = len({x["source_id"] for x in acceptance})
    terminals = [x for x in events if x["event"] == "terminal"]
    if name == "A1":
        server_turnaround = [(datetime.fromisoformat(x["service_end"]) -
                              datetime.fromisoformat(x["service_submit"])).total_seconds() for x in terminals]
        summary["server_turnaround_p50_s"] = quantile(server_turnaround, .5)
        run = read_json(directory / "run.json")
        start = datetime.fromisoformat(run["started_at"])
        observation_delays = [(start.timestamp() + x["observed_s"] -
                               datetime.fromisoformat(x["service_end"]).timestamp()) for x in terminals]
        summary["observation_delay_p50_s"] = quantile(observation_delays, .5)
        summary["observation_delay_max_s"] = max(observation_delays)

for name in ("A1", "A2"):
    directory = evidence / groups[name]
    detail_path = directory / "details.jsonl.gz"
    out["inputs_sha256"][str(detail_path.relative_to(repo))] = hashlib.sha256(detail_path.read_bytes()).hexdigest()
    wall, cpu, hits, verdicts, point_keys = [], [], collections.Counter(), collections.Counter(), set()
    result_keys = set()
    with gzip.open(directory / "details.jsonl.gz", "rt") as stream:
        for line in stream:
            item = json.loads(line)
            result_keys.update(item["result"])
            for case in item["result"]["per_test"]:
                point_keys.update(case)
                wall.append(case["wall_ms"])
                cpu.append(case["cpu_ms"])
                hits[str(case["cache_hit"])] += 1
                verdicts[case["verdict"]] += 1
    assert len(wall) == out["groups"][name]["actual_points"] == 7509
    out["groups"][name]["native_point_stats"] = {
        "count": len(wall), "wall_sum_s": sum(wall) / 1000,
        "wall_p50_ms": quantile(wall, .5), "wall_p95_ms": quantile(wall, .95),
        "wall_max_ms": max(wall), "cpu_sum_s": sum(cpu) / 1000,
        "cache_counts": dict(hits), "cache_hit_fraction": hits["True"] / len(wall),
        "verdicts": dict(verdicts), "point_keys": sorted(point_keys), "result_keys": sorted(result_keys),
        "interpretation": "native sandbox wall excludes Agent/control stages; sums overlap in parallel",
    }

out["ratios"] = {
    "A1_over_D1four_batch_time": out["groups"]["A1"]["first_send_to_last_observed_s"] /
                                 out["groups"]["D1_four"]["first_send_to_last_observed_s"],
    "A2_over_D2_batch_time": out["groups"]["A2"]["first_send_to_last_observed_s"] /
                             out["groups"]["D2"]["first_send_to_last_observed_s"],
    "D1_four_over_single_point_rate": out["groups"]["D1_four"]["points_s"] /
                                      out["groups"]["D1_single"]["points_s"],
}

# Compare ordered manifests and accepted source/hash/dialect sets. Concurrent
# POSTs sharing one due time can occur in a different event-file order.
accepted_signatures = {}
manifests = {}
intent_orders = {}
for name, sub in groups.items():
    lines = (evidence / sub / "events.jsonl").read_text().splitlines()
    by_id = {x["source_id"]: (x.get("source_hash"), x.get("language"))
             for line in lines if (x := json.loads(line))["event"] == "accepted"}
    intents = [x["source_id"] for line in lines if (x := json.loads(line))["event"] == "submit_intent"]
    accepted_signatures[name] = sorted((s, *values) for s, values in by_id.items())
    manifests[name] = read_json(evidence / sub / "source-manifest.json")
    intent_orders[name] = intents
out["same_accepted_source_hash_language"] = {name: sig == accepted_signatures["A1"]
                                              for name, sig in accepted_signatures.items()}
out["same_ordered_manifest"] = {name: manifest == manifests["A1"] for name, manifest in manifests.items()}
out["same_event_file_intent_order"] = {name: order == intent_orders["A1"]
                                        for name, order in intent_orders.items()}
out["target_problem_counts"] = dict(collections.Counter(x["target_problem"] for x in manifests["A1"]))
assert all(out["same_accepted_source_hash_language"].values())
assert all(out["same_ordered_manifest"].values())

# Invoke the real dispatch_once with valid payloads and synthetic SQL responses.
for part in ["nodes/control/python", "nodes/data/python", "nodes/workers/public/python"]:
    sys.path.insert(0, str(repo / part))
from algoos_control.scheduler import dispatch_once


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeDB:
    def __init__(self, free_slots):
        self.used = 2 - free_slots
        self.queries = collections.Counter()
        self.writes = collections.Counter()
        self.case_rows_returned = 0

    @contextlib.contextmanager
    def transaction(self, **kwargs):
        yield self

    def execute(self, sql, params=None):
        if sql.startswith("SELECT file_id, problem_id"):
            self.queries["select_submissions"] += 1
            return Rows([(UUID(int=i), "cf991A", "cache_aware", "all_cases", 4,
                          datetime(2026, 12, 12, tzinfo=timezone.utc)) for i in range(1, 65)])
        if sql.startswith("SELECT node_id,"):
            self.queries["select_nodes"] += 1
            row = ("eval-11", 2, self.used, 0.0, [])
            if "resource_profile_sha256" in sql:
                row += ("eval", "p16-a1-01", "a" * 64, "v1", 200000, 100000, 2 << 30)
            return Rows([row])
        if "FROM compile_jobs" in sql:
            self.queries["select_compile_jobs"] += 1
            return Rows([({"status": "COMPILED", "bin_hash": "sha256:" + "a" * 64},
                          {"enqueue_seq": 1, "source_hash": "sha256:" + "b" * 64})])
        if "FROM problems" in sql:
            self.queries["select_problems"] += 1
            return Rows([("sha256:" + "c" * 64, {"compare_mode": "common"})])
        if sql.startswith("SELECT test_id,"):
            self.queries["select_cases"] += 1
            self.case_rows_returned += 76
            limits = {"cpu_ms": 1000, "wall_ms": 2000, "mem_bytes": 268435456, "out_bytes": 100,
                      "input_hash": "sha256:" + "d" * 64, "answer_hash": "sha256:" + "e" * 64}
            return Rows([(f"{i:03}", i, f"{params[0]}:{i:03}:1", "READY", "normal", limits, 0)
                         for i in range(1, 77)])
        if sql.startswith(("INSERT ", "UPDATE ")):
            self.writes["insert_outbox" if sql.startswith("INSERT") else "update_submission_cases"] += 1
            return Rows([])
        raise AssertionError(f"unexpected SQL: {sql}")


class FakeRoster:
    sha256 = "a" * 64

    def matches_row(self, row):
        return row["node_id"] == "eval-11"


policy = read_json(repo / "protocol/policy_v1.json")
out["synthetic_scheduler_probes"] = []
for free_slots in [0, 2]:
    db = FakeDB(free_slots)
    dispatched = dispatch_once(db, policy, roster=FakeRoster())
    assert dispatched == free_slots
    assert db.queries["select_cases"] == 64
    out["synthetic_scheduler_probes"].append({
        "mode": "roles", "submissions": 64, "cases_per_submission": 76, "initial_free_eval_slots": free_slots,
        "dispatched": dispatched, "selects": sum(db.queries.values()),
        "select_counts": dict(db.queries), "case_rows_returned": db.case_rows_returned,
        "write_counts": dict(db.writes),
        "scope": "synthetic SQL responses; counts only, no network timings or measured speedup",
    })

for path in ["nodes/control/python/algoos_control/scheduler.py",
             "nodes/control/python/algoos_control/outbox.py",
             "nodes/control/python/algoos_control/control_service.py",
             "nodes/control/python/algoos_control/aggregator.py",
             "nodes/control/python/algoos_control/submission_state.py",
             "nodes/data/python/algoos_data/database.py",
             "nodes/workers/public/python/algoos_nodes/agent_base.py",
             "nodes/workers/public/python/algoos_nodes/cache.py",
             "nodes/workers/public/cpp/src/sandbox/sandbox.cpp"]:
    out["inputs_sha256"][path] = hashlib.sha256((repo / path).read_bytes()).hexdigest()

if len(sys.argv) > 2:
    Path(sys.argv[2]).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({"ratios": out["ratios"], "pairing": out["same_accepted_source_hash_language"],
                  "manifest_pairing": out["same_ordered_manifest"],
                  "A1_stats": out["groups"]["A1"]["native_point_stats"],
                  "observation_delay_max_s": out["groups"]["A1"]["observation_delay_max_s"],
                  "scheduler_probes": out["synthetic_scheduler_probes"]}, ensure_ascii=False, indent=2))
