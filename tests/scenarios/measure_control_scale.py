"""Stress control in a disposable local cluster using only the trusted A+B fixture."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from pathlib import Path
from typing import Any

from algoos_testing.local_cluster import ROOT, LocalCluster

from tests.scenarios.measure_worker import POINTS, expand_fixture


def run(cluster: LocalCluster, count: int) -> dict[str, Any]:
    source = (ROOT / "tests/fixtures/submissions/a_plus_b.cpp").read_text()
    ids = [cluster.submit("a_plus_b", source, evaluation_mode="all_cases") for _ in range(count)]
    end = time.monotonic() + 120
    while not all_terminal(cluster, ids):
        if time.monotonic() >= end:
            raise TimeoutError("submissions did not drain")
        time.sleep(0.1)
    times = cluster.query(
        "SELECT submitted_at,finalized_at,verdict FROM submissions WHERE file_id=ANY(%s::uuid[]) ORDER BY submitted_at",
        (ids,),
    )
    assert len(times) == count and all(r[2] == "AC" for r in times)
    turns = sorted((r[1] - r[0]).total_seconds() for r in times)
    span = (max(r[1] for r in times) - times[0][0]).total_seconds()
    points, unique, ac, hits, nodes = cluster.query(
        "SELECT count(*),count(DISTINCT judge_id),count(*) FILTER (WHERE result->>'verdict'='AC'),"
        "count(*) FILTER (WHERE result->>'cache_hit'='true'),count(DISTINCT result->>'node_id') "
        "FROM eval_results WHERE file_id=ANY(%s::uuid[])",
        (ids,),
    )[0]
    assert points == unique == ac == count * POINTS
    report: dict[str, Any] = {
        "points": points,
        "hits": hits,
        "eval_nodes_used": nodes,
        "span_s": span,
        "points_s": points / span,
        "p95_s": turns[math.ceil(count * 0.95) - 1],
        "p50_s": statistics.median(turns),
    }
    # Both timestamp defaults use PostgreSQL now(), shared by a transaction.
    for name, sql in (
        ("dispatch", "SELECT dispatched_at AS ts FROM submission_cases"),
        ("result", "SELECT created_at AS ts FROM eval_results"),
    ):
        groups = cluster.query(
            "SELECT n,count(*) FROM (SELECT count(*) AS n FROM ("
            + sql
            + " WHERE file_id=ANY(%s::uuid[])) points GROUP BY ts) batches GROUP BY n ORDER BY n",
            (ids,),
        )
        assert sum(n * total for n, total in groups) == points
        report[name + "_batch_histogram"] = dict(groups)
        report[name + "_batches"] = sum(total for _, total in groups)
    return report


def all_terminal(cluster: LocalCluster, ids: list[str]) -> bool:
    return cluster.query(
        "SELECT count(*) FROM submissions WHERE file_id=ANY(%s::uuid[]) AND finalized_at IS NOT NULL", (ids,)
    )[0][0] == len(ids)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--nodes", type=int, default=8)
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--adaptive", type=int, choices=(0, 1), default=0)
    parser.add_argument("--writers", type=int, default=1)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    env = {
        "ALGOOS_SUBMIT_RATE_LIMIT": "0",
        "ALGOOS_EVAL_ADAPTIVE": str(args.adaptive),
        "ALGOOS_RESULT_WORKERS": str(args.writers),
        "ALGOOS_TRACE_DISPATCH": str(int(args.trace)),
    }
    with LocalCluster(
        problems=("a_plus_b",),
        compile_nodes=2,
        eval_nodes=args.nodes,
        special_nodes=1,
        strategy="cache_aware",
        log_dir=args.output / "logs",
        extra_env=env,
    ) as cluster:
        expand_fixture(cluster)
        results = []
        for _ in range(args.rounds):
            row = run(cluster, args.count)
            results.append(row)
            summary = {"nodes": args.nodes, "slots": 2 * args.nodes, "env": env, "rounds": results}
            (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
