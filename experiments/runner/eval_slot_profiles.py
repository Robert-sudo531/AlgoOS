"""Render equal-budget eval-slot pairs through the existing role validators.

This is offline preparation, never live deployment. Only eval slots change;
CPU, RAM, cache, machine placement and compile/special allocations stay fixed.
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
from pathlib import Path

from deploy.offline.render_role_config import json_bytes, prepare_bundle


def prepare_profiles(input_path: Path, plan_path: Path, inventory_path: Path,
                     planner: Path, output: Path, *, target_slots: int = 4) -> dict:
    original = json.loads(plan_path.read_bytes())
    allocations = [a for m in original["machines"] for a in m["allocations"] if a["role"] == "eval"]
    baseline_slots = sum(a["slots"] for a in allocations)
    if not allocations or baseline_slots != 2 or target_slots != 4:
        raise ValueError("this paired experiment requires baseline 2 and target 4 eval slots")
    prepared = []
    # All validation finishes in scratch files before creating the requested
    # destination. Existing output and source documents are never overwritten.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="algoos-slot-pair-") as temporary:
        for slots in (baseline_slots, target_slots):
            candidate = copy.deepcopy(original)
            if slots != baseline_slots:
                for machine in candidate["machines"]:
                    for allocation in machine["allocations"]:
                        if allocation["role"] == "eval":
                            allocation["slots"] *= 2
            candidate["variant"] = f"paired-eval-{slots}-slots"
            path = Path(temporary) / f"eval{slots}.json"
            path.write_bytes(json_bytes(candidate))
            evaluation = json.loads(subprocess.check_output(
                [str(planner.resolve()), "evaluate", "--input", str(input_path.resolve()), "--plan", str(path)]
            ))
            if evaluation.get("status") != "evaluated":
                raise ValueError(f"eval{slots} violates the frozen resource budget")
            candidate["estimated_metrics"] = {
                key: evaluation["estimated_metrics"][key]
                for key in ("estimated_makespan_ms", "estimated_download_bytes")
            }
            path.write_bytes(json_bytes(candidate))
            manifest, files = prepare_bundle(input_path, path, inventory_path, planner)
            prepared.append((slots, manifest, files))
    # The renderer's plan validation covers per-slot memory demand as well as
    # machine/role quotas and identity. Generating four slots can be rejected
    # for an undersized baseline; it never silently increases its resources.
    output.mkdir(parents=True, exist_ok=False)
    for slots, manifest, files in prepared:
        directory = output / f"eval{slots}"
        for relative, payload in files.items():
            path = directory / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        (directory / "manifest.json").write_bytes(json_bytes(manifest))
    comparison = {
        "kind": "eval_slot_pair", "version": 1, "baseline_slots": baseline_slots,
        "target_slots": target_slots, "only_changed_allocation_field": "eval.slots",
        "deployment_executed": False, "performance_measured": False,
        "input_sha256": prepared[0][1]["input_sha256"],
        "inventory_sha256": prepared[0][1]["inventory_sha256"],
        "profiles": [f"eval{slots}" for slots, _manifest, _files in prepared],
    }
    (output / "comparison.json").write_bytes(json_bytes(comparison))
    return comparison


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("input", "plan", "inventory", "planner", "output"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare_profiles(args.input, args.plan, args.inventory, args.planner, args.output), indent=2))


if __name__ == "__main__":
    main()
