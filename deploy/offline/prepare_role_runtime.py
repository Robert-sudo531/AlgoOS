"""Prepare per-machine runtime units from a P4.1 preview and explicit overhead policy."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from algoos_nodes.resource_runtime import RESOURCE_API, cpu_quota, service_units, slice_name, slice_unit
from jsonschema import Draft202012Validator

from deploy.offline.render_role_config import json_bytes, prepare_bundle, read_document, require, sha256

ROOT = Path(__file__).resolve().parents[2]


def prepare_runtime(bundle: Path, policy_path: Path, planner: Path, machine_id: str) -> tuple[dict, dict[str, bytes]]:
    bundle = bundle.resolve(strict=True)
    observed = read_document(bundle / "manifest.json")
    source = bundle / "sources"
    expected, preview_files = prepare_bundle(
        source / "role_input.json", source / "deployment_plan.json", source / "machine_inventory.json", planner
    )
    require(set(observed.data) == set(expected), "preview manifest fields changed")
    for key, value in expected.items():
        if key != "planner_sha256":
            require(observed.data[key] == value, f"preview manifest field changed: {key}")
    for name, raw in preview_files.items():
        path = bundle / name
        require(not path.is_symlink() and path.read_bytes() == raw, f"preview file changed: {name}")
    policy_doc = read_document(policy_path.resolve(strict=True))
    policy = policy_doc.data
    schema = json.loads((ROOT / "deploy/inventory/role_runtime_policy.schema.json").read_text())
    error = next(Draft202012Validator(schema).iter_errors(policy), None)
    require(error is None, f"runtime policy invalid: {error.message if error else ''}")
    entries = {p["machine_id"]: p for p in policy["machines"]}
    require(len(entries) == len(policy["machines"]), "duplicate runtime policy machine")
    require(set(entries) == {m["machine_id"] for m in expected["machines"]}, "runtime policy machine set mismatch")
    require(machine_id in entries, "selected machine is not in the plan")
    p = entries[machine_id]
    machine = next(m for m in expected["machines"] if m["machine_id"] == machine_id)
    input_doc = read_document(source / "role_input.json")
    model = next(m for m in input_doc.data["machines"] if m["machine_id"] == machine_id)
    plan_doc = read_document(source / "deployment_plan.json")
    allocations = next(m for m in plan_doc.data["machines"] if m["machine_id"] == machine_id)["allocations"]
    require(allocations, "selected machine has no execution instances")
    overhead = p["instance_overhead_memory_bytes"]
    overhead_total = overhead * len(allocations)
    require(
        overhead_total + p["outside_instances_memory_bytes"] <= model["reserved_resources"]["memory_bytes"],
        "service overhead and outside-host reserve exceed planning reservation; increase reserve and replan",
    )
    files = {}
    modes = {}
    instances = []

    def put(name: str, payload: bytes, mode: int):
        require(name not in files, "runtime file collision")
        files[name] = payload
        modes[name] = mode

    for a in sorted(allocations, key=lambda x: x["node_id"]):
        node, role = a["node_id"], a["role"]
        config = json.loads(preview_files[f"machines/{machine_id}/nodes/{node}.json"])
        config["staging_max_bytes_per_job"] = p["staging_max_bytes_per_job"]
        config["machine_id"] = machine_id
        config["resource_profile"] = f"/etc/algoos/resources/{node}.json"
        put(f"etc/algoos/nodes/{node}.json", json_bytes(config), 0o640)
        put(f"etc/algoos/instances/{node}.env", f"ALGOOS_WORKERS={a['slots']}\n".encode(), 0o640)
        group_memory = a["memory_bytes"] + overhead
        quota, period, _ = cpu_quota(a["cpu_cores"])
        budget = slice_name(node)
        put(f"etc/systemd/system/{budget}", slice_unit(node, a["cpu_cores"], group_memory).encode(), 0o644)
        units = service_units(role, node)
        for unit, text in units.items():
            put("etc/systemd/system/" + unit, text.encode(), 0o644)
        record = {
            "node_id": node,
            "role": role,
            "slice": budget,
            "slots": a["slots"],
            "cpu_cores": a["cpu_cores"],
            "cpu_quota_us": quota,
            "cpu_period_us": period,
            "workload_memory_bytes": a["memory_bytes"],
            "overhead_memory_bytes": overhead,
            "memory_max_bytes": group_memory,
            "cache_bytes": a["cache_bytes"],
            "staging_max_bytes_per_job": p["staging_max_bytes_per_job"],
            "worker_service": f"algoos-{role}-worker@{node}.service",
            "agent_service": f"algoos-{role}-agent@{node}.service",
        }
        put(f"etc/algoos/resources/{node}.json", json_bytes(record), 0o640)
        instances.append(record)
    example = policy["example_only"] or expected["inventory_example_only"]
    manifest = {
        "kind": "role_runtime_package",
        "version": 1,
        "stage": "P4.2",
        "status": "prepared",
        "machine_id": machine_id,
        "host": machine["host"],
        "example_only": example,
        "activation_ready": not example,
        "deployment_executed": False,
        "runtime_api": RESOURCE_API,
        "registration_api": 1,
        "instances": instances,
        "outside_memory_floor_bytes": p["outside_instances_memory_bytes"],
        "host_required_memory_bytes": sum(i["memory_max_bytes"] for i in instances)
        + p["outside_instances_memory_bytes"],
        "host_required_cpu_cores": sum(i["cpu_cores"] for i in instances) + model["reserved_resources"]["cpu_cores"],
        "outside_cpu_cores": model["reserved_resources"]["cpu_cores"],
        "persistent_cache_bytes": sum(i["cache_bytes"] for i in instances),
        "staging_bytes": sum(i["slots"] * i["staging_max_bytes_per_job"] for i in instances),
        "disk_reserve_bytes": p["disk_reserve_bytes"],
        "reservation": {
            "planning_reserved_memory_bytes": model["reserved_resources"]["memory_bytes"],
            "instance_overhead_total_bytes": overhead_total,
            "remaining_outside_instances_bytes": model["reserved_resources"]["memory_bytes"] - overhead_total,
        },
        "source_preview_sha256": observed.digest,
        "source_policy_sha256": policy_doc.digest,
        "input_sha256": expected["input_sha256"],
        "plan_sha256": expected["plan_sha256"],
        "configuration_sha256": expected["configuration_sha256"],
        "files_sha256": {n: sha256(raw) for n, raw in sorted(files.items())},
        "file_modes": modes,
        "shared_environment_file": "/etc/algoos/algoos.env",
        "runtime_policy": "cache_aware",
        "cpu_overhead_policy": "Agent/Worker service CPU shares the assigned role CPU quota; no extra CPU added",
        "not_run": ["P4.3 control integration and business verdict smoke", "P5 full cluster/recovery matrix"],
    }
    return manifest, files


def write_runtime(bundle: Path, policy: Path, planner: Path, machine: str, output: Path) -> dict:
    require(not output.exists() and not output.is_symlink(), "runtime output already exists")
    manifest, files = prepare_runtime(bundle, policy, planner, machine)
    output.mkdir(parents=True)
    for name, payload in files.items():
        path = output / "root" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(payload)
        path.chmod(manifest["file_modes"][name])
    with (output / "manifest.json").open("xb") as stream:
        stream.write(json_bytes(manifest))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("bundle", "policy", "planner", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--machine", required=True)
    args = parser.parse_args()
    try:
        manifest = write_runtime(args.bundle, args.policy, args.planner, args.machine, args.output)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "rejected", "error": str(error)}, ensure_ascii=False))
        return 1
    print(
        json.dumps(
            {
                "status": "runtime_prepared",
                "machine_id": args.machine,
                "activation_ready": manifest["activation_ready"],
                "instances": len(manifest["instances"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
