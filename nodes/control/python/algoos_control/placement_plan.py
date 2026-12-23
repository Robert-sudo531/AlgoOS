"""Validate immutable test-point placement from the standalone C++ planner."""

import csv
import json
import re
from pathlib import Path

Plan = dict[tuple[str, ...], str]


def read_plan(path: Path) -> Plan:
    if path.suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("version") != 1 or not isinstance(payload.get("assignments"), list):
            raise ValueError("unsupported placement plan version or assignments")
        rows = [row for row in payload["assignments"] if row.get("role") == "eval"]
    else:
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            if reader.fieldnames != ["problem_id", "test_id", "node_id"]:
                raise ValueError("invalid placement plan header")
            rows = list(reader)
    plan: Plan = {}
    for row in rows:
        if None in row or any(not isinstance(row.get(key), str) for key in ("problem_id", "test_id", "node_id")):
            raise ValueError("invalid placement plan row")
        problem, test, node = row["problem_id"], row["test_id"], row["node_id"]
        if not problem or not test or len(test) > 64 or ":" in test or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", node):
            raise ValueError("invalid placement plan identifiers")
        key = (problem, test)
        if source := row.get("source_hash"):
            if not isinstance(source, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", source):
                raise ValueError("invalid placement source hash")
            key = (*key, source)
        if key in plan:
            raise ValueError("invalid placement plan duplicate target")
        plan[key] = node
    return plan
