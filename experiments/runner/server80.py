"""Prepare the frozen CF991 inputs, or run exactly one named 80-vCPU round on the load VM."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZipFile

from domjudge.adapters.common import save, sha
from domjudge.adapters.languages import DEFAULTS, generate
from domjudge.adapters.package_cf991 import COUNTS, package
from experiments.runner.prepare_codeforces import prepare
from experiments.runner.replay_paired import ROOT, digest_ids, inputs, replay

PROFILE = ROOT / "experiments/profiles/server80.json"
CONTEST = ROOT / "assets/contests/codeforces991"
PLAN = json.loads(PROFILE.read_bytes())
RAW = CONTEST / "sources.zip"


def schedule() -> Iterator[tuple[str, str, int, str, bool]]:
    """Keep each cache pair adjacent. Other series alternate order and rotate the third block."""
    for block, order in enumerate(PLAN["main_order"], 1):
        for arm in order:
            yield f"main-{block:02}-{arm}", arm, 5000, "cold", False
    for series in PLAN["series"]:
        name, arms = series["name"], series["arms"]
        for block in range(1, series["blocks"] + 1):
            shift = (block // 3) * ((len(arms) + 1) // 2)
            order = arms[shift:] + arms[:shift]
            for arm in order if block % 2 else reversed(order):
                label = f"{name}-{block:02}-{arm}"
                yield label, arm, series["count"], "cold", series.get("optional", False)
                if name == "cache":
                    yield label + "-repeat", arm, series["count"], "repeat", False


def filter_sources(directory: Path) -> None:
    """Preserve original source bytes and index order, excluding only the eight GNU C11 entries."""
    directory.mkdir()
    archive = directory / "sources.zip"
    with ZipFile(RAW) as source, ZipFile(archive, "x") as dest:
        lines = source.read("submissions.jsonl").splitlines(keepends=True)
        excluded = {}
        index = bytearray()
        for line in lines:
            row = json.loads(line)
            if row.get("language") == "gnuc11":
                excluded[row["submission_id"]] = row["path"]
            else:
                index.extend(line)
        if sorted(excluded) != PLAN["exclude_gnuc11"]:
            raise ValueError("unexpected GNU C11 exclusions")
        for entry in source.infolist():
            if entry.filename not in excluded.values():
                data = bytes(index) if entry.filename == "submissions.jsonl" else source.read(entry)
                dest.writestr(entry, data)
    save(
        directory / "sources.json",
        {
            "contest": json.loads((CONTEST / "sources.json").read_bytes())["contest"],
            "upstream_sha256": sha(RAW.read_bytes()),
            "sha256": sha(archive.read_bytes()),
            "source_filter": {"exclude_dialect": "gnuc11", "excluded_submission_ids": sorted(excluded)},
            "counts": {"same_contest_in_time_window": len(inputs(0, 10582, RAW)) - len(excluded)},
        },
    )


def check_window(directory: Path, count: int) -> tuple[Path, list[dict[str, Any]], dict[str, Any]]:
    window = PLAN["windows"][str(count)]
    archive = directory / "filtered/sources.zip" if window["filtered"] else RAW
    rows = inputs(window["offset"], count, archive)
    languages = Counter(row["language"] for row in rows)
    if digest_ids(rows) != window["id_sha256"] or not languages.keys() <= set(DEFAULTS):
        raise ValueError(f"W{count} source order or dialect differs from the registered trace")
    times = [int(row["creationTimeSeconds"]) for row in rows]
    left = peak = 0
    for pos, timestamp in enumerate(times):
        while times[left] <= timestamp - 60:
            left += 1
        peak = max(peak, pos - left + 1)
    fingerprint = hashlib.sha256()
    for row in rows:
        fields = [row[k] for k in ("submission_id", "source_hash", "language", "target_problem", "creationTimeSeconds")]
        fingerprint.update((json.dumps(fields) + "\n").encode())
    return (
        archive,
        rows,
        {
            **window,
            "count": count,
            "archive_sha256": sha(archive.read_bytes()),
            "trace_sha256": fingerprint.hexdigest(),
            "first_id": rows[0]["submission_id"],
            "last_id": rows[-1]["submission_id"],
            "unique_sources": len({row["source_hash"] for row in rows}),
            "languages": languages,
            "problems": Counter(row["target_problem"] for row in rows),
            "max_points": sum(COUNTS[row["target_problem"]] for row in rows),
            "span_s": times[-1] - times[0],
            "peak_submissions_per_60s": peak,
        },
    )


def prepare_inputs(directory: Path) -> None:
    """Build both platforms' packages and compare the actual input and answer bytes."""
    prepare(CONTEST, directory / "algoos-problems", {**dict.fromkeys("ABCDE", "common"), "F": "cf991f"})
    generate(directory / "domjudge-languages")
    packages = directory / "domjudge-problems"
    manifest = package(CONTEST, packages)
    for problem in manifest["problems"]:
        folder = directory / "algoos-problems" / problem["external_id"]
        tests = json.loads((folder / "problem.json").read_bytes())["tests"]
        with ZipFile(packages / problem["package"]) as archive:
            for case, pair in zip(tests, problem["tests"], strict=True):
                for key in ("input", "output"):
                    if case["case_id"] != pair["test_id"] or (folder / case[key]).read_bytes() != archive.read(
                        pair[key]["path"]
                    ):
                        raise ValueError(f"test mismatch: {folder} {case['case_id']} {key}")
    filter_sources(directory / "filtered")
    windows = {k: check_window(directory, int(k))[2] for k in PLAN["windows"]}
    save(directory / "windows.json", windows)
    with (directory / "rounds.tsv").open("x") as table:
        print("round", "arm", "count", "cache", "optional", sep="\t", file=table)
        for entry in schedule():
            print(*entry, sep="\t", file=table)
    save(directory / "profile.json", PLAN)
    checksums = [
        f"{sha(p.read_bytes())}  {p.relative_to(directory)}" for p in sorted(directory.rglob("*")) if p.is_file()
    ]
    (directory / "SHA256SUMS").write_text("\n".join(checksums) + "\n")


