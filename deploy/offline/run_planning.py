"""One trigger: automatic completion, reference report, verified role rollout and rollback."""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from deploy.offline.automatic_deployment import (
    Coordinator,
    Transport,
    load_config,
    operational_plan,
    package_payload,
    runtime_signature,
)
from deploy.offline.plan_roles import digest, plan_roles, write_json
from deploy.offline.planning_defaults import ROOT, require
from deploy.offline.planning_report import report


def inventory_and_input(config, completed, normalization, folder, factory):
    targets = config["targets"]
    ids = {m["machine_id"] for m in completed["machines"]}
    require(ids == set(targets), "deployment targets must cover exactly the input machines")
    fixed = next((m["machine_id"] for m in completed["machines"] if "control" in m["fixed_roles"]), None)
    require(fixed == config["control_machine_id"], "control target differs from fixed planning location")
    probes = {}
    physical = set()
    for machine in completed["machines"]:
        target = targets[machine["machine_id"]]
        # A runtime must be preinstalled on hosts that execute roles or host control.
        probe = factory(target).call(
            "probe",
            {"runtime_required": bool(machine["allowed_roles"] or target["adopt_node_ids"]) or target["control"]},
        )
        require(
            type(probe.get("cpu_cores")) is int
            and type(probe.get("memory_bytes")) is int
            and probe["cpu_cores"] > 0
            and probe["memory_bytes"] > 0,
            "invalid target capacity response",
        )
        identity = probe.get("physical_instance_sha256")
        require(identity and identity not in physical, "same physical host is mapped to multiple planning machines")
        physical.add(identity)
        probes[machine["machine_id"]] = probe
    verified = copy.deepcopy(completed)
    defaults = {
        c["path"] for c in normalization.get("changes", []) if "defaulted" in c["action"] or "assumed" in c["action"]
    }
    adjustments = []
    inventory = {
        "kind": "role_machine_inventory",
        "version": 2,
        "description": "automatic target probes and configured budgets",
        "example_only": any(t["mode"] == "isolated_user" for t in targets.values()),
        "machines": [],
    }
    runtime = {
        "kind": "role_runtime_policy",
        "version": 1,
        "description": "configured service headroom for automatic rollout",
        "example_only": inventory["example_only"],
        "machines": [],
    }
    for index, machine in enumerate(verified["machines"]):
        target = targets[machine["machine_id"]]
        actual = probes[machine["machine_id"]]
        for field in ("cpu_cores", "memory_bytes"):
            path = f"/machines/{index}/{field}"
            old = machine[field]
            value = actual[field] if path in defaults else old
            if target.get("capacity_budget", {}).get(field) is not None:
                budget = target["capacity_budget"][field]
                require(
                    type(budget) is int and 0 < budget <= actual[field], "configured experiment budget exceeds target"
                )
                value = min(value, budget)
            require(value <= actual[field], f"{machine['machine_id']}: supplied {field} exceeds verified host capacity")
            if value != old:
                adjustments.append(
                    {
                        "path": path,
                        "original": old,
                        "value": value,
                        "action": "target_capacity_verified",
                        "reason": "actual probe bounded by configured experiment envelope",
                    }
                )
                machine[field] = value
        policy = target["runtime"]
        count = max(1, len(machine["allowed_roles"]))
        minimum_reserve = policy["outside_instances_memory_bytes"] + count * policy["instance_overhead_memory_bytes"]
        if machine["reserved_resources"]["memory_bytes"] < minimum_reserve:
            adjustments.append(
                {
                    "path": f"/machines/{index}/reserved_resources/memory_bytes",
                    "original": machine["reserved_resources"]["memory_bytes"],
                    "value": minimum_reserve,
                    "action": "service_headroom_reserved",
                    "reason": "cover configured service and outside-instance RAM",
                }
            )
            machine["reserved_resources"]["memory_bytes"] = minimum_reserve
        require(
            machine["reserved_resources"]["memory_bytes"] < machine["memory_bytes"],
            "no RAM left after service headroom",
        )
        inventory["machines"].append(
            {
                "machine_id": machine["machine_id"],
                "host": target["host"],
                "cpu_cores": machine["cpu_cores"],
                "memory_bytes": machine["memory_bytes"],
                "cache_bytes": machine["cache_bytes"],
                "capacity_source": "configured envelope checked against target probe",
            }
        )
        runtime["machines"].append(
            {
                "machine_id": machine["machine_id"],
                **policy,
                "source": "one-time configured headroom; actual performance calibration remains separate",
            }
        )
    write_json(folder / "machine_inventory.json", inventory)
    write_json(folder / "runtime_policy.json", runtime)
    write_json(folder / "verified_input.json", verified)
    write_json(folder / "target_probes.json", probes)
    return verified, adjustments, probes


