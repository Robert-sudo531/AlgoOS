"""Build the control/API role roster from one preview and all runtime packages."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from algoos_control.role_binding import RoleRoster

from deploy.offline.render_role_config import json_bytes, prepare_bundle, read_document, require
from deploy.scripts.install_role_runtime import load_package


def prepare_control(bundle: Path, packages: list[Path], planner: Path, control_id: str, output: Path) -> dict:
    require(not output.exists() and not output.is_symlink(), "control output must be a fresh directory")
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", control_id) is not None, "invalid control identity")
    sources = bundle / "sources"
    preview, files = prepare_bundle(
        sources / "role_input.json", sources / "deployment_plan.json", sources / "machine_inventory.json", planner
    )
    observed = read_document(bundle / "manifest.json")
    for key, value in preview.items():
        if key != "planner_sha256":
            require(observed.data.get(key) == value, "control source preview changed")
    for relative, raw in files.items():
        require((bundle / relative).read_bytes() == raw, "control source preview file changed")
    plan = json.loads(files["sources/deployment_plan.json"])
    expected = {a["node_id"]: (m["machine_id"], a) for m in plan["machines"] for a in m["allocations"]}
    require(control_id not in expected, "control identity collides with an execution instance")
    require(
        {"compile", "eval"} <= {allocation["role"] for _, allocation in expected.values()},
        "control roster requires active compile/eval instances; zero-demand plans remain previews",
    )
    machines = set()
    nodes = []
    example = preview["inventory_example_only"]
    for package in packages:
        manifest, runtime_files = load_package(package)
        machine = manifest["machine_id"]
        require(machine not in machines, "duplicate runtime package machine")
        machines.add(machine)
        require(manifest.get("registration_api") == 1, "regenerate package with role registration API")
        for key in ("input_sha256", "plan_sha256", "configuration_sha256"):
            require(manifest[key] == preview[key], "runtime package belongs to another role plan")
        example = example or manifest["example_only"]
        for item in manifest["instances"]:
            node = item["node_id"]
            require(node in expected and expected[node][0] == machine, "runtime node/machine not in role plan")
            a = expected[node][1]
            require(
                (item["role"], item["slots"], item["cpu_cores"], item["workload_memory_bytes"], item["cache_bytes"])
                == (a["role"], a["slots"], a["cpu_cores"], a["memory_bytes"], a["cache_bytes"]),
                "runtime budget changed from role plan",
            )
            cfg = json.loads(runtime_files[f"etc/algoos/nodes/{node}.json"])
            require(
                cfg.get("machine_id") == machine
                and cfg.get("resource_profile") == f"/etc/algoos/resources/{node}.json",
                "runtime registration config missing",
            )
            nodes.append(
                {
                    "node_id": node,
                    "role": item["role"],
                    "machine_id": machine,
                    "slots_total": item["slots"],
                    "runtime_api": manifest["runtime_api"],
                    "profile_sha256": manifest["files_sha256"][f"etc/algoos/resources/{node}.json"],
                    "cpu_quota_us": item["cpu_quota_us"],
                    "cpu_period_us": item["cpu_period_us"],
                    "memory_max_bytes": item["memory_max_bytes"],
                    "cache_bytes": item["cache_bytes"],
                }
            )
    require({n["node_id"] for n in nodes} == set(expected), "control roster lacks planned instances")
    require(len(nodes) == len(expected), "duplicate control roster instance")
    roster = {
        "kind": "control_role_roster",
        "version": 1,
        "runtime_policy": "cache_aware",
        "control_node_id": control_id,
        "example_only": example,
        "input_sha256": preview["input_sha256"],
        "plan_sha256": preview["plan_sha256"],
        "configuration_sha256": preview["configuration_sha256"],
        "nodes": sorted(nodes, key=lambda n: n["node_id"]),
    }
    output.mkdir(parents=True)
    path = output / "role_roster.json"
    path.write_bytes(json_bytes(roster))
    loaded = RoleRoster.read(path)
    environment = (
        "ALGOOS_PLANNING_MODE=roles\nALGOOS_SCHEDULING_STRATEGY=cache_aware\n"
        "ALGOOS_PLACEMENT_PLAN=\nALGOOS_ROLE_MANIFEST=/etc/algoos/role_roster.json\n"
        f"ALGOOS_CONTROL_NODE_ID={control_id}\n"
    )
    (output / "control-mode.env").write_text(environment)
    manifest = {
        "kind": "control_role_configuration",
        "version": 1,
        "status": "prepared",
        "deployment_executed": False,
        "roster_sha256": loaded.sha256,
        "instance_count": len(nodes),
        "destinations": {
            "role_roster.json": "/etc/algoos/role_roster.json",
            "control-mode.env": "/etc/algoos/control-mode.env",
        },
    }
    (output / "manifest.json").write_bytes(json_bytes(manifest))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--runtime-package", type=Path, action="append", required=True)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--control-node-id", default="control-01")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = prepare_control(args.bundle, args.runtime_package, args.planner, args.control_node_id, args.output)
    except (ValueError, OSError) as error:
        print(json.dumps({"status": "rejected", "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
