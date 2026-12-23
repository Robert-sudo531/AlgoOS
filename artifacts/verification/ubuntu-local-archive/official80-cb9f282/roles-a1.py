"""Build the fixed A1 runtime package and roster with the release tools."""
import json
import subprocess
from pathlib import Path

from deploy.offline.prepare_role_control import prepare_control
from deploy.offline.prepare_role_runtime import write_runtime
from deploy.offline.render_role_config import json_bytes, render_bundle

repo = Path("/opt/algoos")
out = Path("/root/roles-a1")
out.mkdir()
planner = repo / "build/planning/algoos-plan"
G = 1 << 30
machines = [
    dict(machine_id="control80", address="10.77.0.10", units=4, memory=12, fixed=["control"]),
    dict(machine_id="data80", address="10.77.0.20", units=8, memory=28, fixed=["data"]),
    dict(machine_id="exec80", address="10.77.0.51", units=56, memory=128, fixed=[]),
]
model = json.loads((repo / "planning/examples/role_input_evaluation.json").read_bytes())
model["description"] = "A1 fixed role allocation. Example workload used only to validate deployable capacity."
for problem in model["problems"]:
    problem["expected_submissions"] = 1
model["machines"] = [
    dict(machine_id=m["machine_id"], cpu_cores=m["units"], cpu_score=1, memory_bytes=m["memory"]*G,
         cache_bytes=12*G if not m["fixed"] else 0, network={"bandwidth_mbps": 1000, "rtt_ms": 1},
         reserved_resources={"cpu_cores": 1 if m["fixed"] else 8, "memory_bytes": 20*G if not m["fixed"] else G},
         fixed_roles=m["fixed"], allowed_roles=[] if m["fixed"] else ["compile","eval","special"])
    for m in machines
]
inp=out/"input.json"
inp.write_bytes(json_bytes(model))
candidate=json.loads(subprocess.check_output([str(planner),"roles-greedy","--input",str(inp)]))
candidate["variant"]="server80-fixed-a1"
for m in candidate["machines"]:
    if m["machine_id"]=="exec80":
        m["allocations"]=[
            dict(role=role,node_id=f"{role}-80-a1",cpu_cores=slots,memory_bytes=mem*G,slots=slots,cache_bytes=cache*G)
            for role,slots,mem,cache in (("compile",12,24,2),("eval",30,72,8),("special",6,12,2))
        ]
plan=out/"plan.json"
plan.write_bytes(json_bytes(candidate))
p=json.loads(subprocess.check_output([str(planner),"evaluate","--input",str(inp),"--plan",str(plan)]))
candidate["estimated_metrics"]={k:p["estimated_metrics"][k] for k in ("estimated_makespan_ms","estimated_download_bytes")}
plan.write_bytes(json_bytes(candidate))
inventory=out/"inventory.json"
inventory.write_bytes(json_bytes(dict(kind="role_machine_inventory",version=2,example_only=False,
    description="80 vCPU fixed A1 KVM topology",machines=[
    dict(machine_id=m["machine_id"],host=m["address"],cpu_cores=m["units"],memory_bytes=m["memory"]*G,
         cache_bytes=0 if m["fixed"] else 12*G,capacity_source="Pinned KVM domain XML")
    for m in machines])))
runtime=out/"runtime.json"
runtime.write_bytes(json_bytes(dict(kind="role_runtime_policy",version=1,example_only=False,
    description="Fixed A1. Each instance gets 256 MiB service margin.",machines=[
    dict(machine_id=m["machine_id"],outside_instances_memory_bytes=4*G if not m["fixed"] else G,
         instance_overhead_memory_bytes=256<<20,staging_max_bytes_per_job=128<<20,
         disk_reserve_bytes=4*G,source="80 vCPU A1 reserved VM capacity")
    for m in machines])))
bundle=out/"preview"
pkg=out/"exec"
render_bundle(inp,plan,inventory,planner,bundle)
write_runtime(bundle,runtime,planner,"exec80",pkg)
prepare_control(bundle,[pkg],planner,"control-80",out/"control")
