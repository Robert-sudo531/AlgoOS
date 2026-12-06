"""P4.2 offline package check plus optional isolated user-systemd resource proof."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--worker-bin-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--live-user", action="store_true")
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT), str(ROOT / "nodes/workers/public/python"), str(ROOT / "nodes/data/python")]
    from algoos_nodes.resource_runtime import service_units, slice_name, slice_unit, worker_capabilities

    from deploy.offline.prepare_role_runtime import write_runtime
    from deploy.offline.render_role_config import json_bytes, render_bundle
    from deploy.scripts.install_role_runtime import load_package, stage_package

    args.output.mkdir(parents=True)
    planner = args.planner.resolve(strict=True)
    binaries = args.worker_bin_dir.resolve(strict=True)
    capabilities = {r: worker_capabilities(binaries / ("algoos-" + r), r) for r in ("compile", "eval", "special")}
    plan = args.output / "plan.json"
    original = ROOT / "planning/examples/role_input_evaluation.json"
    plan.write_bytes(
        subprocess.run([str(planner), "roles-greedy", "--input", str(original)], capture_output=True, check=True).stdout
    )
    preview = args.output / "preview"
    render_bundle(original, plan, ROOT / "deploy/inventory/role_machines.example.json", planner, preview)
    package = args.output / "runtime"
    write_runtime(preview, ROOT / "deploy/inventory/role_runtime_policy.example.json", planner, "worker-a", package)
    manifest, _ = load_package(package)
    receipt = stage_package(package, args.output / "staged_root")
    assert receipt["deployment_executed"] is False
    print("[通过] P4.1预览复核 -> 双实例运行包; 独立槽位、共享slice与服务内存分账一致", flush=True)
    live = {"status": "NOT_RUN"}
    if args.live_user:
        node = "eval-p42-" + uuid4().hex[:10]
        budget_name = slice_name(node)
        worker_name = f"algoos-eval-worker@{node}.service"
        agent_name = f"algoos-eval-agent@{node}.service"
        user_units = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd/user"
        user_units.mkdir(parents=True, exist_ok=True)
        created = []

        def ctl(*options, check=True):
            return subprocess.run(
                ["systemctl", "--user", *options], capture_output=True, text=True, check=check, timeout=30
            )

        with tempfile.TemporaryDirectory(prefix="algoos-p42-probe-") as temp:
            temp = Path(temp)
            release = temp / "release"
            (release / "build/cpp").mkdir(parents=True)
            (release / "build/cpp/algoos-eval").symlink_to(binaries / "algoos-eval")
            config = temp / "node.json"
            config.write_bytes(
                json_bytes(
                    {
                        "node_id": node,
                        "role": "eval",
                        "native_socket": str(temp / "worker.sock"),
                        "work_root": str(temp / "work"),
                        "cache_root": str(temp / "cache"),
                        "max_parallel": 2,
                        "cache_max_bytes": 8,
                    }
                )
            )
            result = temp / "result.json"
            environment = temp / "node.env"
            environment.write_text(
                f"ALGOOS_WORKERS=2\nALGOOS_ROOT={release}\nPYTHONDONTWRITEBYTECODE=1\n"
                f"PYTHONPATH={ROOT / 'nodes/workers/public/python'}:{ROOT / 'nodes/data/python'}\n"
            )
            units = service_units("eval", node)
            for name, text in list(units.items()):
                lines = []
                for line in text.splitlines():
                    if line.startswith(("User=", "Group=", "EnvironmentFile=", "WorkingDirectory=")):
                        continue
                    if line.startswith("ExecStart="):
                        if name == worker_name:
                            line = (
                                f"ExecStart={sys.executable} {ROOT / 'deploy/scripts/run_role_worker.py'} "
                                f"--role eval --node-id {node} --config {config}"
                            )
                        else:
                            line = (
                                f"ExecStart={sys.executable} {ROOT / 'tests/scenarios/role_runtime_probe_agent.py'} "
                                f"--config {config} --output {result}"
                            )
                    if line.startswith("ExecStartPre="):
                        line = (
                            f"ExecStartPre={sys.executable} {ROOT / 'deploy/scripts/run_role_worker.py'} "
                            f"--role eval --node-id {node} --config {config} --wait-ready"
                        )
                    lines.append(line)
                    if line == "[Service]":
                        lines += [f"WorkingDirectory={temp}", f"EnvironmentFile={environment}", "OOMPolicy=continue"]
                units[name] = "\n".join(lines) + "\n"
            units[budget_name] = slice_unit(node, 0.5, 384 << 20)
            unit_evidence = args.output / "probe_units"
            unit_evidence.mkdir()
            try:
                for name, text in units.items():
                    path = user_units / name
                    with path.open("x") as stream:
                        stream.write(text)
                    created.append(path)
                    (unit_evidence / name).write_text(text)
                ctl("daemon-reload")
                ctl("start", worker_name)
                ctl("start", agent_name)
                deadline = time.monotonic() + 60
                while not result.exists():
                    if time.monotonic() >= deadline:
                        raise RuntimeError("private systemd resource probe did not finish")
                    time.sleep(0.2)
                live = json.loads(result.read_text())
                assert live["status"] == "PASSED"
                membership = {
                    name: ctl("show", name, "--property=ControlGroup", "--value").stdout.strip()
                    for name in (worker_name, agent_name)
                }
                assert all(Path(path).parent.name == budget_name for path in membership.values())
                live["service_memberships"] = membership
                live["scope"] = "private user slice; real eval Worker, probe Agent and child memory workload"
                print("[通过] 真实systemd/cgroup: 共享0.5核/384MiB; 子进程触发OOM限制, Worker仍可ping", flush=True)
            finally:
                log = subprocess.run(
                    ["journalctl", "--user", "-u", worker_name, "-u", agent_name, "--no-pager", "-n", "160"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                (args.output / "probe_journal.txt").write_text(log.stdout + log.stderr)
                ctl("stop", agent_name, worker_name, budget_name, check=False)
                ctl("reset-failed", agent_name, worker_name, check=False)
                for path in created:
                    path.unlink(missing_ok=True)
                ctl("daemon-reload", check=False)
    (args.output / "live_resources.json").write_bytes(json_bytes(live))
    proof = {
        "scope": "P4.2 runtime packaging/cache/shared resource enforcement",
        "status": "PASSED",
        "executed_by": args.actor,
        "native_worker_capabilities": capabilities,
        "prepared_instances": len(manifest["instances"]),
        "staged_receipt": receipt,
        "live_probe": live,
        "business_deployment_executed": False,
        "not_run": ["P4.3 control integration and AC/CE/special business flow", "P5 recovery/performance matrix"],
    }
    (args.output / "manifest.json").write_bytes(json_bytes(proof))
    print("P4.2运行包与资源验证通过; 业务集群及control保持原状", flush=True)


if __name__ == "__main__":
    main()
