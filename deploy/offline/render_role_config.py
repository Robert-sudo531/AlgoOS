"""Render a validated v2 role plan into a fresh, offline configuration preview.

Run on the preparation machine. This command does not contact target hosts,
copy files to /etc, create services or apply resource limits.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import math
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_INT = 2**63 - 1


class ConfigurationError(ValueError):
    """The source files cannot produce a valid configuration preview."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ConfigurationError(reason)


def sha256(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _constant(value: str) -> None:
    raise ConfigurationError(f"non-finite JSON constant: {value}")


def _tree(value: Any, depth: int = 0) -> None:
    require(depth < 64, "JSON nesting exceeds model limit")
    if isinstance(value, dict):
        for key, item in value.items():
            _tree(key, depth + 1)
            _tree(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _tree(item, depth + 1)
    elif isinstance(value, str):
        require("\0" not in value, "NUL in JSON string")
        value.encode("utf-8")
    elif type(value) is int:
        require(-MAX_INT - 1 <= value <= MAX_INT, "JSON integer exceeds int64 range")
    elif type(value) is float:
        require(math.isfinite(value), "non-finite JSON number")


def parse_json(payload: bytes) -> Any:
    require(len(payload) <= MAX_JSON_BYTES, "JSON file exceeds 16 MiB")
    try:
        value = json.loads(payload.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
        _tree(value)
        return value
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ConfigurationError(f"invalid UTF-8/JSON: {error}") from error


@dataclass(frozen=True)
class Document:
    path: Path
    raw: bytes
    data: dict[str, Any]

    @property
    def digest(self) -> str:
        return sha256(self.raw)


def read_document(path: Path) -> Document:
    require(path.stat().st_size <= MAX_JSON_BYTES, "JSON file exceeds 16 MiB")
    raw = path.read_bytes()
    value = parse_json(raw)
    require(isinstance(value, dict), "JSON root must be an object")
    return Document(path, raw, value)


def _schema(value: dict, schema: Path, label: str) -> None:
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")))
    error = next(validator.iter_errors(value), None)
    if error:
        pointer = "/" + "/".join(str(p) for p in error.absolute_path)
        raise ConfigurationError(f"{label}{pointer}: {error.message}")


def integer(value: Any, label: str) -> int:
    require(type(value) in (int, float), f"{label} must be an integer, not bool/string")
    require(math.isfinite(value) and int(value) == value and 0 <= value <= MAX_INT, f"{label} outside range")
    return int(value)


def canonical_host(value: str) -> str:
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        name = value.removesuffix(".").lower()
        labels = name.split(".")
        require(
            len(name) <= 253 and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in labels),
            "host must be an IP address or plain DNS name",
        )
        require(any("a" <= c <= "z" for c in name), "invalid numeric IP-like host")
        return name


def _inventory(document: Document, original: dict) -> dict[str, dict]:
    _schema(document.data, ROOT / "deploy/inventory/role_machine_inventory.schema.json", "inventory")
    machines = {}
    hosts = set()
    for item in document.data["machines"]:
        identity = item["machine_id"]
        require(identity not in machines, f"duplicate inventory machine_id: {identity}")
        host = canonical_host(item["host"])
        require(host not in hosts, "one target host cannot be counted as multiple physical machines")
        hosts.add(host)
        machines[identity] = {
            **item,
            "host": host,
            **{k: integer(item[k], k) for k in ("cpu_cores", "memory_bytes", "cache_bytes")},
        }
    expected = {m["machine_id"] for m in original["machines"]}
    require(set(machines) == expected, "inventory machine_ids must exactly match the planning input")
    for model in original["machines"]:
        actual = machines[model["machine_id"]]
        for field in ("cpu_cores", "memory_bytes", "cache_bytes"):
            # An unknown cache capacity was explicitly modelled as zero by P2.
            modeled = model[field] if model[field] is not None else 0
            require(
                integer(actual[field], field) >= integer(modeled, field),
                f"inventory {model['machine_id']} {field} is below the modeled resource envelope",
            )
    return machines


def _planner(planner: Path, mode: str, original: Document, plan: Document) -> dict:
    result = subprocess.run(
        [str(planner), mode, "--input", str(original.path), "--plan", str(plan.path)],
        capture_output=True,
        check=False,
        timeout=60,
    )
    try:
        data = parse_json(result.stdout)
    except ConfigurationError as error:
        raise ConfigurationError(f"planner {mode} returned invalid JSON") from error
    require(isinstance(data, dict), f"planner {mode} returned a non-object")
    require(result.returncode == 0, f"planner {mode} rejected sources: {data.get('error', data.get('status'))}")
    expected = ("role_model_inspection", "model_ready") if mode == "inspect" else ("role_plan_evaluation", "evaluated")
    require((data.get("kind"), data.get("status")) == expected, f"unexpected planner {mode} response")
    require(
        data.get("version") == 2 and data.get("input_sha256") == original.digest,
        f"planner {mode} source identity mismatch",
    )
    require(data.get("runtime_policy") == "cache_aware", "unsupported runtime policy")
    return data


def _configuration(original: Document, plan: Document) -> dict:
    result = {"input_sha256": original.digest, "runtime_policy": plan.data["runtime_policy"], "machines": []}
    for machine in sorted(plan.data["machines"], key=lambda m: m["machine_id"]):
        allocations = []
        for raw in sorted(machine["allocations"], key=lambda a: a["node_id"]):
            allocations.append(
                {
                    "role": raw["role"],
                    "node_id": raw["node_id"],
                    "cpu_cores": float(raw["cpu_cores"]),
                    **{k: integer(raw[k], k) for k in ("memory_bytes", "slots", "cache_bytes")},
                }
            )
        result["machines"].append(
            {
                "machine_id": machine["machine_id"],
                "fixed_roles": sorted(machine["fixed_roles"]),
                "allocations": allocations,
            }
        )
    return result


def prepare_bundle(
    input_path: Path, plan_path: Path, inventory_path: Path, planner: Path
) -> tuple[dict, dict[str, bytes]]:
    """Validate everything before creating an output directory or runtime file."""
    original, plan, inventory = (read_document(p.resolve(strict=True)) for p in (input_path, plan_path, inventory_path))
    _schema(original.data, ROOT / "planning/schemas/role_input_v2.schema.json", "input")
    _schema(plan.data, ROOT / "planning/schemas/role_output_v2.schema.json", "plan")
    require(
        plan.data["status"] == "ready" and plan.data["example_only"] is False, "only non-example ready plans allowed"
    )
    require(not plan.data["missing_fields"], "plan still lists missing information")
    require(plan.data["input_sha256"] == original.digest, "plan does not match raw input bytes")
    # Hard resources must be known before comparing declared host capacities.
    for m in original.data["machines"]:
        require(all(m[k] is not None for k in ("cpu_cores", "memory_bytes")), "machine CPU/RAM is unknown")
    mapping = _inventory(inventory, original.data)
    planner = planner.resolve(strict=True)
    require(planner.is_file() and os.access(planner, os.X_OK), "planner must be a built executable")
    planner_digest = sha256(planner.read_bytes())
    inspection = _planner(planner, "inspect", original, plan)
    evaluation = _planner(planner, "evaluate", original, plan)
    configuration = _configuration(original, plan)
    require(evaluation.get("evaluated_configuration") == configuration, "planner evaluated a different configuration")
    measured = evaluation["estimated_metrics"]
    require(isinstance(measured, dict), "planner did not produce complete predictions")
    predicted = plan.data["estimated_metrics"]
    require(
        math.isclose(
            float(predicted["estimated_makespan_ms"]),
            float(measured["estimated_makespan_ms"]),
            rel_tol=1e-9,
            abs_tol=1e-6,
        ),
        "plan makespan prediction does not reproduce",
    )
    require(
        integer(predicted["estimated_download_bytes"], "predicted download")
        == integer(measured["estimated_download_bytes"], "measured download"),
        "plan download prediction does not reproduce",
    )
    require(sha256(planner.read_bytes()) == planner_digest, "planner changed during validation")
    for doc in (original, plan, inventory):
        require(doc.path.read_bytes() == doc.raw, "a source file changed during validation")

    files = {
        "sources/role_input.json": original.raw,
        "sources/deployment_plan.json": plan.raw,
        "sources/machine_inventory.json": inventory.raw,
        "validation/inspection.json": json_bytes(inspection),
        "validation/evaluation.json": json_bytes(evaluation),
    }
    destinations = {}
    machines = []
    identities = set()
    runtime_paths = set()
    models = {m["machine_id"]: m for m in original.data["machines"]}
    for machine in configuration["machines"]:
        identity = machine["machine_id"]
        host = mapping[identity]
        model = models[identity]
        allocations = machine["allocations"]
        used = {
            "cpu_cores": sum(a["cpu_cores"] for a in allocations),
            "memory_bytes": sum(a["memory_bytes"] for a in allocations),
            "cache_bytes": sum(a["cache_bytes"] for a in allocations),
        }
        reserved = model["reserved_resources"]
        require(
            used["cpu_cores"] + float(reserved["cpu_cores"]) <= host["cpu_cores"] + 1e-9,
            "aggregate CPU exceeds mapped physical host",
        )
        require(
            used["memory_bytes"] + integer(reserved["memory_bytes"], "reserved RAM") <= host["memory_bytes"],
            "aggregate RAM exceeds mapped physical host",
        )
        require(used["cache_bytes"] <= host["cache_bytes"], "aggregate cache exceeds mapped physical host")
        for a in allocations:
            node, role = a["node_id"], a["role"]
            require(node not in identities, "node_id must be globally unique")
            identities.add(node)
            config = {
                "node_id": node,
                "role": role,
                "native_socket": f"/run/algoos/{node}.sock",
                "work_root": f"/var/lib/algoos/{role}/{node}",
                "cache_root": f"/var/cache/algoos/{node}",
                "max_parallel": a["slots"],
                "cache_max_bytes": a["cache_bytes"],
            }
            for key in ("native_socket", "work_root", "cache_root"):
                require(config[key] not in runtime_paths, f"runtime path collision: {key}")
                runtime_paths.add(config[key])
            relative = f"machines/{identity}/nodes/{node}.json"
            files[relative] = json_bytes(config)
            destinations[relative] = f"/etc/algoos/nodes/{node}.json"
            relative = f"machines/{identity}/instances/{node}.env"
            files[relative] = f"ALGOOS_WORKERS={a['slots']}\n".encode()
            destinations[relative] = f"/etc/algoos/instances/{node}.env"
            relative = f"machines/{identity}/resources/{node}.json"
            files[relative] = json_bytes(
                {
                    "node_id": node,
                    "machine_id": identity,
                    "scope": "agent_worker_children",
                    "limits": {k: a[k] for k in ("cpu_cores", "memory_bytes", "slots", "cache_bytes")},
                    "services": [f"algoos-{role}-agent@{node}.service", f"algoos-{role}-worker@{node}.service"],
                    "enforcement_status": "not_applied",
                }
            )
            destinations[relative] = f"/etc/algoos/resources/{node}.json"
        summary = {
            "machine_id": identity,
            "host": host["host"],
            "fixed_roles": machine["fixed_roles"],
            "declared_capacity": {k: host[k] for k in ("cpu_cores", "memory_bytes", "cache_bytes")},
            "capacity_source": host["capacity_source"],
            "reserved_resources": reserved,
            "execution_budgets": used,
            "node_ids": [a["node_id"] for a in allocations],
        }
        files[f"machines/{identity}/machine.json"] = json_bytes(summary)
        machines.append(summary)
    manifest = {
        "kind": "role_configuration_bundle",
        "version": 1,
        "stage": "P4.1",
        "status": "preview",
        "deployment_executed": False,
        "activation_ready": False,
        "live_host_checks_performed": False,
        "inventory_example_only": inventory.data["example_only"],
        "runtime_policy": "cache_aware",
        "input_sha256": original.digest,
        "plan_sha256": plan.digest,
        "inventory_sha256": inventory.digest,
        "configuration_sha256": evaluation["configuration_sha256"],
        "planner_sha256": planner_digest,
        "machine_count": len(machines),
        "instance_count": len(identities),
        "machines": machines,
        "shared_environment_file": "/etc/algoos/algoos.env",
        "runtime_destinations": destinations,
        "file_sha256": {name: sha256(data) for name, data in sorted(files.items())},
        "pending_steps": [
            "P4.2 per-instance startup, aggregate resource scopes and cache/staging semantics",
            "P4.3 live host checks, registration and online dispatch integration",
        ],
    }
    return manifest, files


def render_bundle(input_path: Path, plan_path: Path, inventory_path: Path, planner: Path, output: Path) -> dict:
    """Publish only into a new directory; write the completion manifest last."""
    require(not output.exists() and not output.is_symlink(), "output already exists; choose a fresh directory")
    manifest, files = prepare_bundle(input_path, plan_path, inventory_path, planner)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir()  # Exclusive creation also protects a concurrently created destination.
    for relative, payload in sorted(files.items()):
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(payload)
    with (output / "manifest.json").open("xb") as stream:
        stream.write(json_bytes(manifest))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("input", "plan", "inventory", "planner", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    try:
        manifest = render_bundle(args.input, args.plan, args.inventory, args.planner, args.output)
    except (ConfigurationError, OSError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "rejected", "error": str(error)}, ensure_ascii=False))
        return 1
    print(
        json.dumps(
            {
                "status": "preview_created",
                "output": str(args.output),
                "machine_count": manifest["machine_count"],
                "instance_count": manifest["instance_count"],
                "activation_ready": False,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
