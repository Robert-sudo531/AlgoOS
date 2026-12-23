"""Build the fixed A2 runtime packages (exec01: C12+E12, exec02: E18+S6) and roster."""
import json
import subprocess
from pathlib import Path

from deploy.offline.prepare_role_control import prepare_control
from deploy.offline.prepare_role_runtime import write_runtime
from deploy.offline.render_role_config import json_bytes, render_bundle

repo = Path("/opt/algoos")
out = Path("/root/roles-a2")
out.mkdir()
planner = repo / "build/planning/algoos-plan"
M = 1 << 20
G = 1 << 30

machines = [
    dict(machine_id="control80", address="10.77.0.10", units=4, memory=12, fixed=["control"], cache_mib=0, res_cpu=1, res_mem_mib=1024),
    dict(machine_id="data80", address="10.77.0.20", units=8, memory=28, fixed=["data"], cache_mib=0, res_cpu=1, res_mem_mib=1024),
    dict(machine_id="exec01", address="10.77.0.51", units=28, memory=64, fixed=[], cache_mib=5325, res_cpu=4, res_mem_mib=11469),
    dict(machine_id="exec02", address="10.77.0.52", units=28, memory=64, fixed=[], cache_mib=6963, res_cpu=4, res_mem_mib=9011),
]
# Check sums:
# exec01 alloc: C12 (24 GiB = 24576 MiB, cache 2048 MiB) + E12 (29491 MiB, cache 3277 MiB) = 54067 MiB + 11469 MiB reserve = 65536 MiB (64 GiB)
# exec02 alloc: E18 (44237 MiB, cache 4915 MiB) + S6 (12288 MiB, cache 2048 MiB) = 56525 MiB + 9011 MiB reserve = 65536 MiB (64 GiB)
# Total across A2: C12=24 GiB/2 GiB, E30=72 GiB/8 GiB, S6=12 GiB/2 GiB (exact match to A1!).

model = json.loads((repo / "planning/examples/role_input_evaluation.json").read_bytes())
model["description"] = "A2 fixed role allocation (2x 28/64: C12+E12, E18+S6)."
for problem in model["problems"]:
    problem["expected_submissions"] = 1
model["machines"] = [
    dict(
        machine_id=m["machine_id"],
        cpu_cores=m["units"],
        cpu_score=1,
        memory_bytes=m["memory"] * G,
        cache_bytes=m["cache_mib"] * M,
        network={"bandwidth_mbps": 1000, "rtt_ms": 1},
        reserved_resources={"cpu_cores": m["res_cpu"], "memory_bytes": m["res_mem_mib"] * M},
        fixed_roles=m["fixed"],
        allowed_roles=[] if m["fixed"] else ["compile", "eval", "special"],
    )
    for m in machines
]
inp = out / "input.json"
inp.write_bytes(json_bytes(model))
candidate = json.loads(subprocess.check_output([str(planner), "roles-greedy", "--input", str(inp)]))
candidate["variant"] = "server80-fixed-a2"
for m in candidate["machines"]:
    if m["machine_id"] == "exec01":
        m["allocations"] = [
            dict(role="compile", node_id="compile-80-a2-01", cpu_cores=12, memory_bytes=24576 * M, slots=12, cache_bytes=2048 * M),
            dict(role="eval", node_id="eval-80-a2-01", cpu_cores=12, memory_bytes=29491 * M, slots=12, cache_bytes=3277 * M),
        ]
    elif m["machine_id"] == "exec02":
        m["allocations"] = [
            dict(role="eval", node_id="eval-80-a2-02", cpu_cores=18, memory_bytes=44237 * M, slots=18, cache_bytes=4915 * M),
            dict(role="special", node_id="special-80-a2-01", cpu_cores=6, memory_bytes=12288 * M, slots=6, cache_bytes=2048 * M),
        ]
plan = out / "plan.json"
plan.write_bytes(json_bytes(candidate))
p = json.loads(subprocess.check_output([str(planner), "evaluate", "--input", str(inp), "--plan", str(plan)]))
candidate["estimated_metrics"] = {k: p["estimated_metrics"][k] for k in ("estimated_makespan_ms", "estimated_download_bytes")}
plan.write_bytes(json_bytes(candidate))

inventory = out / "inventory.json"
inventory.write_bytes(json_bytes(dict(
    kind="role_machine_inventory", version=2, example_only=False,
    description="80 vCPU fixed A2 KVM topology",
    machines=[
        dict(machine_id=m["machine_id"], host=m["address"], cpu_cores=m["units"], memory_bytes=m["memory"] * G,
             cache_bytes=m["cache_mib"] * M, capacity_source="Pinned KVM domain XML")
        for m in machines
    ],
)))
runtime = out / "runtime.json"
runtime.write_bytes(json_bytes(dict(
    kind="role_runtime_policy", version=1, example_only=False,
    description="Fixed A2. Each instance gets 256 MiB service margin.",
    machines=[
        dict(
            machine_id=m["machine_id"],
            outside_instances_memory_bytes=2 * G if not m["fixed"] else G,
            instance_overhead_memory_bytes=256 << 20,
            staging_max_bytes_per_job=128 << 20,
            disk_reserve_bytes=4 * G,
            source="80 vCPU A2 reserved VM capacity",
        )
        for m in machines
    ],
)))
bundle = out / "preview"
pkg1 = out / "exec01"
pkg2 = out / "exec02"
render_bundle(inp, plan, inventory, planner, bundle)
write_runtime(bundle, runtime, planner, "exec01", pkg1)
write_runtime(bundle, runtime, planner, "exec02", pkg2)
prepare_control(bundle, [pkg1, pkg2], planner, "control-80", out / "control")
