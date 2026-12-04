"""Replay a C/C++ trace through the HTTP API of an already running cluster."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO
from zipfile import ZipFile

import httpx
from algoos_protocol import load_policy

TERMINAL = {"FINAL", "CE", "CANCELLED"}


def prepare_window(
    archive: ZipFile, contest: str, offset: int, count: int, dialects: dict[str, str]
) -> list[dict[str, Any]]:
    profiles = {p["language"]: p["compiler"] for p in load_policy()["compiler_profiles"].values()}
    with archive.open("submissions.jsonl") as index:
        rows = [r for r in map(json.loads, index) if str(r["contestId"]) == contest and r["in_contest_time_window"]]
    rows.sort(key=lambda r: (r["creationTimeSeconds"], int(r["submission_id"])))
    selected = rows[offset : offset + count]
    if offset < 0 or count < 1 or len(selected) != count:
        raise ValueError("requested window exceeds available submissions")
    ids = set()
    for row in selected:
        original = row["programmingLanguage"]
        language = row.get("language") or dialects.get(original)
        compiler = {".cpp": "g++", ".c": "gcc"}.get(Path(row["path"]).suffix)
        if not compiler or profiles.get(language) != compiler:
            raise ValueError(f"{row['submission_id']}: specify a compatible dialect for {original!r}")
        if row["submission_id"] in ids:
            raise ValueError("duplicate submission ID")
        ids.add(row["submission_id"])
        source = archive.read(row["path"])
        source.decode("utf-8")
        if not 0 < len(source) <= 256 * 1024:
            raise ValueError(f"{row['submission_id']}: source size exceeds the API limit")
        row["source_base64"] = base64.b64encode(source).decode("ascii")
        row["source_hash"] = "sha256:" + hashlib.sha256(source).hexdigest()
        row["language"] = language
    return selected


def write_event(log: TextIO, event: dict[str, Any]) -> None:
    print(json.dumps(event, ensure_ascii=False), file=log, flush=True)


async def replay(
    client: httpx.AsyncClient,
    rows: list[dict[str, Any]],
    log: TextIO,
    *,
    contest: str,
    problem_format: str,
    strategy: str,
    concurrency: int,
    timeout: float,
    speed: float = 1,
) -> None:
    start = time.monotonic()
    gate = asyncio.Semaphore(concurrency)
    pending: dict[str, str] = {}
    failures = []

    async def send(row: dict[str, Any]) -> None:
        due = (row["creationTimeSeconds"] - rows[0]["creationTimeSeconds"]) / speed
        await asyncio.sleep(max(0, start + due - time.monotonic()))
        async with gate:
            sent = time.monotonic() - start
            try:
                response = await client.post(
                    "/api/v1/submissions",
                    json={
                        "problem_id": problem_format.format(contest=contest, index=row["target_problem"]),
                        "source_base64": row["source_base64"],
                        "language": row["language"],
                        "evaluation_mode": "all_cases",
                        "strategy": strategy,
                    },
                )
                response.raise_for_status()
                file_id = response.json()["file_id"]
                pending[file_id] = str(row["submission_id"])
                write_event(
                    log,
                    {
                        "event": "submitted",
                        "file_id": file_id,
                        "submission_id": row["submission_id"],
                        "source_hash": row["source_hash"],
                        "language": row["language"],
                        "original_language": row["programmingLanguage"],
                        "due_s": due,
                        "sent_s": sent,
                        "accepted_s": time.monotonic() - start,
                    },
                )
            except (httpx.HTTPError, KeyError, ValueError) as error:
                # A transport timeout may have reached the server. Retrying would duplicate a submission.
                failures.append(str(row["submission_id"]))
                write_event(
                    log,
                    {
                        "event": "submit_error",
                        "submission_id": row["submission_id"],
                        "sent_s": sent,
                        "error": str(error),
                    },
                )

    tasks = [asyncio.create_task(send(row)) for row in rows]
    deadline = start + (rows[-1]["creationTimeSeconds"] - rows[0]["creationTimeSeconds"]) / speed + timeout
    try:
        while not all(task.done() for task in tasks) or pending:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{len(pending)} accepted submissions still pending")
            # Keep polling independent of the submission trace and its in-flight requests.
            for file_id in list(pending):
                try:
                    response = await client.get(f"/api/v1/submissions/{file_id}")
                    response.raise_for_status()
                    view = response.json()
                except httpx.HTTPError as error:
                    write_event(log, {"event": "poll_error", "file_id": file_id, "error": str(error)})
                    continue
                if view["status"] in TERMINAL:
                    write_event(
                        log,
                        {
                            "event": "terminal",
                            "file_id": file_id,
                            "submission_id": pending.pop(file_id),
                            "status": view["status"],
                            "verdict": view["verdict"],
                            "submitted_at": view["submitted_at"],
                            "finalized_at": view["finalized_at"],
                            "observed_s": time.monotonic() - start,
                        },
                    )
            await asyncio.sleep(0.1)
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    if failures:
        raise RuntimeError(f"{len(failures)} submissions failed; inspect submit_error events")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--api", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--problem-format", default="cf{contest}{index}")
    parser.add_argument("--strategy", default="cache_aware")
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--speed", type=float, default=1, help="arrival acceleration, saved in the manifest")
    parser.add_argument("--dialects", type=Path, help="explicit JSON mapping for ambiguous original language labels")
    args = parser.parse_args()
    if args.concurrency < 1 or args.timeout <= 0 or args.speed <= 0:
        parser.error("concurrency, timeout and speed must be positive")
    policy = load_policy()
    if args.strategy not in policy["scheduling"]["strategies"]:
        parser.error("unknown strategy")
    dialects = json.loads(args.dialects.read_text()) if args.dialects else {}
    contest = str(json.loads(args.archive.with_suffix(".json").read_text())["contest"]["id"])
    with ZipFile(args.archive) as archive:
        rows = prepare_window(archive, contest, args.offset, args.count, dialects)
    token = os.environ.get("ALGOOS_API_TOKEN", "")
    headers = {"Authorization": "Bearer " + token} if token else {}
    with args.output.open("x", encoding="utf-8") as log:
        write_event(
            log,
            {
                "event": "manifest",
                "started_at": datetime.now(UTC).isoformat(),
                "mode": "remote_http",
                "contest": contest,
                "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
                "policy_sha256": hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest(),
                "count": len(rows),
                "submission_ids": [r["submission_id"] for r in rows],
                "dialects": dialects,
                "speed": args.speed,
                "concurrency": args.concurrency,
                "api": args.api,
                "strategy": args.strategy,
                "evaluation_mode": "all_cases",
            },
        )

        async def run() -> None:
            async with httpx.AsyncClient(base_url=args.api, headers=headers, timeout=30) as client:
                await replay(
                    client,
                    rows,
                    log,
                    contest=contest,
                    problem_format=args.problem_format,
                    strategy=args.strategy,
                    concurrency=args.concurrency,
                    timeout=args.timeout,
                    speed=args.speed,
                )

        asyncio.run(run())


if __name__ == "__main__":
    main()
