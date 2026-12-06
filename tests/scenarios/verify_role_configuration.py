"""P4.1 preparation-machine check: generated role configurations, no live services."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def tree_digest(directory: Path) -> dict[str, str]:
    return {str(p.relative_to(directory)): digest(p.read_bytes()) for p in directory.rglob("*") if p.is_file()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(ROOT), str(ROOT / "nodes/workers/public/python"), str(ROOT / "nodes/data/python")]
    from algoos_config import load_node_config

    assert Path(inspect.getfile(load_node_config)).resolve().is_relative_to(ROOT)
    args.output.mkdir(parents=True)
    planner = args.planner.resolve(strict=True)
    original = ROOT / "planning/examples/role_input_evaluation.json"
    inventory = ROOT / "deploy/inventory/role_machines.example.json"
    renderer = ROOT / "deploy/offline/render_role_config.py"
    results = []

    def render(input_path: Path, plan: Path, machines: Path, output: Path, code: int) -> dict:
        run = subprocess.run(
            [
                sys.executable,
                str(renderer),
                "--input",
                str(input_path),
                "--plan",
                str(plan),
                "--inventory",
                str(machines),
                "--planner",
                str(planner),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert run.returncode == code, (run.stdout, run.stderr)
        response = json.loads(run.stdout)
        assert response["status"] == ("preview_created" if code == 0 else "rejected")
        return response

    for algorithm in ("greedy", "anneal"):
        command = [str(planner), "roles-" + algorithm, "--input", str(original)]
        if algorithm == "anneal":
            command += ["--iterations", "40", "--seed", "7"]
        plan = args.output / (algorithm + "_plan.json")
        generated = subprocess.run(command, capture_output=True, check=True, timeout=120)
        plan.write_bytes(generated.stdout)
        expected = json.loads(generated.stdout)
        output = args.output / (algorithm + "_preview")
        render(original, plan, inventory, output, 0)
        manifest = json.loads((output / "manifest.json").read_bytes())
        assert manifest["activation_ready"] is False and manifest["deployment_executed"] is False
        assert manifest["live_host_checks_performed"] is False
        assert manifest["input_sha256"] == digest(original.read_bytes())
        assert (output / "sources/deployment_plan.json").read_bytes() == generated.stdout
        allocations = {a["node_id"]: a for m in expected["machines"] for a in m["allocations"]}
        assert manifest["instance_count"] == len(allocations)
        seen = set()
        for path in output.glob("machines/*/nodes/*.json"):
            config = load_node_config(path)
            assert config.node_id not in seen
            seen.add(config.node_id)
            allocation = allocations[config.node_id]
            assert config.max_parallel == allocation["slots"]
            assert config.cache_max_bytes == allocation["cache_bytes"]
            assert config.role == allocation["role"]
        assert seen == set(allocations)
        for relative, sha in manifest["file_sha256"].items():
            assert digest((output / relative).read_bytes()) == sha
        before = tree_digest(output)
        render(original, plan, inventory, output, 1)
        assert tree_digest(output) == before
        results.append(
            {
                "algorithm": algorithm,
                "status": "PASSED",
                "bundle": output.name,
                "instances": len(allocations),
                "existing_output_preserved": True,
            }
        )
        print(f"[通过] {algorithm}: 真实规划输出 -> 配置预览, {len(allocations)}个实例, 当前NodeConfig读入一致")

    with tempfile.TemporaryDirectory(prefix="role-config-negative-") as temp:
        temp = Path(temp)
        plan = args.output / "greedy_plan.json"
        altered = temp / "input.json"
        altered.write_bytes(original.read_bytes() + b"\n")
        render(altered, plan, inventory, temp / "hash_rejected", 1)
        assert not (temp / "hash_rejected").exists()
        bad_plan = temp / "plan.json"
        data = json.loads(plan.read_bytes())
        data["estimated_metrics"]["estimated_makespan_ms"] = 0
        bad_plan.write_text(json.dumps(data), encoding="utf-8")
        render(original, bad_plan, inventory, temp / "metrics_rejected", 1)
        assert not (temp / "metrics_rejected").exists()
        bad_inventory = temp / "inventory.json"
        data = json.loads(inventory.read_bytes())
        data["machines"][2]["cpu_cores"] = 1
        bad_inventory.write_text(json.dumps(data), encoding="utf-8")
        render(original, plan, bad_inventory, temp / "capacity_rejected", 1)
        assert not (temp / "capacity_rejected").exists()
    print("[通过] 原输入哈希、预测复算及目标容量错误均拒绝; 未生成错误预览包")
    code = [
        "deploy/offline/render_role_config.py",
        "deploy/inventory/role_machine_inventory.schema.json",
        "deploy/inventory/role_machines.example.json",
        "nodes/workers/public/python/algoos_config/config.py",
    ]
    manifest = {
        "scope": "P4.1 offline role configuration previews only",
        "status": "PASSED",
        "executed_by": args.actor,
        "source_sha256": {name: digest((ROOT / name).read_bytes()) for name in code},
        "planner_sha256": digest(planner.read_bytes()),
        "positive_plan_algorithms": results,
        "negative_scenarios": ["raw_input_hash", "forged_prediction", "undersized_machine", "existing_output"],
        "runtime_loader": str(Path(inspect.getfile(load_node_config)).relative_to(ROOT)),
        "deployment_executed": False,
        "activation_ready": False,
        "not_run": ["P4.2 service installation/resource enforcement", "P4.3 registration/control integration"],
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("P4.1 方案到多实例配置预览验证通过; 未安装、启动服务或修改control")


if __name__ == "__main__":
    main()
