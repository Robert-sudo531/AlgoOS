"""Recompute per-mode medians and compare the two W100 reports without starting services."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
RAW = Path(__file__).resolve().parent / "raw"
PILOT = ROOT / "artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/source-manifest.json"
MODES = {"f18": "old-{}01", "fixed": "final-{}01", "adaptive": "final-{}11", "two_writers": "final-{}12"}


def scale(mode: str) -> dict[str, Any]:
    rows = []
    for pair in "cd":
        name = MODES[mode].format(pair)
        raw = json.loads((RAW / f"{name}.json").read_bytes())
        assert raw["nodes"] == 8 and raw["slots"] == 16 and len(raw["rounds"]) == 3
        assert raw["env"]["ALGOOS_EVAL_ADAPTIVE"] == name[-2]
        assert raw["env"]["ALGOOS_RESULT_WORKERS"] == name[-1]
        for row in raw["rounds"]:
            assert row["points"] == 912 and row["eval_nodes_used"] == 8
            for stage in ["dispatch", "result"]:
                counts = row[stage + "_batch_histogram"]
                assert sum(int(size) * count for size, count in counts.items()) == 912
                assert sum(counts.values()) == row[stage + "_batches"]
        rows.extend(raw["rounds"])
    return {
        "runs": len(rows),
        "points": sum(r["points"] for r in rows),
        "cold_span_s": [r["span_s"] for r in rows[::3]],
        "median_s": median(r["span_s"] for r in rows),
        "warm_median_s": median(r["span_s"] for i, r in enumerate(rows) if i % 3),
        "median_points_s": median(r["points_s"] for r in rows),
        "median_dispatch_batches": median(r["dispatch_batches"] for r in rows),
        "median_result_batches": median(r["result_batches"] for r in rows),
    }


def check_w100() -> dict[str, Any]:
    manifest = json.loads(PILOT.read_bytes())
    with (
        ZipFile(ROOT / "assets/contests/codeforces991/sources.zip") as archive,
        archive.open("submissions.jsonl") as stream,
    ):
        originals = {r["submission_id"]: r for r in map(json.loads, stream)}
    results = {}
    reference = None
    for variant in ("f18", "adaptive"):
        raw = json.loads((RAW / f"{variant}-w100.json").read_bytes())
        assert raw["full_sandbox"] and not raw["trace"]
        signature = [raw[k] for k in ("budgets", "problem_archive_sha256", "manifest_sha256")]
        if reference is None:
            reference = signature
        assert signature == reference
        rows = raw["submissions"]
        assert len(rows) == 100 and raw["differences"] == ["39545536"]
        assert raw["points"] == sum(r["points"] for r in rows) == 7585
        for row, original in zip(rows, manifest, strict=True):
            assert all(row[k] == v for k, v in original.items())
            entry = originals[row["submission_id"]]
            assert entry["verdict"] == "OK" and row["verdict"] == "AC"
            assert row["accepted_points"] == row["points"] == entry["passedTestCount"]
        start = [datetime.fromisoformat(r["submitted_at"]) for r in rows]
        end = [datetime.fromisoformat(r["finalized_at"]) for r in rows]
        turns = sorted((b - a).total_seconds() for a, b in zip(start, end, strict=True))
        results[variant] = {
            "submission_span_s": (max(end) - min(start)).total_seconds(),
            "drain_s": (max(end) - max(start)).total_seconds(),
            "turnaround_p50_s": median(turns),
            "turnaround_p95_s": turns[94],
            "cache_hits": sum(r["cache_hits"] for r in rows),
        }
        assert all(raw[k] == v for k, v in results[variant].items())
    return results


if __name__ == "__main__":
    measurements = {m: scale(m) for m in MODES}
    print(json.dumps({"scale": measurements, "w100": check_w100()}, indent=2))
