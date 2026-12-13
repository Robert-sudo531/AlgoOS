"""Replay the archived pilot W100 on disposable local roles, using PostgreSQL clocks."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from algoos_testing.role_cluster import RoleCluster

from experiments.runner.prepare_codeforces import prepare
from tests.scenarios.measure_worker import CONTEST, W100


class PilotCluster(RoleCluster):
    def _prepare_problems(self) -> None:
        if not self.full_sandbox:
            raise ValueError("W100 requires the full sandbox")
        super()._prepare_problems()
        target = self.root / "contest"
        prepare(CONTEST, target, {"A": "common", "B": "common"})
        for problem in ("cf991A", "cf991B"):
            (self.root / "problems" / problem).symlink_to(target / problem, target_is_directory=True)


def window() -> list[dict[str, Any]]:
    rows = json.loads(W100.read_bytes())
    reference = {
        e["source_id"]: e["verdict"]
        for line in W100.with_name("events.jsonl").read_bytes().splitlines()
        if (e := json.loads(line))["event"] == "terminal"
    }
    if not len(reference) == len(rows) == len({r["submission_id"] for r in rows}) == 100:
        raise ValueError("expected 100 unique submissions")
    with ZipFile(CONTEST / "sources.zip") as archive:
        for row in rows:
            problem, sid = row["target_problem"], row["submission_id"]
            if problem not in {"A", "B"} or "cpp" not in row["language"]:
                raise ValueError("unrecognized pilot entry")
            source = archive.read(f"submissions/{problem}/{sid}.cpp")
            if "sha256:" + hashlib.sha256(source).hexdigest() != row["source_hash"]:
                raise ValueError(f"source differs from pilot manifest for {sid}")
            row.update(
                source=source.decode(),
                expected=reference[sid],
                due_s=row["creationTimeSeconds"] - rows[0]["creationTimeSeconds"],
            )
    return rows


def measure(cluster: PilotCluster, rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not cluster.full_sandbox:
        raise ValueError("W100 requires the full sandbox")
    start = time.monotonic()
    for row in rows:
        time.sleep(max(0, start + row["due_s"] - time.monotonic()))
        row["sent_s"] = time.monotonic() - start
        row["id"] = cluster.submit(
            "cf991" + row["target_problem"],
            row.pop("source"),
            language=row["language"],
            evaluation_mode="all_cases",
            strategy="cache_aware",
        )
    # Observer polling time is excluded. All timed intervals come from the
    # same database and include queueing, compilation and final aggregation.
    deadline = time.monotonic() + 300
    while cluster.query("SELECT count(*) FROM submissions WHERE finalized_at IS NOT NULL")[0][0] != len(rows):
        if time.monotonic() >= deadline:
            raise TimeoutError("W100 did not drain in 300 seconds")
        time.sleep(0.5)
    submissions = {
        key: (problem, digest, language, submitted, finalized, verdict, points, ac, hits)
        for key, problem, digest, language, submitted, finalized, verdict, points, ac, hits in cluster.query(
            "SELECT s.file_id::text,s.problem_id,s.source_hash,s.language,s.submitted_at,s.finalized_at,s.verdict,"
            "count(r.judge_id),count(*) FILTER (WHERE r.result->>'verdict'='AC'),"
            "count(*) FILTER (WHERE r.result->>'cache_hit'='true') "
            "FROM submissions s LEFT JOIN eval_results r USING(file_id) GROUP BY s.file_id"
        )
    }
    turns = []
    for row in rows:
        problem, digest, language, submitted, finalized, verdict, points, ac, hits = submissions[row["id"]]
        assert (problem, digest, language) == ("cf991" + row["target_problem"], row["source_hash"], row["language"])
        turns.append((finalized - submitted).total_seconds())
        row.update(
            submitted_at=submitted.isoformat(),
            finalized_at=finalized.isoformat(),
            verdict=verdict,
            points=points,
            accepted_points=ac,
            cache_hits=hits,
        )
    count, unique = cluster.query("SELECT count(*),count(DISTINCT judge_id) FROM eval_results")[0]
    assert count == unique == sum(r["points"] for r in rows)
    submitted_at = [s[3] for s in submissions.values()]
    last = max(s[4] for s in submissions.values())
    return {
        "full_sandbox": True,
        "trace": False,
        "manifest_sha256": hashlib.sha256(W100.read_bytes()).hexdigest(),
        "problem_archive_sha256": hashlib.sha256((CONTEST / "problems.zip").read_bytes()).hexdigest(),
        "budgets": [
            {key: record[key] for key in ("role", "slots", "cpu_quota_us", "cpu_period_us", "memory_max_bytes")}
            for record in cluster.records.values()
        ],
        "submission_span_s": (last - min(submitted_at)).total_seconds(),
        "drain_s": (last - max(submitted_at)).total_seconds(),
        "turnaround_p50_s": statistics.median(turns),
        "turnaround_p95_s": sorted(turns)[math.ceil(0.95 * len(turns)) - 1],
        "max_send_lateness_s": max(r["sent_s"] - r["due_s"] for r in rows),
        "points": count,
        "cache_hits": sum(r["cache_hits"] for r in rows),
        "verdicts": Counter(r["verdict"] for r in rows),
        "differences": [
            r["submission_id"]
            for r in rows
            if r["verdict"] != r["expected"]
            or r["points"] != r["accepted_points"]
            or r["points"] != (0 if r["expected"] == "CE" else {"A": 76, "B": 61}[r["target_problem"]])
        ],
        "submissions": rows,
    }


def validate(report: dict[str, Any], reference: str) -> None:
    """Keep pilot differences visible even when checking against the contest archive."""
    if reference == "pilot":
        if report["differences"] or report["points"] != 7509:
            raise ValueError("pilot verdict or point count mismatch, inspect summary.json")
        return
    if reference != "contest":
        raise ValueError("unknown W100 reference")
    with ZipFile(CONTEST / "sources.zip") as archive, archive.open("submissions.jsonl") as stream:
        original = {entry["submission_id"]: entry for entry in map(json.loads, stream)}
    for row in report["submissions"]:
        entry = original[row["submission_id"]]
        if (
            entry["verdict"] != "OK"
            or entry["target_problem"] != row["target_problem"]
            or row["verdict"] != "AC"
            or row["points"] != entry["passedTestCount"]
            or row["points"] != row["accepted_points"]
        ):
            raise ValueError(f"contest mismatch for {row['submission_id']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--slots", type=int, choices=(2, 4), default=2)
    parser.add_argument("--reference", choices=("pilot", "contest"), default="pilot")
    args = parser.parse_args()
    rows = window()
    args.output.mkdir(parents=True)
    with PilotCluster(
        planner=args.planner,
        log_dir=args.output / "logs",
        extra_env={"ALGOOS_WORKER_TRACE": "0", "ALGOOS_SUBMIT_RATE_LIMIT": "120"},
        full_sandbox=True,
        eval_slots_per_node=args.slots // 2,
    ) as cluster:
        report = measure(cluster, rows)
    (args.output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "submissions"}, indent=2))
    validate(report, args.reference)


if __name__ == "__main__":
    main()