def prepare_deployment(config, selected, folder, planner, factory):
    # Preparation is from the complete source checkout; use its packages, never another editable checkout.
    sys.path[:0] = [
        str(ROOT / p)
        for p in (
            "nodes/control/python",
            "nodes/data/python",
            "nodes/workers/public/python",
            "nodes/workers/compile/agent",
            "nodes/workers/eval/agent",
            "nodes/workers/special/agent",
        )
    ]
    from deploy.offline.prepare_role_control import prepare_control
    from deploy.offline.prepare_role_runtime import write_runtime
    from deploy.offline.render_role_config import render_bundle

    manifest = json.loads((selected / "manifest.json").read_text())
    source = selected / "input.completed.json"
    completed = json.loads(source.read_text())
    normalized = json.loads((selected / "normalization.json").read_text())
    verified, adjustments, probes = inventory_and_input(config, completed, normalized, folder, factory)
    # Replan after measured capacity/reservation changes; preserve the original user run.
    receipt = plan_roles(
        folder / "verified_input.json",
        folder / "planning",
        planner=planner,
        policy_path=selected / "defaults_policy.json",
        options=manifest["options"],
    )
    require(receipt["status"] == "ready", "verified target envelope did not yield a plan: " + str(receipt["error"]))
    final = Path(receipt["output"])
    candidate = json.loads((final / "deployment_plan.json").read_text())
    effective = operational_plan(candidate, final / "input.completed.json", planner, config["node_suffix"], folder)
    deployed_candidate = json.loads(effective.read_text())
    for index, (before, after) in enumerate(zip(candidate["machines"], deployed_candidate["machines"], strict=True)):
        for number, (old, new) in enumerate(zip(before["allocations"], after["allocations"], strict=True)):
            for key in ("node_id", "cpu_cores", "memory_bytes"):
                if old[key] != new[key]:
                    adjustments.append(
                        {
                            "path": f"/plan/machines/{index}/allocations/{number}/{key}",
                            "original": old[key],
                            "value": new[key],
                            "action": "deployment_normalized",
                            "reason": "stable cluster namespace and kernel-representable resource units",
                        }
                    )
    bundle = folder / "role_preview"
    render_bundle(final / "input.completed.json", effective, folder / "machine_inventory.json", planner, bundle)
    plan = json.loads(effective.read_text())
    packages = {}
    metadata = {}
    for machine in plan["machines"]:
        if machine["allocations"]:
            path = folder / ("runtime_" + machine["machine_id"])
            metadata[machine["machine_id"]] = write_runtime(
                bundle, folder / "runtime_policy.json", planner, machine["machine_id"], path
            )
            packages[machine["machine_id"]] = path
    require(packages, "zero-workload plan has no rollout")
    control = folder / "control_configuration"
    prepare_control(bundle, list(packages.values()), planner, config["control_node_id"], control)
    roster = json.loads((control / "role_roster.json").read_text())
    signature = runtime_signature(metadata, roster, probes)
    payloads = {}
    workers = {
        machine["machine_id"]
        for machine in verified["machines"]
        if machine["allowed_roles"] or config["targets"][machine["machine_id"]]["adopt_node_ids"]
    }
    for machine in sorted(workers | {config["control_machine_id"]}):
        payloads[machine] = {
            "signature": signature,
            "release_sha256": probes[machine]["release_sha256"],
            "package": package_payload(packages[machine]) if machine in packages else None,
            "roster": roster if machine == config["control_machine_id"] else None,
        }
    return final, effective, adjustments, probes, payloads, signature


