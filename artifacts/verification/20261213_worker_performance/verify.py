"""Offline verification of the paired trials. Run from the repository root with PYTHONPATH=."""

import gzip
import hashlib
import itertools
import json
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

from tests.scenarios.measure_worker import CONTEST, ROOT, W100, summarize

HERE = Path(__file__).resolve().parent
Row = dict[str, Any]


def budget(row: Row, count: int) -> Row:
    assert row["full_sandbox"] and row["normal_points"] == 456 and row["special_verdicts"] == ["AC", "WA"]
    assert len(row["normal_submissions"]) == len(set(row["normal_submissions"])) == 6
    assert len(row["slots"]) == 2 and sum(row["slots"].values()) == count
    result = {}
    for node, limits in row["budgets"].items():
        item = limits.copy()
        if item["role"] == "eval":
            assert item.pop("slots") == row["slots"][node] == count // 2
        result[node.rsplit("-", 1)[0]] = item
    assert len(result) == 4
    return result


def verify_versions(folder: str, limits: Row) -> Row:
    pilot = json.loads(W100.read_bytes())[:6]
    fixture = "sha256:" + hashlib.sha256((ROOT / "tests/fixtures/submissions/a_plus_b.cpp").read_bytes()).hexdigest()
    data = {}
    for version in ("base", "final"):
        spans = []
        for trial in "abc":
            run = json.loads((HERE / folder / f"{version}-{trial}.json").read_bytes())
            assert not run["trace"] and budget(run, 2) == limits
            rows = run["submissions"]
            assert [s["id"] for s in rows] == run["normal_submissions"] and all(s["verdict"] == "AC" for s in rows)
            if folder == "cf991":
                assert run["problem_id"] == "cf991A"
                assert (
                    run["problem_archive_sha256"] == hashlib.sha256((CONTEST / "problems.zip").read_bytes()).hexdigest()
                )
                assert [(s["source_id"], s["hash"], s["language"]) for s in rows] == [
                    (p["submission_id"], p["source_hash"], p["language"]) for p in pilot
                ]
            else:
                assert all((s["hash"], s["language"]) == (fixture, "cpp17") for s in rows)
            start = min(datetime.fromisoformat(s["submitted_at"]) for s in rows)
            end = max(datetime.fromisoformat(s["finalized_at"]) for s in rows)
            assert (end - start).total_seconds() == run["submission_span_s"]
            spans.append(run["submission_span_s"])
        data[version] = {"submission_span_s": spans, "median_s": median(spans)}
    ratio = data["base"]["median_s"] / data["final"]["median_s"]
    return data | {"ratio_of_medians": ratio, "reduction_pct": 100 * (1 - 1 / ratio)}


def verify_trace(path: Path, count: int, limits: Row) -> Row:
    row = json.loads((path / "summary.json").read_bytes())
    assert budget(row, count) == limits and row["verified_wall_records"] == 462
    with gzip.open(path / "events.jsonl.gz", "rt") as f:
        events = [json.loads(line) for line in f]
    report = summarize(events, set(row["normal_submissions"]), tuple(row["slots"]))
    assert all(row[k] == v for k, v in report.items())
    assert row["peak_active"] == row["slots"]
    points = [t for t in events if t.get("cmd") == "run"]
    edges = [(t["start_us"], 1) for t in points] + [(t["end_us"], -1) for t in points]
    peak = max(itertools.accumulate(delta for _, delta in sorted(edges)))
    assert peak == count
    misses = [t for t in points if not all(o["hit"] for o in t["objects"].values())]
    return row | {"miss_cache_total_us": median(t["cache_us"] for t in misses)}


def verify_slots(count: int, limits: Row) -> Row:
    results = [verify_trace(HERE / "slots" / f"{count}{trial}", count, limits) for trial in "abc"]
    keys = ("eval_span_s", "submission_span_s", "agent_busy_fraction", "cache_hits")
    return {"global_peak": count, "medians": {key: median(row[key] for row in results) for key in keys}}


def main() -> None:
    if not __debug__:
        raise RuntimeError("verification requires assertions")
    limits = budget(json.loads((HERE / "slots/2a/summary.json").read_bytes()), 2)
    results = {"worker_limits_excluding_eval_slots": limits}
    for count in (2, 4):
        results[f"slots_{count}"] = verify_slots(count, limits)
    for folder in ("versions", "cf991"):
        results[folder] = verify_versions(folder, limits)
    trace = verify_trace(HERE / "cf991/diagnostic", 2, limits)
    results["cf991_diagnostic"] = {
        "hits": trace["cache_hits"],
        "median_cache_us_all_hit": trace["hit_cache_total_us"]["median"],
        "median_cache_us_some_miss": trace["miss_cache_total_us"],
        "median_idle_same_submission_us": trace["same_submission_idle_us"]["median"],
    }
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
