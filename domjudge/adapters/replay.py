"""Replay immutable source bytes through the team API with a durable ID journal."""

from __future__ import annotations

import argparse
import asyncio
import base64
import fcntl
import json
import os
import socket
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

import httpx

from .common import ROOT, project_imports, save, sha
from .export_results import collect, endpoint


async def replay(submit, reader, rows, output, *, contest, speed=100, concurrency=8, timeout=600, resume=False):
    if not rows or speed <= 0 or concurrency < 1 or timeout <= 0:
        raise ValueError("nonempty trace and positive speed/concurrency/timeout required")
    identities = [str(row["submission_id"]) for row in rows]
    if len(set(identities)) != len(rows) or any(not value.isdigit() for value in identities):
        raise ValueError("unique numeric source IDs required")
    for row in rows:
        if "sha256:" + sha(base64.b64decode(row["source_base64"], validate=True)) != row["source_hash"]:
            raise ValueError("frozen source hash mismatch")
    output = Path(output)
    trace = (json.dumps(rows, ensure_ascii=False, sort_keys=True) + "\n").encode()
    boot = sha(Path("/proc/sys/kernel/random/boot_id").read_bytes())
    config = {
        "trace_sha256": sha(trace),
        "contest": contest,
        "speed": speed,
        "concurrency": concurrency,
        "api": str(submit.base_url),
        "client_host": socket.gethostname(),
        "client_boot_sha256": boot,
        "compiler_policy_sha256": sha((ROOT / "protocol/policy_v1.json").read_bytes()),
    }
    if output.exists():
        if not resume:
            raise FileExistsError(output)
        manifest = json.loads((output / "manifest.json").read_text())
        if any(manifest.get(k) != v for k, v in config.items()):
            raise ValueError(
                "resume needs identical trace/config/client boot; use read-only export after a host reboot"
            )
    else:
        if resume:
            raise FileNotFoundError(output)
        output.mkdir(parents=True)
        (output / "results").mkdir()
        (output / "trace.json").write_bytes(trace)
        manifest = config | {
            "kind": "domjudge_http_replay",
            "version": 1,
            "started_at": datetime.now(UTC).isoformat(),
            "start_monotonic_ns": time.monotonic_ns(),
            "source_ids": identities,
            "data_source": "cluster",
            "formal_pair_completed": False,
        }
        save(output / "manifest.json", manifest)
    start = manifest["start_monotonic_ns"] / 1e9
    gate = asyncio.Semaphore(concurrency)
    with (output / "events.jsonl").open("a+", encoding="utf-8") as log:
        fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
        log.seek(0)
        previous = [json.loads(line) for line in log if line.strip()]
        accepted = {str(e["submission_id"]): str(e["platform_id"]) for e in previous if e["event"] == "accepted"}
        finished = {str(e["submission_id"]): e for e in previous if e["event"] == "terminal"}
        intents = {str(e["submission_id"]) for e in previous if e["event"] == "intent"}
        if len(set(accepted.values())) != len(accepted):
            raise ValueError("multiple source IDs refer to one platform ID")
        ambiguous = intents - set(accepted)
        if ambiguous:
            raise RuntimeError(
                "POST outcome needs server reconciliation; no automatic resubmission: " + str(sorted(ambiguous))
            )
        pending = {key: value for key, value in accepted.items() if key not in finished}

        def event(kind, **fields):
            value = {"event": kind, "elapsed_s": time.monotonic() - start, **fields}
            print(json.dumps(value, ensure_ascii=False), file=log, flush=True)
            if kind in {"intent", "accepted", "terminal"}:
                os.fsync(log.fileno())
            return value

        async def send(row):
            identity = str(row["submission_id"])
            if identity in intents:
                return
            due = (row["creationTimeSeconds"] - rows[0]["creationTimeSeconds"]) / speed
            await asyncio.sleep(max(0, start + due - time.monotonic()))
            async with gate:
                source = base64.b64decode(row["source_base64"], validate=True)
                suffix = Path(row["path"]).suffix
                filename = "cf991_" + identity + "_" + row["source_hash"][-16:] + suffix
                event(
                    "intent",
                    submission_id=identity,
                    source_hash=row["source_hash"],
                    language=row["language"],
                    original_language=row["programmingLanguage"],
                    due_s=due,
                    filename=filename,
                )
                intents.add(identity)
                try:
                    response = await submit.post(
                        endpoint(contest, "submissions"),
                        data={"problem_id": "cf991" + row["target_problem"], "language_id": row["language"]},
                        files={"code": (filename, source, "text/plain")},
                    )
                    response.raise_for_status()
                    identity_remote = str(response.json()["id"])
                    if not identity_remote.isdigit() or identity_remote in accepted.values():
                        raise ValueError("invalid or duplicate platform ID")
                    event(
                        "accepted",
                        submission_id=identity,
                        platform_id=identity_remote,
                        source_hash=row["source_hash"],
                        language=row["language"],
                    )
                    accepted[identity] = identity_remote
                    pending[identity] = identity_remote
                except (httpx.HTTPError, KeyError, ValueError) as error:
                    ambiguous.add(identity)
                    event(
                        "post_unresolved",
                        submission_id=identity,
                        error_type=type(error).__name__,
                        http_status=error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None,
                    )

        tasks = [asyncio.create_task(send(row)) for row in rows]
        deadline = (
            time.monotonic()
            + timeout
            + max(0, (rows[-1]["creationTimeSeconds"] - rows[0]["creationTimeSeconds"]) / speed)
        )
        try:
            while not all(task.done() for task in tasks) or pending:
                if time.monotonic() > deadline:
                    raise TimeoutError("accepted IDs retained; resume polling without reposting")
                for identity, platform_id in list(pending.items()):
                    try:
                        result = await collect(reader, contest, platform_id)
                    except httpx.HTTPError as error:
                        event(
                            "poll_error",
                            submission_id=identity,
                            platform_id=platform_id,
                            error_type=type(error).__name__,
                        )
                        continue
                    if result is None:
                        continue
                    save(output / "results" / (platform_id + ".json"), result)
                    finished[identity] = event(
                        "terminal",
                        submission_id=identity,
                        platform_id=platform_id,
                        verdict=result["verdict"],
                        native_verdict=result["native_verdict"],
                        actual_runs=result["actual_runs"],
                    )
                    pending.pop(identity)
                await asyncio.sleep(0.2)
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        summary = {
            "planned": len(rows),
            "sent": len(intents),
            "accepted": len(accepted),
            "terminal": len(finished),
            "unique_source_ids": len(set(identities)),
            "unresolved": sorted(ambiguous),
            "actual_runs": sum(row["actual_runs"] for row in finished.values()),
            "verdicts": dict(Counter(row["verdict"] for row in finished.values())),
            "formal_pair_completed": False,
        }
        save(output / "summary.json", summary)
        if ambiguous:
            raise RuntimeError("unresolved POST responses preserved for reconciliation")
        return summary


