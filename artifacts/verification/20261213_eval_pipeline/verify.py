"""Recalculate local paired timings from saved database timestamps and Agent traces."""

from __future__ import annotations

import gzip
import hashlib
import json
import statistics
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
PILOT = HERE.parent / "20261212T031448Z_server16_kvm/a1-patched-w100/source-manifest.json"
VARIANTS = ("base", "new")


def read(name: str) -> dict[str, Any]:
    return json.loads((RAW / f"{name}.json").read_bytes())


def span(data: dict[str, Any]) -> float:
    rows = data["submissions"]
    start = min(datetime.fromisoformat(r["submitted_at"]) for r in rows)
    end = max(datetime.fromisoformat(r["finalized_at"]) for r in rows)
    value = (end - start).total_seconds()
    assert value == data["submission_span_s"]
    return value


def compare(before: float, after: float) -> dict[str, float]:
    return {"base": before, "new": after, "reduction_pct": round(100 * (1 - after / before), 2)}


def main() -> None:
    pilot = json.loads(PILOT.read_bytes())
    report: dict[str, Any] = {}
    budgets = None
    for slots in (2, 4):
        times: dict[str, list[float]] = {}
        for variant in VARIANTS:
            times[variant] = []
            for repeat in "ab":
                data = read(f"{variant}-{repeat}{slots}")
                assert data["full_sandbox"] and not data["trace"] and sum(data["slots"].values()) == slots
                assert data["special_verdicts"] == ["AC", "WA"] and data["normal_points"] == 456
                assert len(data["submissions"]) == 6
                for r, p in zip(data["submissions"], pilot[:6], strict=True):
                    assert (r["source_id"], r["hash"], r["language"], r["verdict"]) == (
                        p["submission_id"],
                        p["source_hash"],
                        p["language"],
                        "AC",
                    )
                resources = [{k: v for k, v in item.items() if k != "slots"} for item in data["budgets"].values()]
                budgets = budgets or resources
                assert resources == budgets
                times[variant].append(span(data))
        report[f"burst_{slots}_slots_s"] = {
            "rounds": times,
            "median": compare(*(statistics.median(times[k]) for k in VARIANTS)),
        }
    for variant in VARIANTS:
        data = read(f"{variant}-trace2")
        with gzip.open(RAW / f"{variant}-trace2.jsonl.gz") as stream:
            events = [json.loads(line) for line in stream]
        runs = [e for e in events if e.get("cmd") == "run"]
        assert len(runs) == len({r["judge_id"] for r in runs}) == 456
        assert all(r["completed"] and r["sandbox"]["cgroup_attached"] for r in runs)
        gaps = []
        for node, slots in data["slots"].items():
            assert slots == 1
            jobs = sorted((r for r in runs if r["node"] == node), key=lambda r: r["start_us"])
            gaps.extend(b["start_us"] - a["end_us"] for a, b in pairwise(jobs))
        assert min(gaps) >= 0 and len(gaps) == 454 and statistics.median(gaps) == data["idle_us"]["median"]
        report[f"{variant}_diagnostic"] = {"median_gap_us": statistics.median(gaps), "hits": data["cache_hits"]}
    rounds = [[read(f"{v}-w100{suffix}") for v in VARIANTS] for suffix in ("", "b")]
    contest = HERE.parents[2] / "assets/contests/codeforces991"
    problem_digest = hashlib.sha256((contest / "problems.zip").read_bytes()).hexdigest()
    with ZipFile(contest / "sources.zip") as archive, archive.open("submissions.jsonl") as stream:
        original = {entry["submission_id"]: entry for entry in map(json.loads, stream)}
    events = PILOT.with_name("events.jsonl").read_bytes().splitlines()
    expected = {e["source_id"]: e["verdict"] for e in map(json.loads, events) if e["event"] == "terminal"}
    for data in (d for pair in rounds for d in pair):
        assert data["budgets"] == rounds[0][0]["budgets"]
        assert data["problem_archive_sha256"] == problem_digest
        assert data["full_sandbox"] and not data["trace"]
        assert data["manifest_sha256"] == hashlib.sha256(PILOT.read_bytes()).hexdigest()
        assert data["points"] == sum(r["points"] for r in data["submissions"]) == 7585
        assert data["verdicts"] == {"AC": 100} and data["differences"] == ["39545536"]
        turns = []
        span(data)
        for r, p in zip(data["submissions"], pilot, strict=True):
            sid = r["submission_id"]
            assert all(r[k] == v for k, v in p.items()) and r["expected"] == expected[sid]
            assert original[sid]["verdict"] == "OK" and r["verdict"] == "AC"
            assert r["points"] == original[sid]["passedTestCount"]
            assert (r["expected"] != r["verdict"]) == (sid in data["differences"])
            assert (
                r["points"] == r["accepted_points"]
                and r["due_s"] == p["creationTimeSeconds"] - pilot[0]["creationTimeSeconds"]
            )
            turns.append(
                (datetime.fromisoformat(r["finalized_at"]) - datetime.fromisoformat(r["submitted_at"])).total_seconds()
            )
        last = max(datetime.fromisoformat(r["finalized_at"]) for r in data["submissions"])
        end = max(datetime.fromisoformat(r["submitted_at"]) for r in data["submissions"])
        assert (last - end).total_seconds() == data["drain_s"]
        assert sum(r["cache_hits"] for r in data["submissions"]) == data["cache_hits"]
        assert statistics.median(turns) == data["turnaround_p50_s"] and sorted(turns)[94] == data["turnaround_p95_s"]
    report["w100"] = {
        k: {
            "rounds": [compare(*(d[k] for d in pair)) for pair in rounds],
            "median": compare(*(statistics.median(d[k] for d in group) for group in zip(*rounds, strict=True))),
        }
        for k in ("submission_span_s", "turnaround_p50_s", "turnaround_p95_s", "drain_s")
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