def run_round(args: argparse.Namespace) -> None:
    directory = args.inputs
    if json.loads((directory / "profile.json").read_bytes()) != PLAN:
        raise ValueError("input directory belongs to a different experiment profile")
    choices = {label: (arm, count, cache) for label, arm, count, cache, _ in schedule()}
    if args.round not in choices:
        raise ValueError("unknown round, see rounds.tsv")
    arm, count, cache = choices[args.round]
    archive, rows, info = check_window(directory, count)
    if info != json.loads((directory / "windows.json").read_bytes())[str(count)]:
        raise ValueError("source bytes, problems, arrival times or dialects changed")
    if cache == "repeat" and not (args.results / args.round.removesuffix("-repeat") / "summary.json").is_file():
        raise ValueError("repeat requires its completed cold round")
    dom = arm.startswith("D")
    api = os.environ["DOMJUDGE_API" if dom else "ALGOOS_API"]
    contest = os.environ["DJ_CONTEST"] if dom else "991"
    required = (
        ("DOMJUDGE_SUBMIT_USER", "DOMJUDGE_SUBMIT_PASSWORD", "DOMJUDGE_READER_USER", "DOMJUDGE_READER_PASSWORD")
        if dom
        else ("ALGOOS_API_TOKEN",)
    )
    if not api or not contest or not all(os.environ.get(key) for key in required):
        raise ValueError("missing private load VM configuration")
    options = argparse.Namespace(
        system="domjudge" if dom else "algoos",
        api=api,
        contest=contest,
        dom_credentials=None,
        output=args.results / args.round,
        archive=archive,
        offset=info["offset"],
        count=count,
        speed=PLAN["speed"],
        concurrency=PLAN["post_concurrency"],
        timeout=PLAN["drain_timeout_s"],
        strategy=arm.removeprefix("A8-") if args.round.startswith("legacy-") else "cache_aware",
        poll_mode="ids",
        resume=args.resume,
        interrupt_after=0,
    )
    asyncio.run(replay(options, rows))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("prepare", help="offline packages and schedule only")
    freeze.add_argument("inputs", type=Path)
    run = commands.add_parser("run", help="submit a single official round after verifying its deployed configuration")
    run.add_argument("inputs", type=Path)
    run.add_argument("round")
    run.add_argument("results", type=Path)
    run.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    for name, expected in PLAN["sha256"].items():
        if sha((ROOT / name).read_bytes()) != expected:
            parser.error(f"unexpected input version: {name}")
    if args.command == "run":
        run_round(args)
    else:
        if args.inputs.exists():
            parser.error("choose a fresh input directory")
        args.inputs.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.inputs.parent) as temporary:
            stage = Path(temporary) / "inputs"
            prepare_inputs(stage)
            stage.rename(args.inputs)


if __name__ == "__main__":
    main()
