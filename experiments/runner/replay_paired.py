"""Replay the same C/C++ trace on AlgoOS and DOMjudge with a durable event journal."""

from __future__ import annotations

import argparse
import asyncio
import base64
import gzip
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO
from zipfile import ZipFile

import httpx

from domjudge.adapters.export_results import VERDICTS, collect, endpoint
from experiments.runner.replay_codeforces import prepare_window

ROOT = Path(__file__).resolve().parents[2]
FINAL = {"FINAL", "CE", "CANCELLED"}
PHASES = ("submit_intent", "accepted", "terminal")


def inputs(offset: int, count: int, archive: Path) -> list[dict[str, Any]]:
    dialects = json.loads((ROOT / "experiments/profiles/cf991_dialects.json").read_bytes())
    with ZipFile(archive) as src:
        return prepare_window(src, "991", offset, count, dialects)


def digest_ids(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256("".join(f"{row['submission_id']}\n" for row in rows).encode()).hexdigest()


def event(log: TextIO, phase: str, source_id: str, **fields: Any) -> dict[str, Any]:
    row = {"event": phase, "source_id": source_id, **fields}
    log.write(json.dumps(row, ensure_ascii=False) + "\n")
    log.flush()
    if phase in ("submit_intent", "accepted"):
        os.fsync(log.fileno())
    return row


def percentile(values: list[float], q: float) -> float:
    order = sorted(values)
    return order[round((len(order) - 1) * q)]


async def snapshot(
    client: httpx.AsyncClient, system: str, contest: str, pending: set[str], pages: int, *, by_id: bool = True
) -> tuple[dict[str, Any], int, int]:
    if system == "domjudge":
        response = await client.get(endpoint(contest, "judgements"))
        response.raise_for_status()
        finished = {
            str(row["submission_id"]): {
                "verdict": VERDICTS.get(row["judgement_type_id"], row["judgement_type_id"]),
                "native_verdict": row["judgement_type_id"],
                "service_end": row["end_time"],
            }
            for row in response.json()
            if str(row["submission_id"]) in pending
            and row.get("valid", True)
            and row.get("end_time")
            and row.get("judgement_type_id")
        }
        return finished, 1, len(response.content)
    finished = {}
    body_bytes = 0
    if by_id:
        ids = sorted(pending)
        requests = 0
        for start in range(0, len(ids), 1000):
            batch = ids[start : start + 1000]
            response = await client.post("/api/v1/submissions/terminal", json=batch)
            requests += 1
            body_bytes += len(response.content)
            response.raise_for_status()
            requested = set(batch)
            for row in response.json()["items"]:
                if row["file_id"] in requested and row["status"] in FINAL:
                    finished[row["file_id"]] = row
        return finished, requests, body_bytes
    remaining = pending.copy()
    for page in range(pages):
        response = await client.get("/api/v1/submissions", params={"limit": 200, "offset": page * 200})
        response.raise_for_status()
        rows = response.json()["items"]
        body_bytes += len(response.content)
        done = {row["file_id"]: row for row in rows if row["file_id"] in remaining}
        finished.update({identity: row for identity, row in done.items() if row["status"] in FINAL})
        remaining.difference_update(done)
        if not remaining or len(rows) < 200:
            break
    return finished, page + 1, body_bytes


async def replay(args: argparse.Namespace, rows: list[dict[str, Any]]) -> None:
    directory = args.output
    record = directory / "events.jsonl"
    spec = {
        "system": args.system,
        "offset": args.offset,
        "count": args.count,
        "speed": args.speed,
        "post_concurrency": args.concurrency,
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
        "id_sha256": digest_ids(rows),
        "contest": args.contest if args.system == "domjudge" else "991",
        "api": args.api,
        "strategy": args.strategy if args.system == "algoos" else None,
        "poll_interval_s": 1,
    }
    ident = directory / "run.json"
    if args.system == "algoos":
        spec["poll_mode"] = args.poll_mode
    if args.resume:
        old = json.loads(ident.read_text())
        old.setdefault("poll_mode", "pages")
        if any(old.get(key) != value for key, value in spec.items()):
            raise ValueError("resume requires the same boot, window and parameters")
        spec = old
    else:
        directory.mkdir(parents=True, exist_ok=False)
        spec.update(start=time.monotonic(), started_at=datetime.now(UTC).isoformat())
        ident.write_text(json.dumps(spec, indent=2) + "\n")
        (directory / "source-manifest.json").write_text(
            json.dumps(
                [
                    {
                        k: v
                        for k, v in row.items()
                        if k in ("submission_id", "target_problem", "language", "source_hash", "creationTimeSeconds")
                    }
                    for row in rows
                ],
                indent=2,
            )
            + "\n"
        )
    old_entries: dict[str, dict[str, Any]] = {phase: {} for phase in PHASES}
    if record.exists():
        for row in map(json.loads, record.read_text().splitlines()):
            if row["event"] in old_entries:
                bucket = old_entries[row["event"]]
                if row["source_id"] in bucket:
                    raise ValueError("duplicate journal phase")
                bucket[row["source_id"]] = row
    intents = old_entries["submit_intent"]
    accepted = old_entries["accepted"]
    final = old_entries["terminal"]
    if set(intents) - set(accepted):
        raise RuntimeError("unresolved POST intent, reconcile platform records before resuming")
    pending = {row["platform_id"]: sid for sid, row in accepted.items() if sid not in final}
    clock_start = spec["start"]
    failures = []
    max_arrival = (rows[-1]["creationTimeSeconds"] - rows[0]["creationTimeSeconds"]) / args.speed
    if args.system == "domjudge":
        if args.dom_credentials:
            creds = json.loads(args.dom_credentials.read_bytes())
        else:
            creds = {
                "submit_user": os.environ["DOMJUDGE_SUBMIT_USER"],
                "submit_password": os.environ["DOMJUDGE_SUBMIT_PASSWORD"],
                "reader_user": os.environ["DOMJUDGE_READER_USER"],
                "reader_password": os.environ["DOMJUDGE_READER_PASSWORD"],
            }
        post_options = {"base_url": args.api, "auth": (creds["submit_user"], creds["submit_password"])}
        read_options = {"base_url": args.api, "auth": (creds["reader_user"], creds["reader_password"])}
    else:
        headers = {"Authorization": "Bearer " + os.environ["ALGOOS_API_TOKEN"]}
        post_options = read_options = {"base_url": args.api, "headers": headers}
    gate = asyncio.Semaphore(args.concurrency)
    pages = (len(rows) + 199) // 200 + 2
    with record.open("a") as log:
        async with (
            httpx.AsyncClient(**post_options, trust_env=False, timeout=30) as submit,
            httpx.AsyncClient(**read_options, trust_env=False, timeout=30) as reader,
        ):

            async def send(row: dict[str, Any]) -> None:
                sid = str(row["submission_id"])
                due = (row["creationTimeSeconds"] - rows[0]["creationTimeSeconds"]) / args.speed
                await asyncio.sleep(max(0, clock_start + due - time.monotonic()))
                async with gate:
                    if args.interrupt_after and len(intents) >= args.interrupt_after:
                        return
                    intents[sid] = event(
                        log, "submit_intent", sid, due_s=due, prepared_s=time.monotonic() - clock_start
                    )
                    sent = time.monotonic() - clock_start
                    try:
                        if args.system == "algoos":
                            response = await submit.post(
                                "/api/v1/submissions",
                                json={
                                    "problem_id": "cf991" + row["target_problem"],
                                    "language": row["language"],
                                    "evaluation_mode": "all_cases",
                                    "strategy": args.strategy,
                                    "source_base64": row["source_base64"],
                                },
                            )
                            id_key = "file_id"
                        else:
                            response = await submit.post(
                                endpoint(args.contest, "submissions"),
                                files={
                                    "code": (
                                        f"cf991_{sid}" + Path(row["path"]).suffix,
                                        base64.b64decode(row["source_base64"]),
                                        "text/plain",
                                    )
                                },
                                data={"problem_id": "cf991" + row["target_problem"], "language_id": row["language"]},
                            )
                            id_key = "id"
                        response.raise_for_status()
                        identity = str(response.json()[id_key])
                    except (httpx.HTTPError, ValueError, KeyError) as exc:
                        failures.append(sid)
                        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                        event(log, "submit_error", sid, error=type(exc).__name__, http_status=status, sent_s=sent)
                        return
                    accepted[sid] = event(
                        log,
                        "accepted",
                        sid,
                        platform_id=identity,
                        accepted_s=time.monotonic() - clock_start,
                        source_hash=row["source_hash"],
                        language=row["language"],
                        due_s=due,
                        sent_s=sent,
                    )
                    pending[identity] = sid

            jobs = [asyncio.create_task(send(row)) for row in rows if str(row["submission_id"]) not in intents]
            deadline = max(time.monotonic(), clock_start + max_arrival) + args.timeout
            try:
                while pending or not all(job.done() for job in jobs):
                    iteration = time.monotonic()
                    if iteration >= deadline:
                        raise TimeoutError(f"{len(pending)} accepted IDs have no terminal event")
                    if args.interrupt_after and len(accepted) >= args.interrupt_after and set(intents) == set(accepted):
                        event(log, "controlled_stop", "", accepted=len(accepted))
                        raise InterruptedError("controlled stop after durable acknowledgments")
                    if pending:
                        try:
                            views, requests, size = await snapshot(
                                reader,
                                args.system,
                                args.contest,
                                set(pending),
                                pages,
                                by_id=spec.get("poll_mode") == "ids",
                            )
                            event(
                                log,
                                "poll_sample",
                                "",
                                request_count=requests,
                                response_body_bytes=size,
                                duration_s=time.monotonic() - iteration,
                                pending=len(pending),
                            )
                        except httpx.HTTPError as exc:
                            event(
                                log,
                                "poll_error",
                                "",
                                error=type(exc).__name__,
                                observed_s=time.monotonic() - clock_start,
                            )
                            views = {}
                        observed = time.monotonic() - clock_start
                        for platform_id, view in views.items():
                            sid = pending.pop(platform_id)
                            final[sid] = event(
                                log,
                                "terminal",
                                sid,
                                platform_id=platform_id,
                                observed_s=observed,
                                verdict=view["verdict"],
                                native_verdict=view.get("native_verdict", view["verdict"]),
                                service_end=view.get("service_end", view.get("finalized_at")),
                                service_submit=view.get("submitted_at"),
                            )
                    await asyncio.sleep(max(0, 1 - (time.monotonic() - iteration)))
                await asyncio.gather(*jobs)
            finally:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
            if failures or len(accepted) != len(rows) or set(accepted) != set(final):
                raise RuntimeError("round has missing IDs or unresolved POST responses")
            if len({row["platform_id"] for row in accepted.values()}) != len(rows):
                raise RuntimeError("two sources unexpectedly map to one platform ID")

            export_start = time.monotonic()
            points = 0
            by_node: Counter[str] = Counter()
            case_by_source = {}
            cache_hits: Counter[str] = Counter()
            with gzip.open(directory / "details.jsonl.gz", "wt") as detail:
                for row in rows:
                    sid = str(row["submission_id"])
                    platform_id = accepted[sid]["platform_id"]
                    if args.system == "domjudge":
                        result = await collect(reader, args.contest, platform_id)
                        count = result["actual_runs"]
                    else:
                        result_response = await reader.get(f"/api/v1/submissions/{platform_id}")
                        result_response.raise_for_status()
                        result = result_response.json()
                        if result["source_hash"] != accepted[sid]["source_hash"]:
                            raise ValueError(f"source mismatch for {sid}")
                        done = [pt for pt in result["per_test"] if pt["state"] == "DONE"]
                        by_node.update(str(pt["node_id"]) for pt in done)
                        cache_hits.update(str(pt["cache_hit"]) for pt in done)
                        count = len(done)
                    if result["verdict"] != final[sid]["verdict"]:
                        raise ValueError(f"verdict changed for {sid}")
                    points += count
                    case_by_source[sid] = count
                    detail.write(json.dumps({"source_id": sid, "points": count, "result": result}) + "\n")
            last_sent = max(row["sent_s"] for row in accepted.values())
            last_done = max(row["observed_s"] for row in final.values())
            first_sent = min(row["sent_s"] for row in accepted.values())
            latency = [final[sid]["observed_s"] - send["sent_s"] for sid, send in accepted.items()]
            series = sorted(final.values(), key=lambda row: row["observed_s"])
            half = max(1, len(series) // 2)
            mid = series[half - 1]["observed_s"]
            front_points = sum(case_by_source[row["source_id"]] for row in series[:half])
            summary = {
                "accepted": len(accepted),
                "terminal": len(final),
                "actual_points": points,
                "verdicts": dict(Counter(row["verdict"] for row in final.values())),
                "points_by_eval_node": dict(by_node),
                "algoos_point_cache_hits": dict(cache_hits),
                "first_send_to_last_observed_s": last_done - first_sent,
                "drain_s": last_done - last_sent,
                "points_s": points / (last_done - first_sent),
                "first_half_points_s": front_points / max(0.001, mid - first_sent),
                "second_half_points_s": (points - front_points) / max(0.001, last_done - mid),
                "send_lateness_p95_s": percentile([row["sent_s"] - row["due_s"] for row in accepted.values()], 0.95),
                "turnaround_p50_s": percentile(latency, 0.50),
                "turnaround_p95_s": percentile(latency, 0.95),
                "turnaround_p99_s": percentile(latency, 0.99),
                "post_drain_export_s": time.monotonic() - export_start,
            }
            (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
            print(json.dumps(summary), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system", choices=["algoos", "domjudge", "inspect"])
    parser.add_argument("offset", type=int)
    parser.add_argument("count", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--api", help="base URL of the running judge")
    parser.add_argument("--contest", help="target contest external ID for DOMjudge")
    parser.add_argument("--dom-credentials", type=Path, help="private optional JSON with submit/reader credentials")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--strategy", default="cache_aware")
    parser.add_argument("--speed", type=float, default=1)
    parser.add_argument("--timeout", type=float, default=10800)
    parser.add_argument("--poll-mode", choices=("ids", "pages"), default="ids")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--interrupt-after", type=int, default=0)
    parser.add_argument("--archive", type=Path, default=ROOT / "assets/contests/codeforces991/sources.zip")
    args = parser.parse_args()
    rows = inputs(args.offset, args.count, args.archive)
    if args.system == "inspect":
        counts = Counter(row["language"] for row in rows)
        meta = {
            "offset": args.offset,
            "count": len(rows),
            "id_sha256": digest_ids(rows),
            "languages": dict(counts),
            "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
            "first_id": rows[0]["submission_id"],
            "last_id": rows[-1]["submission_id"],
        }
        args.output.write_text(json.dumps(meta, indent=2) + "\n")
        return
    if not args.api or (args.system == "domjudge" and not args.contest):
        parser.error("replay requires --api and DOMjudge additionally requires --contest")
    if any(not math.isfinite(value) or value <= 0 for value in (args.speed, args.timeout)) or args.concurrency < 1:
        parser.error("speed, timeout and concurrency must be finite and positive")
    if not 0 <= args.interrupt_after < args.count or (args.interrupt_after and args.resume):
        parser.error("controlled stop requires an exact non-final acceptance count on the first run")
    try:
        asyncio.run(replay(args, rows))
    except InterruptedError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(75) from exc


if __name__ == "__main__":
    main()
