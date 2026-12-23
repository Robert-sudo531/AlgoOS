"""Deployment roster admission; never a submission/test-point placement table."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
HASH = re.compile(r"sha256:[0-9a-f]{64}")
FIELDS = (
    "node_id",
    "role",
    "machine_id",
    "profile_sha256",
    "runtime_api",
    "cpu_quota_us",
    "cpu_period_us",
    "memory_max_bytes",
)


class RoleBindingError(ValueError):
    pass


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise RoleBindingError(reason)


def decode_json(payload: bytes | str) -> dict:
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result and "\0" not in key, "duplicate/NUL role JSON key")
            result[key] = value
        return result

    require(len(payload) <= 16 * 1024 * 1024, "role JSON exceeds size limit")
    value = json.loads(payload, object_pairs_hook=pairs)
    require(isinstance(value, dict), "role JSON must be an object")
    return value


def identity_values(value: Any) -> dict:
    require(isinstance(value, dict) and set(value) == set(FIELDS), "runtime identity fields missing/unknown")
    for key in ("node_id", "machine_id"):
        require(type(value[key]) is str and ID.fullmatch(value[key]) is not None, "invalid runtime identity")
    require(value["role"] in {"compile", "eval", "special"}, "invalid runtime role")
    require(
        type(value["profile_sha256"]) is str and HASH.fullmatch(value["profile_sha256"]) is not None,
        "invalid runtime profile hash",
    )
    for key in ("runtime_api", "cpu_quota_us", "cpu_period_us", "memory_max_bytes"):
        require(
            type(value[key]) is int and 1 <= value[key] <= 2**63 - 1, "runtime capacities must be positive integers"
        )
    require(value["runtime_api"] == 1, "unsupported runtime resource API")
    return {key: value[key] for key in FIELDS}


@dataclass(frozen=True)
class RoleRoster:
    control_node_id: str
    nodes: dict[str, dict]
    sha256: str
    document: dict

    @classmethod
    def read(cls, path: Path) -> RoleRoster:
        raw = path.read_bytes()
        data = decode_json(raw)
        require(
            data.get("kind") == "control_role_roster" and type(data.get("version")) is int and data["version"] == 1,
            "unsupported role roster",
        )
        require(data.get("runtime_policy") == "cache_aware" and "assignments" not in data, "roster is not a task plan")
        control = data.get("control_node_id")
        require(type(control) is str and ID.fullmatch(control) is not None, "invalid control identity")
        require(isinstance(data.get("nodes"), list) and 1 <= len(data["nodes"]) <= 4096, "invalid role roster size")
        nodes = {}
        for item in data["nodes"]:
            identity = identity_values({key: item[key] for key in FIELDS})
            node = identity["node_id"]
            require(
                node != control and node not in nodes and node.startswith(identity["role"] + "-"),
                "role roster identity collision",
            )
            require(type(item["slots_total"]) is int and 1 <= item["slots_total"] <= 1024, "invalid role slot capacity")
            nodes[node] = {**identity, "slots_total": item["slots_total"]}
        require({"compile", "eval"} <= {x["role"] for x in nodes.values()}, "roster lacks compile/eval capacity")
        return cls(control, nodes, "sha256:" + hashlib.sha256(raw).hexdigest(), data)

    def validate_identity(self, value: Any, *, node_id: str | None = None, role: str | None = None) -> dict:
        identity = identity_values(value)
        node = identity["node_id"]
        require(node in self.nodes, "node is outside active role roster")
        expected = self.nodes[node]
        require(
            (node_id is None or node_id == node) and (role is None or role == identity["role"]),
            "result producer/role identity mismatch",
        )
        require(all(identity[key] == expected[key] for key in FIELDS), "runtime profile or effective capacity mismatch")
        return identity

    def validate_heartbeat(self, payload: dict) -> dict | None:
        if payload.get("node_id") == self.control_node_id:
            require(payload.get("role") == "control" and payload.get("slots_total") == 1, "control heartbeat mismatch")
            return None
        identity = self.validate_identity(
            payload.get("runtime_identity"), node_id=payload.get("node_id"), role=payload.get("role")
        )
        expected = self.nodes[identity["node_id"]]
        require(
            type(payload.get("slots_total")) is int and payload["slots_total"] == expected["slots_total"],
            "Agent/Worker slot capacity differs from roster",
        )
        require(
            type(payload.get("slots_used")) is int and 0 <= payload["slots_used"] <= payload["slots_total"],
            "invalid used slot count",
        )
        require(
            type(payload.get("load_score")) in (int, float)
            and math.isfinite(payload["load_score"])
            and payload["load_score"] >= 0,
            "invalid role load score",
        )
        return identity

    def matches_row(self, row: dict) -> bool:
        try:
            self.validate_identity(
                {
                    "node_id": row["node_id"],
                    "role": row["role"],
                    "machine_id": row["machine_id"],
                    "profile_sha256": row["resource_profile_sha256"],
                    "runtime_api": row["runtime_api"],
                    "cpu_quota_us": row["runtime_cpu_quota_us"],
                    "cpu_period_us": row["runtime_cpu_period_us"],
                    "memory_max_bytes": row["runtime_memory_max_bytes"],
                }
            )
            return row["slots_total"] == self.nodes[row["node_id"]]["slots_total"]
        except (RoleBindingError, KeyError):
            return False
