"""Verify R1 automatic defaults and recovery without starting any services."""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    build = args.build_dir.resolve()
    planner = build / "planning/algoos-plan"
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    from deploy.offline.plan_roles import plan_roles

    proof = {
        "scope": "R1 automatic input completion and bounded recovery",
        "status": "FAILED",
        "executed_by": args.actor,
        "data_source": "simulation",
        "deployment_executed": False,
        "R2_report_and_automatic_deployment": "not implemented",
        "cases": [],
    }
    save(args.output / "manifest.json", proof)
    env = os.environ | {
        "PYTHONDONTWRITEBYTECODE": "1",
        "ALGOOS_PLANNER_BINARY": str(planner),
        "ALGOOS_WORKER_BIN_DIR": str(build / "cpp"),
        "ALGOOS_TEST_NATIVE_BUILD": str(build / "cpp"),
    }

    def check(label, command):
        run = subprocess.run([str(a) for a in command], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        (args.output / (label + ".txt")).write_text(run.stdout + "\n--- stderr ---\n" + run.stderr)
        if run.returncode:
            raise RuntimeError(f"{label} failed; see {args.output}/{label}.txt")
        return run.stdout

    try:
        for file in (planner, *[build / "cpp" / ("algoos-" + r) for r in ("compile", "eval", "special")]):
            if not file.is_file():
                raise RuntimeError(f"build the whole project first: missing {file}")
        check(
            "ctest",
            [
                "ctest",
                "--test-dir",
                build,
                "--output-on-failure",
                "--output-junit",
                args.output.resolve() / "ctest.xml",
            ],
        )
        native = list(ET.parse(args.output / "ctest.xml").iter("testcase"))
        assert len(native) == 7 and not any(t.find("skipped") is not None for t in native)
        check(
            "python",
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-rs",
                "tests/python",
                "--junitxml=" + str(args.output.resolve() / "python.xml"),
                "-o",
                "cache_dir=" + str(build / "r1-pytest-cache"),
            ],
        )
        tests = list(ET.parse(args.output / "python.xml").iter("testcase"))
        skipped = [t for t in tests if t.find("skipped") is not None]
        assert all("heartbeat uses the standalone model" in t.find("skipped").get("message", "") for t in skipped)
        check(
            "ruff",
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--no-cache",
                "deploy/offline/planning_defaults.py",
                "deploy/offline/plan_roles.py",
                "tests/python/test_planning_defaults.py",
                "tests/scenarios/verify_planning_defaults.py",
            ],
        )
        print(
            f"[通过] Python {len(tests) - len(skipped)} 项, 原 heartbeat 跳过 {len(skipped)} 项; CTest 7 项; Ruff",
            flush=True,
        )
        base = json.loads((ROOT / "planning/examples/role_input_evaluation.json").read_text())
        partial = json.loads((ROOT / "planning/examples/role_input_partial.json").read_text())
        variants = {
            "complete": (base, "ready"),
            "partial": (partial, "ready"),
            "minimal": ({"machines": [{"machine_id": "host"}]}, "ready"),
            "zero_workload": (copy.deepcopy(base), "ready"),
            "unit_and_invalid_numbers": (copy.deepcopy(base), "ready"),
            "missing_nested_groups": (copy.deepcopy(base), "ready"),
            "known_reservation_conflict": (copy.deepcopy(base), "failed"),
            "known_role_infeasibility": (copy.deepcopy(base), "failed"),
        }
        for p in variants["zero_workload"][0]["problems"]:
            p["expected_submissions"] = 0
        m = variants["unit_and_invalid_numbers"][0]["machines"][2]
        m.update(cpu_cores="3 cores", memory_bytes="4 GiB", cpu_score=True)
        m["network"] = {"bandwidth_mbps": "12.5 MB/s", "rtt_ms": "invalid"}
        p = variants["missing_nested_groups"][0]["problems"][1]
        for key in ("limits", "costs", "artifacts", "size_parameters"):
            p.pop(key, None)
        variants["known_reservation_conflict"][0]["machines"][2]["reserved_resources"]["cpu_cores"] = 4
        for m in variants["known_role_infeasibility"][0]["machines"]:
            m["allowed_roles"] = [r for r in m["allowed_roles"] if r != "compile"]
        source_dir = args.output / "inputs"
        source_dir.mkdir()
        for name, (raw, expected) in variants.items():
            source = source_dir / (name + ".json")
            save(source, raw)
            receipt = plan_roles(source, args.output / "runs", planner=planner, options={"budget": 4, "iterations": 12})
            assert receipt["status"] == expected, (name, receipt)
            manifest = json.loads((Path(receipt["output"]) / "manifest.json").read_text())
            assert not manifest["deployment_executed"]
            assert all(
                a["command"][0] == str(planner)
                and a["command"][1] in {"roles-greedy", "roles-anneal", "inspect", "evaluate"}
                for a in manifest["attempts"]
            )
            proof["cases"].append(
                {
                    "name": name,
                    "expected": expected,
                    "actual": receipt["status"],
                    "run": str(Path(receipt["output"]).relative_to(args.output)),
                }
            )
            print(f"[通过] {name}: {expected}", flush=True)
        proof.update(
            status="PASSED",
            python={
                "passed": len(tests) - len(skipped),
                "skipped": len(skipped),
                "integration": "10 deselected; no live-cluster run",
            },
            native_ctest=7,
            ruff="PASSED",
            coverage_note=(
                "per-field real C++ solving, compact defaults, timeout/budget fallback, "
                "response tampering, dual hashes, and fixed-input repeatability"
            ),
        )
    except Exception as error:
        proof["error"] = str(error)
        print(f"R1 验收失败: {error}", file=sys.stderr, flush=True)
    save(args.output / "manifest.json", proof)
    if proof["status"] != "PASSED":
        return 1
    print(f"R1 自动补全与有界恢复验证通过; 证据: {args.output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
