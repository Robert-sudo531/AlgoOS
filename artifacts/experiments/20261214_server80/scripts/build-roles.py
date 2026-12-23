"""Unified role config & real offline planner builder for 80-vCPU server experiments.

Implements the exact frozen CF991 A-F offline model from docs/operations/server_experiment_80vcpu.md Section 5:
- Compile CPU medians: A=284.5, B=407.5, C=747.0, D=E=F=545.5 ms
- Eval CPU per case: 1 ms; F checker CPU per case: 20 ms
- Real test counts: A=76, B=61, C=69, D=72, E=61, F=222
- Representative batch/cold workload: 9, 13, 15, 18, 8, 1 (64 submissions)
- Anneal: --greedy-budget 32 --seed 7 --iterations 200 --greedy-variant best
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

from deploy.offline.prepare_role_control import prepare_control
from deploy.offline.prepare_role_runtime import write_runtime
from deploy.offline.render_role_config import json_bytes, render_bundle

REPO = Path("/opt/algoos")
PLANNER = REPO / "build/planning/algoos-plan"
PROBLEMS_DIR = Path("/opt/formal-problems")
M = 1 << 20
G = 1 << 30

COMPILE_MS = {"A": 284.5, "B": 407.5, "C": 747.0, "D": 545.5, "E": 545.5, "F": 545.5}
REP_SUBS = {"A": 9, "B": 13, "C": 15, "D": 18, "E": 8, "F": 1}


def cf991_problems(eval_cpu_ms: float = 1.0, special_cpu_ms: float = 20.0) -> list[dict]:
    items = []
    for letter in "ABCDEF":
        pid = f"cf991{letter}"
        folder = PROBLEMS_DIR / pid
        cfg = json.loads((folder / "problem.json").read_bytes())
        tests = cfg["tests"]
        in_sizes = [(folder / t["input"]).stat().st_size for t in tests]
        out_sizes = [(folder / t["output"]).stat().st_size for t in tests]
        avg_in = max(1, round(sum(in_sizes) / len(in_sizes)))
        avg_out = max(1, round(sum(out_sizes) / len(out_sizes)))
        is_special = letter == "F"
        checker_bytes = None
        if is_special:
            for cand in (folder / "checker.cpp", folder / "checker"):
                if cand.is_file():
                    checker_bytes = max(4096, cand.stat().st_size)
                    break
            if checker_bytes is None:
                checker_bytes = 65536
        items.append({
            "problem_id": pid,
            "judge_mode": "special" if is_special else "normal",
            "test_case_count": len(tests),
            "expected_submissions": REP_SUBS[letter],
            "size_parameters": {"cases": len(tests)},
            "input_bytes_per_case": avg_in,
            "output_bytes_per_case": avg_out,
            "time_complexity": "observed_cf991",
            "space_complexity": "observed_cf991",
            "limits": {
                "time_ms": int(cfg.get("time_limit_ms", 1000)),
                "memory_bytes": int(cfg.get("memory_limit_mib", 256)) * M,
            },
            "costs": {
                "compile": {
                    "cpu_ms": COMPILE_MS[letter],
                    "memory_bytes": 512 * M,
                    "source": "server_experiment_80vcpu.md Sec 5 frozen calibration",
                },
                "eval": {
                    "cpu_ms": eval_cpu_ms,
                    "memory_bytes": int(cfg.get("memory_limit_mib", 256)) * M,
                    "source": "server_experiment_80vcpu.md Sec 5 frozen calibration" if eval_cpu_ms == 1.0 else f"empirical sandbox-inclusive calibration ({eval_cpu_ms}ms/case)",
                },
                "special": (
                    {
                        "cpu_ms": special_cpu_ms,
                        "memory_bytes": 128 * M,
                        "source": "planning/defaults_policy.json frozen 20ms checker" if special_cpu_ms == 20.0 else f"empirical sandbox-inclusive special ({special_cpu_ms}ms/case)",
                    }
                    if is_special
                    else None
                ),
            },
            "artifacts": {
                "source_bytes": 2048,
                "binary_bytes": 32768,
                "answer_bytes_per_case": avg_out,
                "checker_bytes": checker_bytes,
                "source": "CF991 problems.json real sizes + frozen artifact estimates",
            },
        })
    return items


def build_and_render(
    out: Path,
    description: str,
    machines_spec: list[dict],
    mode: str,
    fixed_allocs: dict[str, list[dict]] | None = None,
    bw_mbps: int = 1000,
    rtt_ms: float = 1.0,
    eval_cpu_ms: float = 1.0,
    special_cpu_ms: float = 20.0,
) -> dict:
    if out.exists():
        raise FileExistsError(out)
    out.mkdir(parents=True)

    problems = cf991_problems(eval_cpu_ms=eval_cpu_ms, special_cpu_ms=special_cpu_ms)
    model = {
        "kind": "role_planning_input",
        "version": 2,
        "description": description,
        "reference_cpu": "80-vCPU host nominal vCPU (score=1.0; slow=0.5)",
        "runtime_policy": "cache_aware",
        "machines": [
            {
                "machine_id": m["machine_id"],
                "cpu_cores": m["cpu_cores"],
                "cpu_score": m.get("cpu_score", 1.0),
                "memory_bytes": m["memory_bytes"],
                "cache_bytes": m["cache_bytes"],
                "network": {"bandwidth_mbps": bw_mbps, "rtt_ms": rtt_ms},
                "reserved_resources": {
                    "cpu_cores": m["reserved_cpu"],
                    "memory_bytes": m["reserved_mem_bytes"],
                },
                "fixed_roles": m["fixed_roles"],
                "allowed_roles": [] if m["fixed_roles"] else ["compile", "eval", "special"],
            }
            for m in machines_spec
        ],
        "problems": problems,
        "workload": {
            "problem_count": len(problems),
            "arrival_pattern": "batch",
            "window_ms": None,
            "cache_state": "cold",
        },
    }
    inp = out / "input.json"
    inp.write_bytes(json_bytes(model))

    t0 = time.monotonic()
    report_path = out / "solver-report.json"
    if mode == "fixed":
        assert fixed_allocs is not None
        candidate = json.loads(subprocess.check_output([str(PLANNER), "roles-greedy", "--input", str(inp), "--budget", "4"]))
        candidate["variant"] = description[:48]
        for m in candidate["machines"]:
            if m["machine_id"] in fixed_allocs:
                m["allocations"] = fixed_allocs[m["machine_id"]]
        plan = out / "plan.json"
        plan.write_bytes(json_bytes(candidate))
        ev = json.loads(subprocess.check_output([str(PLANNER), "evaluate", "--input", str(inp), "--plan", str(plan)]))
        candidate["estimated_metrics"] = {
            k: ev["estimated_metrics"][k] for k in ("estimated_makespan_ms", "estimated_download_bytes")
        }
        plan.write_bytes(json_bytes(candidate))
        solve_s = time.monotonic() - t0
    elif mode == "anneal":
        raw = subprocess.check_output([
            str(PLANNER),
            "roles-anneal",
            "--input", str(inp),
            "--seed", "7",
            "--iterations", "200",
            "--greedy-budget", "32",
            "--greedy-variant", "best",
            "--report", str(report_path),
        ])
        solve_s = time.monotonic() - t0
        candidate = json.loads(raw)
        plan = out / "plan.json"
        plan.write_bytes(json_bytes(candidate))
    else:
        raise ValueError(f"unsupported mode: {mode}")

    inventory = out / "inventory.json"
    inventory.write_bytes(json_bytes({
        "kind": "role_machine_inventory",
        "version": 2,
        "example_only": False,
        "description": description,
        "machines": [
            {
                "machine_id": m["machine_id"],
                "host": m["address"],
                "cpu_cores": m["cpu_cores"],
                "memory_bytes": m["memory_bytes"],
                "cache_bytes": m["cache_bytes"],
                "capacity_source": "Pinned KVM domain XML bounded by guest MemTotal",
            }
            for m in machines_spec
        ],
    }))
    runtime = out / "runtime.json"
    runtime.write_bytes(json_bytes({
        "kind": "role_runtime_policy",
        "version": 1,
        "example_only": False,
        "description": f"{description}. 256 MiB service overhead per role instance.",
        "machines": [
            {
                "machine_id": m["machine_id"],
                "outside_instances_memory_bytes": m["outside_mem_bytes"],
                "instance_overhead_memory_bytes": 256 * M,
                "staging_max_bytes_per_job": 128 * M,
                "disk_reserve_bytes": 4 * G,
                "source": "80 vCPU verified VM capacity",
            }
            for m in machines_spec
        ],
    }))

    bundle = out / "preview"
    render_bundle(inp, plan, inventory, PLANNER, bundle)
    pkgs = []
    for m in machines_spec:
        if m["fixed_roles"]:
            continue
        allocs = next(x["allocations"] for x in candidate["machines"] if x["machine_id"] == m["machine_id"])
        if not allocs:
            continue
        pkg = out / m["machine_id"]
        write_runtime(bundle, runtime, PLANNER, m["machine_id"], pkg)
        pkgs.append(pkg)
    prepare_control(bundle, pkgs, PLANNER, "control-80", out / "control")

    summary = {
        "mode": mode,
        "solve_s": round(solve_s, 3),
        "estimated_metrics": candidate.get("estimated_metrics"),
        "active_machines": [p.name for p in pkgs],
        "allocations": {
            m["machine_id"]: [
                {k: a[k] for k in ("role", "node_id", "slots", "cpu_cores", "memory_bytes", "cache_bytes")}
                for a in m["allocations"]
            ]
            for m in candidate["machines"]
            if m["allocations"]
        },
    }
    if report_path.is_file():
        rep = json.loads(report_path.read_bytes())
        summary["greedy_metrics"] = rep.get("greedy_metrics")
        summary["anneal_metrics"] = rep.get("anneal_metrics")
        summary["anneal_evaluations"] = rep.get("anneal_evaluations")
        summary["greedy_evaluations"] = rep.get("greedy_evaluations")
        summary["same_as_greedy"] = rep.get("configuration_sha256") == rep.get("greedy_configuration_sha256")
    (out / "build-summary.json").write_bytes(json_bytes(summary))
    print(json.dumps(summary, indent=2))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("profile", choices=[
        "a8-fixed", "a8-half", "a8-slow-anneal",
        "scale-X8", "scale-X16", "scale-X32", "scale-X56", "a4-fixed",
        "h8-fixed", "h8-anneal", "h8-anneal-cal",
    ])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--mem-map", required=True, help="JSON map of machine_id -> usable MemTotal bytes")
    args = ap.parse_args()
    mem_map = json.loads(args.mem_map)

    def usable(mid: str, nominal_gib: int) -> int:
        # Leave 256 MiB headroom below kernel MemTotal for snapshot variance
        raw = mem_map.get(mid, int(nominal_gib * G * 0.96))
        return ((raw - 256 * M) // (64 * M)) * (64 * M)

    ctrl_data = [
        dict(machine_id="control80", address="10.77.0.10", cpu_cores=4, memory_bytes=usable("control80", 12),
             cache_bytes=0, reserved_cpu=1, reserved_mem_bytes=1 * G, outside_mem_bytes=1 * G, fixed_roles=["control"]),
        dict(machine_id="data80", address="10.77.0.20", cpu_cores=8, memory_bytes=usable("data80", 28),
             cache_bytes=0, reserved_cpu=1, reserved_mem_bytes=1 * G, outside_mem_bytes=1 * G, fixed_roles=["data"]),
    ]

    if args.profile in {"a8-fixed", "a8-half", "a8-slow-anneal"}:
        slow_set = {"exec01", "exec03", "exec05", "exec08"}
        execs = []
        for idx in range(1, 9):
            mid = f"exec{idx:02d}"
            is_slow = (args.profile == "a8-slow-anneal") and (mid in slow_set)
            # 16 GiB VM has ~15.5 GiB MemTotal -> usable ~15.25 GiB.
            # Reserve 1792 MiB (>= 3*256 MiB overhead + 1024 MiB outside) so anneal can put up to 3 roles per VM!
            mem_b = usable(mid, 16)
            execs.append(dict(
                machine_id=mid, address=f"10.77.0.{50 + idx}", cpu_cores=7,
                cpu_score=0.5 if is_slow else 1.0,
                memory_bytes=mem_b, cache_bytes=2 * G,
                reserved_cpu=1, reserved_mem_bytes=1792 * M, outside_mem_bytes=1024 * M,
                fixed_roles=[],
            ))
        if args.profile == "a8-slow-anneal":
            build_and_render(args.out, "A8 slow (1,3,5,8 @ 50%) offline anneal", ctrl_data + execs, "anneal")
            return
        scale_div = 2 if args.profile == "a8-half" else 1
        # Fixed A8: 2x C6, 5x E6, 1x S6 (exact budget: compile 24G/2G, eval 65G/8G or 13G/VM to fit 15.25G safely, special 12G/2G)
        eval_caches = [1638 * M, 1638 * M, 1638 * M, 1639 * M, 1639 * M]
        allocs = {
            "exec01": [dict(role="compile", node_id="compile-80-a8-01", cpu_cores=6 // scale_div, memory_bytes=12 * G, slots=6 // scale_div, cache_bytes=1 * G)],
            "exec02": [dict(role="compile", node_id="compile-80-a8-02", cpu_cores=6 // scale_div, memory_bytes=12 * G, slots=6 // scale_div, cache_bytes=1 * G)],
            "exec08": [dict(role="special", node_id="special-80-a8-01", cpu_cores=6 // scale_div, memory_bytes=12 * G, slots=6 // scale_div, cache_bytes=2 * G)],
        }
        for i in range(5):
            mid = f"exec{i + 3:02d}"
            e_mem = min(13 * G, mem_map.get(mid, 15 * G) - 2304 * M)
            e_mem = (e_mem // (64 * M)) * (64 * M)
            allocs[mid] = [dict(role="eval", node_id=f"eval-80-a8-{i + 1:02d}", cpu_cores=6 // scale_div, memory_bytes=e_mem, slots=6 // scale_div, cache_bytes=eval_caches[i])]
        build_and_render(args.out, f"A8 {args.profile}", ctrl_data + execs, "fixed", fixed_allocs=allocs)
        return

    if args.profile in {"scale-X8", "scale-X16", "scale-X32", "scale-X56", "a4-fixed"}:
        # 4 execution VMs, each 32 GiB RAM (~31.1 GiB MemTotal)
        cfg_map = {
            "scale-X8":  (2, 1, 1),
            "scale-X16": (4, 1, 3),
            "scale-X32": (8, 1, 7),
            "scale-X56": (14, 2, 12),
            "a4-fixed":  (14, 2, 12),
        }
        vcpu, res_cpu, slots = cfg_map[args.profile]
        execs = [
            dict(machine_id=f"exec{idx:02d}", address=f"10.77.0.{50 + idx}", cpu_cores=vcpu, cpu_score=1.0,
                 memory_bytes=usable(f"exec{idx:02d}", 32), cache_bytes=4 * G,
                 reserved_cpu=res_cpu, reserved_mem_bytes=2 * G, outside_mem_bytes=1 * G, fixed_roles=[])
            for idx in range(1, 5)
        ]
        if args.profile == "a4-fixed":
            # A4: C12, E12, E12, E6+S6 (exact C12/E30/S6 = 48 slots!)
            allocs = {
                "exec01": [dict(role="compile", node_id="compile-80-a4-01", cpu_cores=12, memory_bytes=24 * G, slots=12, cache_bytes=2 * G)],
                "exec02": [dict(role="eval", node_id="eval-80-a4-01", cpu_cores=12, memory_bytes=26 * G, slots=12, cache_bytes=3277 * M)],
                "exec03": [dict(role="eval", node_id="eval-80-a4-02", cpu_cores=12, memory_bytes=26 * G, slots=12, cache_bytes=3277 * M)],
                "exec04": [
                    dict(role="eval", node_id="eval-80-a4-03", cpu_cores=6, memory_bytes=14 * G, slots=6, cache_bytes=1638 * M),
                    dict(role="special", node_id="special-80-a4-01", cpu_cores=6, memory_bytes=12 * G, slots=6, cache_bytes=2 * G),
                ],
            }
        else:
            # Permanent C, E, E, S with uniform total cache (2G C, 4G+4G E, 2G S)
            allocs = {
                "exec01": [dict(role="compile", node_id="compile-80-s-01", cpu_cores=slots, memory_bytes=24 * G, slots=slots, cache_bytes=2 * G)],
                "exec02": [dict(role="eval", node_id="eval-80-s-01", cpu_cores=slots, memory_bytes=26 * G, slots=slots, cache_bytes=4 * G)],
                "exec03": [dict(role="eval", node_id="eval-80-s-02", cpu_cores=slots, memory_bytes=26 * G, slots=slots, cache_bytes=4 * G)],
                "exec04": [dict(role="special", node_id="special-80-s-01", cpu_cores=slots, memory_bytes=12 * G, slots=slots, cache_bytes=2 * G)],
            }
        build_and_render(args.out, f"4-VM {args.profile}", ctrl_data + execs, "fixed", fixed_allocs=allocs)
        return

    if args.profile in {"h8-fixed", "h8-anneal", "h8-anneal-cal"}:
        # Mixed vCPU 8 VMs: 2x 14/16, 2x 8/16, 4x 3/16
        shapes = [(14, 16), (14, 16), (8, 16), (8, 16), (3, 16), (3, 16), (3, 16), (3, 16)]
        execs = []
        for idx, (vcpu, ram_g) in enumerate(shapes, 1):
            mid = f"exec{idx:02d}"
            execs.append(dict(
                machine_id=mid, address=f"10.77.0.{50 + idx}", cpu_cores=vcpu, cpu_score=1.0,
                memory_bytes=usable(mid, ram_g), cache_bytes=4 * G if vcpu == 14 else 2 * G,
                reserved_cpu=1, reserved_mem_bytes=1792 * M, outside_mem_bytes=1024 * M,
                fixed_roles=[],
            ))
        if args.profile == "h8-anneal":
            build_and_render(args.out, "H8 mixed vCPU (2x14,2x8,4x3) offline anneal", ctrl_data + execs, "anneal")
            return
        if args.profile == "h8-anneal-cal":
            build_and_render(
                args.out,
                "H8 mixed vCPU (2x14,2x8,4x3) empirical-calibrated offline anneal (eval=35ms, special=50ms)",
                ctrl_data + execs,
                "anneal",
                eval_cpu_ms=35.0,
                special_cpu_ms=50.0,
            )
            return
        # Fixed H8 baseline from server_experiment_80vcpu.md line 89: E13, E13, C5+E2, C5+E2, C2, S2, S2, S2
        allocs = {
            "exec01": [dict(role="eval", node_id="eval-80-h8-01", cpu_cores=13, memory_bytes=12 * G, slots=13, cache_bytes=3549 * M)],
            "exec02": [dict(role="eval", node_id="eval-80-h8-02", cpu_cores=13, memory_bytes=12 * G, slots=13, cache_bytes=3549 * M)],
            "exec03": [
                dict(role="compile", node_id="compile-80-h8-01", cpu_cores=5, memory_bytes=8 * G, slots=5, cache_bytes=853 * M),
                dict(role="eval", node_id="eval-80-h8-03", cpu_cores=2, memory_bytes=4 * G, slots=2, cache_bytes=547 * M),
            ],
            "exec04": [
                dict(role="compile", node_id="compile-80-h8-02", cpu_cores=5, memory_bytes=8 * G, slots=5, cache_bytes=853 * M),
                dict(role="eval", node_id="eval-80-h8-04", cpu_cores=2, memory_bytes=4 * G, slots=2, cache_bytes=547 * M),
            ],
            "exec05": [dict(role="compile", node_id="compile-80-h8-03", cpu_cores=2, memory_bytes=4 * G, slots=2, cache_bytes=342 * M)],
            "exec06": [dict(role="special", node_id="special-80-h8-01", cpu_cores=2, memory_bytes=4 * G, slots=2, cache_bytes=683 * M)],
            "exec07": [dict(role="special", node_id="special-80-h8-02", cpu_cores=2, memory_bytes=4 * G, slots=2, cache_bytes=683 * M)],
            "exec08": [dict(role="special", node_id="special-80-h8-03", cpu_cores=2, memory_bytes=4 * G, slots=2, cache_bytes=682 * M)],
        }
        build_and_render(args.out, "H8 mixed vCPU fixed baseline", ctrl_data + execs, "fixed", fixed_allocs=allocs)


if __name__ == "__main__":
    main()