def run_planning(
    input_path,
    output,
    *,
    planner=None,
    defaults_policy=None,
    options=None,
    deployment_config=None,
    report_only=False,
    transport_factory=Transport,
    fault=None,
):
    started = time.monotonic()
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    folder = output / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_planning_" + uuid4().hex[:8])
    folder.mkdir()
    document = {
        "kind": "role_planning_report",
        "version": 1,
        "planning_status": "failed",
        "deployment": {"status": "not_configured", "deployment_executed": False},
        "adjustments": [],
        "comparisons": [],
        "fallbacks": [],
    }
    selected = None
    source = None
    effective = None
    try:
        raw = Path(input_path).read_bytes()
        (folder / "input.original.json").write_bytes(raw)
        document["original_input_sha256"] = digest(raw)
        receipt = plan_roles(
            input_path, folder / "planning", planner=planner, policy_path=defaults_policy, options=options
        )
        selected = Path(receipt["output"])
        document["initial_run"] = str(selected.relative_to(folder))
        metadata = json.loads((selected / "manifest.json").read_text())
        document["solver_options"] = metadata.get("options", {})
        document["fallbacks"] += metadata.get("fallbacks", [])
        require(receipt["status"] == "ready", (receipt.get("error") or {}).get("message", "planning failed"))
        document["planning_status"] = "ready"
        source = selected / "input.completed.json"
        normalized = json.loads((selected / "normalization.json").read_text())
        document["adjustments"] += normalized["changes"]
        plan = json.loads((selected / "deployment_plan.json").read_text())
        effective = selected / "deployment_plan.json"
        document.update(plan=plan, completed_input=json.loads(source.read_text()))
        if report_only:
            document["deployment"]["status"] = "report_only"
        elif deployment_config:
            config = load_config(deployment_config)
            if any(m["allocations"] for m in plan["machines"]):
                binary = Path(metadata["planner"])
                final, effective, adjustments, probes, payloads, signature = prepare_deployment(
                    config, selected, folder, binary, transport_factory
                )
                selected = final
                source = final / "input.completed.json"
                document["adjustments"] += adjustments
                document["target_probes"] = probes
                document.update(plan=json.loads(effective.read_text()), completed_input=json.loads(source.read_text()))
                # Publish a pre-rollout report, then refresh it with the authoritative deployment outcome.
                document["deployment"] = {"status": "prepared", "deployment_executed": False}
                report(folder, document)
                coordinator = Coordinator(config, folder, transport_factory=transport_factory, fault=fault)
                document["deployment"] = coordinator.deploy(payloads, signature)
                document["events"] = coordinator.events
            else:
                document["deployment"]["status"] = "skipped_zero_workload"
        for path in sorted(selected.glob("search_reports/*.json")):
            try:
                candidate = json.loads(path.read_text())
                document["comparisons"].append(
                    {
                        "name": path.stem,
                        "status": candidate.get("status"),
                        "estimated_metrics": candidate.get("estimated_metrics") or candidate.get("anneal_metrics"),
                    }
                )
            except ValueError:
                pass
    except Exception as error:
        document["error"] = str(error)
        if document["deployment"]["status"] in {"not_configured", "prepared"}:
            document["deployment"]["status"] = "failed_before_change"
    document["elapsed_seconds"] = round(time.monotonic() - started, 6)
    if source and source.is_file():
        shutil.copyfile(source, folder / "input.completed.json")
    if effective and effective.is_file():
        shutil.copyfile(effective, folder / "deployment_plan.json")
    if selected and (selected / "defaults_policy.json").is_file():
        shutil.copyfile(selected / "defaults_policy.json", folder / "defaults_policy.json")
    path = report(folder, document)
    good = (
        document["planning_status"] == "ready"
        and not document.get("error")
        and document["deployment"]["status"]
        in {"not_configured", "report_only", "applied", "unchanged", "skipped_zero_workload"}
    )
    receipt = {
        "status": "ready" if good else "failed",
        "output": str(folder),
        "report": str(path),
        "planning_status": document["planning_status"],
        "deployment": document["deployment"]["status"],
        "deployment_executed": document["deployment"].get("deployment_executed", False),
    }
    write_json(
        folder / "manifest.json",
        receipt
        | {
            "kind": "automatic_planning_workflow",
            "version": 1,
            "planning_report": "planning_report.json",
            "elapsed_seconds": document["elapsed_seconds"],
        },
    )
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "work/planning/workflow")
    parser.add_argument("--planner", type=Path)
    parser.add_argument("--defaults-policy", type=Path)
    parser.add_argument("--deployment-config", type=Path)
    parser.add_argument("--report-only", action="store_true")
    for key in ("algorithm", "seed", "iterations", "budget", "timeout-s"):
        parser.add_argument("--" + key)
    args = parser.parse_args()
    options = {
        key: value
        for key in ("algorithm", "seed", "iterations", "budget", "timeout_s")
        if (value := getattr(args, key)) is not None
    }
    configuration = args.deployment_config or os.environ.get("ALGOOS_PLANNING_DEPLOYMENT_CONFIG")
    try:
        result = run_planning(
            args.input,
            args.output,
            planner=args.planner,
            defaults_policy=args.defaults_policy,
            options=options,
            deployment_config=configuration,
            report_only=args.report_only,
        )
    except (OSError, ValueError) as error:
        result = {"status": "failed", "error": str(error), "deployment_executed": False}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
