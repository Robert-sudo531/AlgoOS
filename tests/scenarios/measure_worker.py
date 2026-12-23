"""Measure eval slot occupancy in a disposable local role cluster with short C++ tasks."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import itertools
import json
import math
import statistics
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from algoos_testing.local_cluster import ROOT
from algoos_testing.role_cluster import RoleCluster
from psycopg.types.json import Jsonb

from experiments.runner.prepare_codeforces import prepare

POINTS = 76
SUBMISSIONS = 6
CONTEST = ROOT / "assets/contests/codeforces991"
W100 = ROOT / "artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/source-manifest.json"


class CF991Cluster(RoleCluster):
    """The six reviewed opening submissions from the pilot. Keep the original bytes and dialects."""

    def _prepare_problems(self) -> None:
        super()._prepare_problems()
        target = self.root / "contest"
        prepare(CONTEST, target, {"A": "common"})
        (self.root / "problems/cf991A").symlink_to(target / "cf991A", target_is_directory=True)

    def submit_window(self) -> dict[str, dict[str, Any]]:
        if not self.full_sandbox:
            raise ValueError("CF991 requires the full sandbox")
        rows = json.loads(W100.read_bytes())[:SUBMISSIONS]
        if len({r["source_hash"] for r in rows}) != SUBMISSIONS or any(r["target_problem"] != "A" for r in rows):
            raise ValueError("unexpected W100 opening window")
        sources = []
        with ZipFile(CONTEST / "sources.zip") as archive:
            for row in rows:
                source = archive.read(f"submissions/A/{row['submission_id']}.cpp")
                if "sha256:" + hashlib.sha256(source).hexdigest() != row["source_hash"]:
                    raise ValueError("source differs from pilot manifest")
                sources.append(source.decode("utf-8"))
        # Use a burst as in the fixture test. Do not claim the W100 arrival schedule.
        return {
            self.submit(
                "cf991A", source, language=row["language"], evaluation_mode="all_cases", strategy="cache_aware"
            ): row
            for row, source in zip(rows, sources, strict=True)
        }


def expand_fixture(cluster: RoleCluster) -> None:
    """Repeat the two A+B cases in the disposable database without changing the fixture files."""
    config = cluster.query("SELECT config FROM problems WHERE problem_id='a_plus_b'")[0][0]
    tests = config["tests"]
    expanded = [tests[i % len(tests)] for i in range(POINTS)]
    config["tests"] = [test | {"case_id": f"{i:02}"} for i, test in enumerate(expanded, 1)]
    for key in ("case_hashes", "out_bytes"):
        config[key] = {f"{i:02}": config[key][test["case_id"]] for i, test in enumerate(expanded, 1)}
    cluster.execute("UPDATE problems SET config=%s WHERE problem_id='a_plus_b'", (Jsonb(config),))


def distribution(values: list[int]) -> dict[str, float]:
    if not values:
        return {}
    return {"median": statistics.median(values), "p95": sorted(values)[math.ceil(len(values) * 0.95) - 1]}


def summarize(events: list[dict[str, Any]], normal: set[str], eval_nodes: tuple[str, ...]) -> dict[str, Any]:
    tasks = [e for e in events if e["event"] == "task"]
    assert all(t["completed"] for t in tasks)
    rows = [t for t in tasks if t["file_id"] in normal and t["cmd"] == "run"]
    assert len(rows) == len({t["judge_id"] for t in rows}) == POINTS * SUBMISSIONS
    start, end = min(t["start_us"] for t in rows), max(t["end_us"] for t in rows)
    busy = sum(t["end_us"] - t["start_us"] for t in rows)
    gaps, same_file, intervals, beats = [], [], [], []
    counts, slots, peak = {}, {}, {}
    for node in eval_nodes:
        jobs = sorted((t for t in rows if t["node"] == node), key=lambda t: t["start_us"])
        assert jobs and all(t["slots"] == jobs[0]["slots"] for t in jobs)
        slots[node] = jobs[0]["slots"]
        counts[node] = len(jobs)
        # Multi-slot semaphores have no lane IDs. Compute exact overlap from
        # interval endpoints and report individual gaps only for single slots.
        endpoints = [(t["start_us"], 1) for t in jobs] + [(t["end_us"], -1) for t in jobs]
        peak[node] = max(itertools.accumulate(delta for _, delta in sorted(endpoints)))
        assert peak[node] <= slots[node]
        if slots[node] == 1:
            for a, b in itertools.pairwise(jobs):
                gap = b["start_us"] - a["end_us"]
                assert gap >= 0
                gaps.append(gap)
                if a["file_id"] == b["file_id"]:
                    same_file.append(gap)
        samples = [e for e in events if e["node"] == node and e["event"] == "heartbeat"]
        intervals.extend(b["at_us"] - a["at_us"] for a, b in itertools.pairwise(samples) if start <= b["at_us"] <= end)
        beats.extend(s["running"] for s in samples if start <= s["at_us"] <= end)
    hits = [t for t in rows if all(o["hit"] for o in t["objects"].values())]
    special = {cmd: [t for t in tasks if t["cmd"] == cmd] for cmd in ("run_raw", "judge")}
    assert len(special["run_raw"]) == len(special["judge"]) == 6
    assert {t["judge_id"] for t in special["run_raw"]} == {t["judge_id"] for t in special["judge"]}
    for task in rows + special["run_raw"] + special["judge"]:
        assert task["sandbox"]["cgroup_attached"]
        assert task["wall_ms"] == task["sandbox"]["run_us"] // 1000
    assert all(set(t["objects"]) == {"input", "bin"} for t in special["run_raw"])
    assert all(set(t["objects"]) == {"input", "answer", "output", "checker"} for t in special["judge"])
    return {
        "normal_points": len(rows),
        "by_node": counts,
        "slots": slots,
        "peak_active": peak,
        "eval_span_s": (end - start) / 1e6,
        "agent_busy_fraction": busy / ((end - start) * sum(slots.values())),
        "cache_hits": len(hits),
        "heartbeat_samples": len(beats),
        "heartbeat_running": sum(beats),
        "heartbeat_interval_us": distribution(intervals),
        "idle_us": distribution(gaps),
        "same_submission_idle_us": distribution(same_file),
        "slot_wait_us": distribution([t["start_us"] - t["received_us"] for t in rows]),
        "handler_us": distribution([t["end_us"] - t["start_us"] for t in rows]),
        "hit_cache_total_us": distribution([t["cache_us"] for t in hits]),
        "hit_rpc_us": distribution([t["rpc_us"] for t in hits]),
        "publish_us": distribution([t["publish_us"] for t in rows]),
        "hit_cache_us": {
            key: distribution([sum(o[key] for o in t["objects"].values()) for t in hits])
            for key in ("read_verify_us", "snapshot_us")
        },
        "cgroup_attached": sum(int(t["sandbox"]["cgroup_attached"]) for t in rows),
        "sandbox": {
            key: distribution([t["sandbox"][key] for t in rows])
            for key in rows[0].get("sandbox", {})
            if key.endswith("_us")
        },
        "special": {
            cmd: {"points": len(group), "rpc_us": distribution([t["rpc_us"] for t in group])}
            for cmd, group in special.items()
        },
    }


def measure(cluster: RoleCluster, output: Path, *, trace: bool) -> dict[str, Any]:
    budgets = {}
    for node in cluster.node_ids:
        item = cluster.records[node]
        path = cluster.ctl("show", item["slice"], "--property=ControlGroup", "--value").stdout.strip()
        root = Path("/sys/fs/cgroup") / path.lstrip("/")
        cpu = [int(x) for x in (root / "cpu.max").read_text().split()]
        memory = int((root / "memory.max").read_text())
        assert cpu == [item["cpu_quota_us"], item["cpu_period_us"]] and memory == item["memory_max_bytes"]
        config = json.loads(cluster.node_configs[node].read_text())
        budgets[node] = {
            "role": item["role"],
            "cpu_max": cpu,
            "memory_max": memory,
            "cache_max": config["cache_max_bytes"],
            "slots": item["slots"],
        }

    def submit(problem: str, filename: str) -> str:
        source = (ROOT / "tests/fixtures/submissions" / filename).read_text()
        return cluster.submit(problem, source, evaluation_mode="all_cases", strategy="cache_aware")

    originals = {}
    if isinstance(cluster, CF991Cluster):
        problem_id = "cf991A"
        originals = cluster.submit_window()
        normal = list(originals)
    else:
        problem_id = "a_plus_b"
        expand_fixture(cluster)
        normal = [submit(problem_id, "a_plus_b.cpp") for _ in range(SUBMISSIONS)]
    for file_id in normal:
        view = cluster.wait_cases_terminal(file_id, timeout=120)
        assert view["verdict"] == "AC" and len(view["per_test"]) == POINTS, (file_id, view["verdict"], view["reason"])
        assert all(p["verdict"] == "AC" for p in view["per_test"])
    for filename, expected in [("special_correct.cpp", "AC"), ("special_wrong.cpp", "WA")]:
        file_id = submit("special_pair", filename)
        view = cluster.wait_cases_terminal(file_id, timeout=60)
        assert view["verdict"] == expected and len(view["per_test"]) == 3
        assert all(p["source"] == "special" for p in view["per_test"])
    slots = {node: budgets[node]["slots"] for node in cluster.eval_node_ids}
    report: dict[str, Any] = {"slots": slots}
    if trace:
        events = []
        for node in cluster.node_ids:
            path = cluster.root / "work" / node / "worker-trace.jsonl"
            events.extend(json.loads(line) for line in path.read_text().splitlines())
        with gzip.open(output / "events.jsonl.gz", "wt") as stream:
            for row in events:
                print(json.dumps(row, separators=(",", ":")), file=stream)
        report = summarize(events, set(normal), cluster.eval_node_ids)
        assert report["slots"] == {n: budgets[n]["slots"] for n in cluster.eval_node_ids}
        # A special eval_result reports checker wall time. The run_raw timing
        # stays in the local trace and must not be attributed to the checker.
        judged = {t["judge_id"]: t["wall_ms"] for t in events if t.get("cmd") in ("run", "judge")}
        results = cluster.query("SELECT judge_id,result FROM eval_results")
        assert len(results) == len(judged) == POINTS * SUBMISSIONS + 6
        assert all("_timing" not in result and result["wall_ms"] == judged[judge] for judge, result in results)
        report["verified_wall_records"] = len(results)
    report.update(budgets=budgets, full_sandbox=cluster.full_sandbox, trace=trace)
    submissions = cluster.query(
        "SELECT file_id::text,source_hash,language,submitted_at::text,finalized_at::text,verdict "
        "FROM submissions WHERE problem_id=%s ORDER BY submitted_at",
        (problem_id,),
    )
    assert len(submissions) == SUBMISSIONS and all(row[-1] == "AC" for row in submissions)
    report["submissions"] = [
        dict(zip(("id", "hash", "language", "submitted_at", "finalized_at", "verdict"), row, strict=True))
        for row in submissions
    ]
    assert set(normal) == {row["id"] for row in report["submissions"]}
    if originals:
        for row in report["submissions"]:
            original = originals[row["id"]]
            assert (row["hash"], row["language"]) == (original["source_hash"], original["language"])
            row["source_id"] = original["submission_id"]
        report["problem_id"] = problem_id
        report["problem_archive_sha256"] = hashlib.sha256((CONTEST / "problems.zip").read_bytes()).hexdigest()
    span, count, unique = cluster.query(
        "SELECT extract(epoch from max(s.finalized_at)-min(s.submitted_at)),count(*),count(distinct r.judge_id) "
        "FROM submissions s JOIN eval_results r USING(file_id) WHERE s.problem_id=%s",
        (problem_id,),
    )[0]
    assert count == unique == POINTS * SUBMISSIONS
    return report | {
        "normal_points": count,
        "submission_span_s": float(span),
        "normal_submissions": normal,
        "special_verdicts": ["AC", "WA"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--slots", type=int, choices=(2, 4), help="paired profile with the same 512 MiB per eval")
    parser.add_argument("--full-sandbox", action="store_true", help="also require namespace and seccomp support")
    parser.add_argument(
        "--cf991-a", action="store_true", help="use the pilot's first six sources and all 76 CF991A cases"
    )
    parser.add_argument(
        "--no-trace", action="store_true", help="time only database timestamps for uninstrumented builds"
    )
    args = parser.parse_args()
    if args.cf991_a and not args.full_sandbox:
        parser.error("--cf991-a requires --full-sandbox")
    args.output.mkdir(parents=True)
    cluster_type = CF991Cluster if args.cf991_a else RoleCluster
    with cluster_type(
        planner=args.planner,
        log_dir=args.output / "logs",
        extra_env={"ALGOOS_WORKER_TRACE": "0" if args.no_trace else "1"},
        full_sandbox=args.full_sandbox,
        eval_slots_per_node=args.slots // 2 if args.slots else None,
    ) as cluster:
        result = measure(cluster, args.output, trace=not args.no_trace)
        assert sum(result["slots"].values()) == (args.slots or 2)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