def main():
    project_imports()
    from experiments.runner.replay_codeforces import prepare_window

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--api", required=True)
    parser.add_argument("--contest", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--speed", type=float, default=100)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    dialects = json.loads((ROOT / "experiments/profiles/cf991_dialects.json").read_text())
    with ZipFile(args.archive) as archive:
        rows = prepare_window(archive, "991", args.offset, args.count, dialects)

    async def execute():
        async with (
            httpx.AsyncClient(
                base_url=args.api,
                trust_env=False,
                timeout=30,
                auth=(os.environ["DOMJUDGE_SUBMIT_USER"], os.environ["DOMJUDGE_SUBMIT_PASSWORD"]),
            ) as submit,
            httpx.AsyncClient(
                base_url=args.api,
                trust_env=False,
                timeout=30,
                auth=(os.environ["DOMJUDGE_READER_USER"], os.environ["DOMJUDGE_READER_PASSWORD"]),
            ) as reader,
        ):
            return await replay(
                submit,
                reader,
                rows,
                args.output,
                contest=args.contest,
                speed=args.speed,
                concurrency=args.concurrency,
                timeout=args.timeout,
                resume=args.resume,
            )

    print(json.dumps(asyncio.run(execute()), ensure_ascii=False))


if __name__ == "__main__":
    main()
