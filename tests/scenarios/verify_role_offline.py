"""P5.1 offline batch: fresh build, regressions and role-plan-to-control matrix."""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIRS = ("planning", "nodes", "deploy", "protocol", "tests", "experiments")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def source_hashes():
    paths = [ROOT / "CMakeLists.txt", ROOT / "pyproject.toml"]
    for directory in SOURCE_DIRS:
        paths += [
            p
            for p in (ROOT / directory).rglob("*")
            if p.is_file()
            and not {"__pycache__", ".pytest_cache", ".ruff_cache", "build", "work", ".venv"}.intersection(
                p.relative_to(ROOT).parts
            )
            and p.suffix != ".pyc"
        ]
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted(paths)}


class Batch:
    def __init__(self, args):
        self.args = args
        self.output = args.output.resolve()
        require(not self.output.exists(), "output must be a fresh directory")
        require(not args.output.is_symlink(), "output must not be a symlink")
        self.output.mkdir(parents=True)
        self.build = args.build_dir.resolve()
        self.planner = self.build / "planning/algoos-plan"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("ALGOOS_")}
        self.env.update(
            PYTHONDONTWRITEBYTECODE="1",
            ALGOOS_PLANNER_BINARY=str(self.planner),
            ALGOOS_WORKER_BIN_DIR=str(self.build / "cpp"),
            ALGOOS_TEST_NATIVE_BUILD=str(self.build / "cpp"),
        )
        self.proof = {
            "scope": "P5.1 offline role-planning and configuration regression",
            "status": "RUNNING",
            "executed_by": args.actor,
            "data_source": "simulation",
            "deployment_executed": False,
            "services_started": False,
            "source_sha256": source_hashes(),
            "commands": [],
            "not_run": [
                "P5.2 live verdict/recovery batch",
                "six-VM migration",
                "cross-machine performance/network calibration",
                "Git commit/push/merge",
            ],
        }
        self.save()

    def save(self):
        write_json(self.output / "manifest.json", self.proof)

    def run(self, label, command, *, expected=0, stdout=None, timeout=300):
        started = time.monotonic()
        run = subprocess.run(
            [str(v) for v in command], cwd=ROOT, env=self.env, capture_output=True, timeout=timeout, check=False
        )
        log = self.output / "logs" / (label + ".txt")
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(run.stdout + b"\n--- stderr ---\n" + run.stderr)
        self.proof["commands"].append(
            {
                "label": label,
                "argv": [str(v) for v in command],
                "returncode": run.returncode,
                "expected_returncode": expected,
                "elapsed_seconds": round(time.monotonic() - started, 4),
                "log": str(log.relative_to(self.output)),
            }
        )
        self.save()
        require(run.returncode == expected, f"{label}: expected exit {expected}, got {run.returncode}; see {log}")
        if stdout:
            stdout.parent.mkdir(parents=True, exist_ok=True)
            stdout.write_bytes(run.stdout)
        return run.stdout

    def regressions(self):
        self.run(
            "configure",
            [
                "cmake",
                "-S",
                ROOT,
                "-B",
                self.build,
                "-G",
                "Ninja",
                "-DCMAKE_BUILD_TYPE=Debug",
                "-DALGOOS_BUILD_TESTS=ON",
                "-DALGOOS_SANITIZE=OFF",
            ],
        )
        self.run("build", ["cmake", "--build", self.build, "--parallel", self.args.jobs], timeout=1200)
        self.proof["planner_sha256"] = digest(self.planner)
        self.proof["worker_sha256"] = {
            role: digest(self.build / "cpp" / ("algoos-" + role)) for role in ("compile", "eval", "special")
        }
        self.run(
            "ctest",
            ["ctest", "--test-dir", self.build, "--output-on-failure", "--output-junit", self.output / "ctest.xml"],
        )
        native = list(ET.parse(self.output / "ctest.xml").iter("testcase"))
        required = {
            "algoos_core",
            "algoos_compiler_profiles",
            "algoos_plan",
            "algoos_role_model",
            "algoos_role_evaluator",
            "algoos_role_greedy",
            "algoos_role_anneal",
        }
        require({t.get("name") for t in native} >= required, "CTest omitted a required suite")
        require(not any(t.find("skipped") is not None for t in native), "CTest skipped a required check")
        self.proof["ctest"] = {"passed": len(native), "log": "logs/ctest.txt"}
        print(f"[通过] 重新构建与原生/规划器回归: {len(native)} 项 CTest", flush=True)
        self.run(
            "pytest",
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-rs",
                "tests/python",
                "--junitxml=" + str(self.output / "pytest.xml"),
                "-o",
                "cache_dir=" + str(self.build / "pytest-cache"),
            ],
        )
        tests = list(ET.parse(self.output / "pytest.xml").iter("testcase"))
        skipped = [
            {"test": t.get("name"), "reason": t.find("skipped").get("message")}
            for t in tests
            if t.find("skipped") is not None
        ]
        require(
            all("heartbeat uses the standalone model" in t["reason"] for t in skipped),
            "unexpected pytest skip; planner/native-dependent checks must run",
        )
        self.proof["python"] = {
            "passed": len(tests) - len(skipped),
            "skipped": skipped,
            "selection": "not integration; live scenarios reserved for P5.2",
            "log": "logs/pytest.txt",
        }
        paths = [
            "deploy/offline/prepare_role_control.py",
            "deploy/offline/prepare_role_runtime.py",
            "deploy/offline/render_role_config.py",
            "deploy/scripts/install_role_runtime.py",
            "nodes/control/python/algoos_control/role_binding.py",
            "nodes/control/python/algoos_control/deployment_mode.py",
            "nodes/workers/public/python/algoos_nodes/resource_runtime.py",
            *[str(p.relative_to(ROOT)) for p in sorted((ROOT / "tests/python").glob("test_role*.py"))],
            "tests/scenarios/verify_role_offline.py",
        ]
        self.run("ruff", [sys.executable, "-m", "ruff", "check", "--no-cache", *paths])
        self.proof["ruff"] = "PASSED"
        print(
            f"[通过] Python 回归 {len(tests) - len(skipped)} 项; 原 heartbeat 跳过 {len(skipped)} 项; Ruff 通过",
            flush=True,
        )

    def cli(self, folder, label, verb, source, *, options=(), code=0):
        path = folder / (label + ".json")
        raw = self.run(
            folder.name + "_" + label, [self.planner, verb, "--input", source, *options], expected=code, stdout=path
        )
        return json.loads(raw), raw, path

    def pipeline(self, source, plan_path, plan, folder):
        from algoos_config import Settings, load_node_config
        from algoos_control.deployment_mode import DeploymentMode
        from algoos_control.role_binding import RoleRoster

        from deploy.offline.prepare_role_control import prepare_control
        from deploy.offline.prepare_role_runtime import write_runtime
        from deploy.offline.render_role_config import render_bundle
        from deploy.scripts.install_role_runtime import load_package, stage_package

        preview = folder / "preview"
        result = render_bundle(
            source, plan_path, ROOT / "deploy/inventory/role_machines.example.json", self.planner, preview
        )
        allocations = {a["node_id"]: (m["machine_id"], a) for m in plan["machines"] for a in m["allocations"]}
        require(result["instance_count"] == len(allocations), "preview instance count differs from plan")
        if not allocations:
            try:
                prepare_control(preview, [], self.planner, "control-01", folder / "control")
            except ValueError:
                require(not (folder / "control").exists(), "zero-demand control left partial output")
            else:
                raise RuntimeError("zero-demand preview unexpectedly generated runnable control roster")
            return 0
        packages = []
        identities = {}
        for machine in plan["machines"]:
            if not machine["allocations"]:
                continue
            package = folder / ("runtime_" + machine["machine_id"])
            metadata = write_runtime(
                preview,
                ROOT / "deploy/inventory/role_runtime_policy.example.json",
                self.planner,
                machine["machine_id"],
                package,
            )
            checked, files = load_package(package)
            require(checked == metadata and not metadata["deployment_executed"], "runtime integrity mismatch")
            image = folder / ("image_" + machine["machine_id"])
            require(not stage_package(package, image)["deployment_executed"], "offline staging activated service")
            original = next(
                m for m in json.loads(source.read_bytes())["machines"] if m["machine_id"] == machine["machine_id"]
            )
            require(metadata["host_required_memory_bytes"] <= original["memory_bytes"], "service overhead exceeded RAM")
            require(metadata["host_required_cpu_cores"] <= original["cpu_cores"] + 1e-9, "shared CPU exceeded host")
            for item in metadata["instances"]:
                node = item["node_id"]
                cfg = load_node_config(image / "etc/algoos/nodes" / (node + ".json"))
                allocation = allocations[node][1]
                require(
                    (cfg.role, cfg.max_parallel, cfg.cache_max_bytes, cfg.machine_id)
                    == (allocation["role"], allocation["slots"], allocation["cache_bytes"], machine["machine_id"]),
                    "staged NodeConfig differs from planned allocation",
                )
                identity = {
                    "node_id": node,
                    "role": cfg.role,
                    "machine_id": cfg.machine_id,
                    "runtime_api": 1,
                    "profile_sha256": "sha256:"
                    + hashlib.sha256(files[f"etc/algoos/resources/{node}.json"]).hexdigest(),
                    "cpu_quota_us": item["cpu_quota_us"],
                    "cpu_period_us": item["cpu_period_us"],
                    "memory_max_bytes": item["memory_max_bytes"],
                }
                identities[node] = identity
            packages.append(package)
        control = folder / "control"
        manifest = prepare_control(preview, packages, self.planner, "control-01", control)
        roster = RoleRoster.read(control / "role_roster.json")
        require(set(roster.nodes) == set(allocations), "control roster instance coverage changed")
        for node, identity in identities.items():
            roster.validate_identity(identity, node_id=node, role=identity["role"])
            require(roster.nodes[node]["slots_total"] == allocations[node][1]["slots"], "roster slots changed")
        mode = DeploymentMode.load(
            replace(
                Settings(),
                planning_mode="roles",
                default_strategy="cache_aware",
                placement_plan_path=None,
                role_manifest_path=control / "role_roster.json",
                control_node_id="control-01",
            )
        )
        require(mode.roster.sha256 == manifest["roster_sha256"] and not mode.placement, "control loaded old task plan")
        return len(identities)

    def matrix(self):
        from jsonschema import Draft202012Validator

        for relative in (
            "planning/schemas/role_input_v2.schema.json",
            "planning/schemas/role_output_v2.schema.json",
            "deploy/inventory/role_machines.example.json",
            "deploy/inventory/role_runtime_policy.example.json",
        ):
            snapshot = self.output / "inputs" / Path(relative).name
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_bytes((ROOT / relative).read_bytes())
        base = json.loads((ROOT / "planning/examples/role_input_evaluation.json").read_bytes())
        # Explicit synthetic headroom for a possible three-role host, not measured service usage.
        for machine in base["machines"]:
            if machine["allowed_roles"]:
                machine["reserved_resources"]["memory_bytes"] = 512 << 20
        for problem in base["problems"]:
            problem["expected_submissions"] = 4
        variants = {
            name: copy.deepcopy(base)
            for name in ("complete", "zero_cache", "multi_role_one_host", "uniform", "unknown_cache", "zero_demand")
        }
        for machine in variants["zero_cache"]["machines"]:
            machine["cache_bytes"] = 0
        variants["multi_role_one_host"]["machines"][2]["allowed_roles"] = ["compile", "eval", "special"]
        variants["multi_role_one_host"]["machines"][3]["allowed_roles"] = []
        variants["uniform"]["workload"].update(arrival_pattern="uniform", window_ms=1000)
        for machine in variants["unknown_cache"]["machines"][2:]:
            machine["cache_bytes"] = None
        for problem in variants["zero_demand"]["problems"]:
            problem["expected_submissions"] = 0
        schema = Draft202012Validator(json.loads((ROOT / "planning/schemas/role_output_v2.schema.json").read_bytes()))
        rows = []
        for name, data in variants.items():
            for solver, seed in (("greedy", 0), ("anneal", 7), ("anneal", 42)):
                folder = self.output / "matrix" / f"{name}_{solver}_{seed}"
                folder.mkdir(parents=True)
                source = folder / "input.json"
                write_json(source, data)
                report = folder / "search.json"
                options = (
                    ["--budget", "6"]
                    if solver == "greedy"
                    else ["--iterations", "24", "--seed", str(seed), "--greedy-budget", "6", "--trace"]
                )
                plan, wire, path = self.cli(
                    folder, "plan", "roles-" + solver, source, options=[*options, "--report", report]
                )
                schema.validate(plan)
                require(
                    plan["status"] == "ready" and plan["input_sha256"] == digest(source), "ready/source hash mismatch"
                )
                require(
                    "assignments" not in plan and plan["runtime_policy"] == "cache_aware",
                    "new output contains task positions",
                )
                repeat_report = folder / "search_repeat.json"
                _, repeated, _ = self.cli(
                    folder, "plan_repeat", "roles-" + solver, source, options=[*options, "--report", repeat_report]
                )
                require(
                    wire == repeated and report.read_bytes() == repeat_report.read_bytes(),
                    "same input/seed/budget not reproducible",
                )
                inspected, _, _ = self.cli(folder, "inspect", "inspect", source, options=["--plan", path])
                require(inspected["status"] == "model_ready", "independent P2 budget check failed")
                evaluated, _, _ = self.cli(folder, "evaluate", "evaluate", source, options=["--plan", path])
                require(evaluated["status"] == "evaluated", "independent P3 re-evaluation failed")
                metrics = evaluated["estimated_metrics"]
                for key, value in plan["estimated_metrics"].items():
                    require(
                        math.isclose(value, metrics[key], rel_tol=1e-10, abs_tol=1e-8), "recomputed prediction differs"
                    )
                with tempfile.TemporaryDirectory(prefix="algoos-role-offline-") as temporary:
                    tree = Path(temporary)
                    instances = self.pipeline(source, path, plan, tree)
                    # Keep exact generated text once per digest, instead of thousands of duplicate files.
                    files, content = {}, {}
                    for generated in sorted(tree.rglob("*")):
                        if generated.is_file():
                            sha = digest(generated)
                            files[str(generated.relative_to(tree))] = sha
                            content[sha] = generated.read_bytes().decode("utf-8")
                    write_json(folder / "configuration.json", {"file_sha256": files, "content_utf8_by_sha256": content})
                if name == "multi_role_one_host":
                    active = [m for m in plan["machines"] if m["allocations"]]
                    require(
                        len(active) == 1
                        and {a["role"] for a in active[0]["allocations"]} == {"compile", "eval", "special"},
                        "forced multi-role scenario not exercised",
                    )
                rows.append(
                    {
                        "scenario": name,
                        "algorithm": solver,
                        "seed": seed,
                        "status": "PASSED",
                        "instances": instances,
                        "estimated_makespan_ms": metrics["estimated_makespan_ms"],
                        "estimated_download_bytes": metrics["estimated_download_bytes"],
                    }
                )
            print(f"[通过] 离线场景 {name}: 贪心与退火双 seed, 复现/复算/配置链路一致", flush=True)
        negatives = {}
        for name in (
            "missing_ram",
            "missing_bandwidth",
            "missing_cost",
            "missing_artifacts",
            "unknown_demand",
            "no_compile",
            "joint_ram",
            "model_limit",
            "boolean_cpu",
        ):
            negatives[name] = copy.deepcopy(base)
        negatives["missing_ram"]["machines"][2]["memory_bytes"] = None
        negatives["missing_bandwidth"]["machines"][2]["network"]["bandwidth_mbps"] = None
        negatives["missing_cost"]["problems"][0]["costs"]["eval"]["cpu_ms"] = None
        negatives["missing_artifacts"]["problems"][0]["artifacts"] = None
        negatives["unknown_demand"]["problems"][0]["expected_submissions"] = None
        for machine in negatives["no_compile"]["machines"]:
            machine["allowed_roles"] = [r for r in machine["allowed_roles"] if r != "compile"]
        cramped = negatives["joint_ram"]
        cramped["machines"][2]["allowed_roles"] = ["compile", "eval", "special"]
        cramped["machines"][2]["memory_bytes"] = (512 + 350) << 20
        cramped["machines"][3]["allowed_roles"] = []
        negatives["model_limit"]["problems"][0]["expected_submissions"] = 30000
        negatives["boolean_cpu"]["machines"][2]["cpu_cores"] = True
        rejected = []
        for name, data in negatives.items():
            folder = self.output / "negative" / name
            folder.mkdir(parents=True)
            source = folder / "input.json"
            write_json(source, data)
            expected = "needs_information" if name.startswith("missing_") or name == "unknown_demand" else "infeasible"
            if name == "model_limit":
                expected = "draft"
            if name == "boolean_cpu":
                expected = "invalid_input"
            for solver in ("greedy", "anneal"):
                options = ["--budget", "4"] if solver == "greedy" else ["--iterations", "8", "--greedy-budget", "4"]
                value, _, _ = self.cli(
                    folder,
                    solver,
                    "roles-" + solver,
                    source,
                    options=options,
                    code=2 if expected == "needs_information" else 1,
                )
                require(value["status"] == expected, f"{name}/{solver}: got {value['status']}, expected {expected}")
                if expected != "invalid_input":
                    schema.validate(value)
                    require(value["estimated_metrics"] is None, "nonready plan fabricated prediction")
                if expected == "needs_information":
                    require(value["missing_fields"], "missing input has no explicit field paths")
                rejected.append({"scenario": name, "algorithm": solver, "status": value["status"]})
        with (self.output / "matrix.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        write_json(self.output / "negative_cases.json", rejected)
        self.proof["matrix"] = {
            "positive_rows": len(rows),
            "negative_checks": len(rejected),
            "comparison": "matrix.csv",
            "negative_details": "negative_cases.json",
            "all_numbers": "synthetic model predictions; no measured cross-machine speedup",
        }
        print(f"[通过] 缺失信息/无解/模型上限/错误类型: {len(rejected)} 项检查", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--jobs", type=int, default=2, choices=range(1, 9))
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path[:0] = [
        str(ROOT),
        *[str(ROOT / p) for p in ("nodes/control/python", "nodes/data/python", "nodes/workers/public/python")],
    ]
    batch = Batch(args)
    try:
        batch.regressions()
        batch.matrix()
        require(source_hashes() == batch.proof["source_sha256"], "source changed during verification")
        batch.proof["status"] = "PASSED"
        batch.proof["evidence_sha256"] = {
            str(p.relative_to(batch.output)): digest(p)
            for p in sorted(batch.output.rglob("*"))
            if p.is_file() and p != batch.output / "manifest.json"
        }
    except Exception as error:
        batch.proof.update(status="FAILED", error=str(error))
        batch.save()
        print(f"P5.1 离线批次失败: {error}", file=sys.stderr, flush=True)
        return 1
    batch.save()
    print(f"P5.1 离线统一验收通过; 证据: {batch.output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
