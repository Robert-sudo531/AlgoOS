"""Export valid judgements and real completed runs; absent metrics stay null."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

import httpx

from .common import save

VERDICTS = {
    "AC": "AC",
    "WA": "WA",
    "CE": "CE",
    "RTE": "RE",
    "TLE": "TLE",
    "MLE": "MLE",
    "OLE": "WA",
    "NO": "WA",
    "PE": "WA",
}


def endpoint(contest, resource):
    return "/api/v4/contests/" + quote(str(contest), safe="") + "/" + resource


def final_judgement(rows):
    complete = [row for row in rows if row.get("valid", True) and row.get("end_time") and row.get("judgement_type_id")]
    if len(complete) > 1:
        raise ValueError("multiple effective terminal judgements; reconcile rejudging before exporting")
    return complete[0] if complete else None


def assemble(submission_id, judgements, runs):
    final = final_judgement(judgements)
    if final is None:
        return None
    verdict = final["judgement_type_id"]
    if verdict not in VERDICTS:
        raise ValueError("unmapped native judgement type: " + str(verdict))
    ids = [str(row["id"]) for row in runs]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate run IDs")
    if any(str(row.get("judgement_id", final["id"])) != str(final["id"]) for row in runs):
        raise ValueError("run belongs to another judgement")
    if verdict == "CE" and runs:
        raise ValueError("CE unexpectedly has executed program runs")
    return {
        "platform_id": str(submission_id),
        "judgement_id": str(final["id"]),
        "native_verdict": verdict,
        "verdict": VERDICTS[verdict],
        "reason": "OUTPUT_LIMIT" if verdict == "OLE" else None,
        "start_time": final.get("start_time"),
        "end_time": final.get("end_time"),
        "max_run_time": final.get("max_run_time"),
        "actual_runs": len(runs),
        "judgements": judgements,
        "runs": runs,
        "node_id": final.get("judgehost"),
        "wall_ms": None,
        "mem_bytes": None,
        "metric_note": "Native run_time is not client turnaround; node/wall/memory absent from API remain null.",
    }


async def collect(client, contest, submission_id):
    response = await client.get(endpoint(contest, "judgements"), params={"submission_id": submission_id})
    response.raise_for_status()
    judgements = response.json()
    final = final_judgement(judgements)
    if final is None:
        return None
    response = await client.get(endpoint(contest, "runs"), params={"judging_id": final["id"]})
    response.raise_for_status()
    return assemble(submission_id, judgements, response.json())


def main():
    import asyncio

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--contest", required=True)
    parser.add_argument("--ids", type=Path, required=True, help="JSON array of platform IDs")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    identities = json.loads(args.ids.read_text())
    if len({str(i) for i in identities}) != len(identities):
        raise ValueError("duplicate submission IDs")

    async def execute():
        async with httpx.AsyncClient(
            base_url=args.api,
            trust_env=False,
            timeout=30,
            auth=(os.environ["DOMJUDGE_READER_USER"], os.environ["DOMJUDGE_READER_PASSWORD"]),
        ) as client:
            rows = [await collect(client, args.contest, identity) for identity in identities]
        if any(row is None for row in rows):
            raise RuntimeError("some submissions have no effective terminal judgement")
        save(args.output, rows)

    asyncio.run(execute())


if __name__ == "__main__":
    main()
