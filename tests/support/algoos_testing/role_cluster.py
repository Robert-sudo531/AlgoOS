"""Disposable role deployment: real data services and user-systemd Worker/Agents."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from deploy.offline.prepare_role_control import prepare_control
from deploy.offline.prepare_role_runtime import write_runtime
from deploy.offline.render_role_config import json_bytes, render_bundle
from deploy.scripts.install_role_runtime import load_package

from .local_cluster import BUILD, ROOT, LocalCluster, _wait_until


class RoleCluster(LocalCluster):
    """Logical machine placement on one host; no claim of six-VM deployment."""

    def __init__(
        self, *, planner: Path, full_sandbox: bool = False, eval_slots_per_node: int | None = None, **kwargs: Any
    ) -> None:
        if eval_slots_per_node not in (None, 1, 2):
            raise ValueError("the paired scenario uses one or two slots per eval node")
        self.full_sandbox = full_sandbox
        self.eval_slots_per_node = eval_slots_per_node
        super().__init__(problems=("a_plus_b", "special_pair"), strategy="cache_aware", **kwargs)
        self.planner = planner.resolve(strict=True)
        self.unit_paths: list[Path] = []
        self.units: list[str] = []
        self.slices: list[str] = []
        self.roster_file: Path | None = None
        self.packages: list[Path] = []
        self.records: dict[str, dict] = {}
        self.nonce = uuid4().hex[:8]

    def ctl(self, *args, check=True):
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, check=check, timeout=45)

    def _check_prerequisites(self):
        super()._check_prerequisites()
        self.ctl("show", "--property=Version", "--value")
        self._prepare_roles()

    def _prepare_roles(self):
        input_data = json.loads((ROOT / "planning/examples/role_input_evaluation.json").read_text())
        input_data["description"] = "P4.3 isolated local role-flow input; not measured six-VM performance"
        for m in input_data["machines"]:
            if m["allowed_roles"]:
                m["reserved_resources"]["memory_bytes"] = 512 << 20
        original = self.root / "role_input.json"
        original.write_bytes(json_bytes(input_data))
        plan = self.root / "deployment_plan.json"
        candidate = json.loads(subprocess.check_output([str(self.planner), "roles-greedy", "--input", str(original)]))
        for m in candidate["machines"]:
            for a in m["allocations"]:
                a["node_id"] += "-" + self.nonce
                if a["role"] == "eval" and self.eval_slots_per_node is not None:
                    # Fixed memory in both arms for two 256 MiB fixture processes.
                    a["memory_bytes"] = 512 << 20
                    a["slots"] = self.eval_slots_per_node
        candidate["variant"] = "integration-greedy-identities"
        plan.write_bytes(json_bytes(candidate))
        prediction = json.loads(
            subprocess.check_output([str(self.planner), "evaluate", "--input", str(original), "--plan", str(plan)])
        )["estimated_metrics"]
        candidate["estimated_metrics"] = {
            k: prediction[k] for k in ("estimated_makespan_ms", "estimated_download_bytes")
        }
        plan.write_bytes(json_bytes(candidate))
        preview = self.root / "role_preview"
        render_bundle(original, plan, ROOT / "deploy/inventory/role_machines.example.json", self.planner, preview)
        policy = json.loads((ROOT / "deploy/inventory/role_runtime_policy.example.json").read_bytes())
        policy["description"] = "Explicit local-integration service headroom; not a production calibration"
        for p in policy["machines"]:
            if p["machine_id"].startswith("worker"):
                p["outside_instances_memory_bytes"] = 256 << 20
                p["instance_overhead_memory_bytes"] = 128 << 20
        policy_path = self.root / "runtime_policy.json"
        policy_path.write_bytes(json_bytes(policy))
        for m in candidate["machines"]:
            if not m["allocations"]:
                continue
            package = self.root / ("runtime_" + m["machine_id"])
            write_runtime(preview, policy_path, self.planner, m["machine_id"], package)
            self.packages.append(package)
            metadata, _ = load_package(package)
            self.records.update({i["node_id"]: i for i in metadata["instances"]})
        control = self.root / "control_config"
        prepare_control(preview, self.packages, self.planner, "control-p43-" + self.nonce, control)
        self.roster_file = control / "role_roster.json"
        self.extra_env |= {
            "ALGOOS_PLANNING_MODE": "roles",
            "ALGOOS_ROLE_MANIFEST": str(self.roster_file),
            "ALGOOS_CONTROL_NODE_ID": "control-p43-" + self.nonce,
            "ALGOOS_PLACEMENT_PLAN": "",
            "ALGOOS_FULL_SANDBOX": "1" if self.full_sandbox else "0",
        }
        self.compile_node_ids = tuple(n for n, r in self.records.items() if r["role"] == "compile")
        self.eval_node_ids = tuple(n for n, r in self.records.items() if r["role"] == "eval")
        self.special_node_ids = tuple(n for n, r in self.records.items() if r["role"] == "special")
        self.node_ids = self.compile_node_ids + self.eval_node_ids + self.special_node_ids

    def _start_workers(self):
        native = self.root / "native"
        native.mkdir()
        release = self.root / "release"
        (release / "build/cpp").mkdir(parents=True)
        for role in ("compile", "eval", "special"):
            (release / "build/cpp" / ("algoos-" + role)).symlink_to(BUILD / ("algoos-" + role))
        unit_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd/user"
        unit_dir.mkdir(parents=True, exist_ok=True)
        for package in self.packages:
            metadata, files = load_package(package)
            for item in metadata["instances"]:
                node, role = item["node_id"], item["role"]
                config = json.loads(files[f"etc/algoos/nodes/{node}.json"])
                cfg_path = self.root / (node + ".json")
                profile_path = self.root / (node + "-resources.json")
                profile_path.write_bytes(files[f"etc/algoos/resources/{node}.json"])
                config |= {
                    "native_socket": str(native / (node + ".sock")),
                    "work_root": str(self.root / "work" / node),
                    "cache_root": str(self.root / "cache" / node),
                    "resource_profile": str(profile_path),
                }
                cfg_path.write_bytes(json_bytes(config))
                self.node_configs[node] = cfg_path
                env_path = self.root / (node + ".env")
                values = self.env | {
                    "ALGOOS_ROOT": str(release),
                    "ALGOOS_WORKERS": str(item["slots"]),
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "ALGOOS_FULL_SANDBOX": "1" if self.full_sandbox else "0",
                }
                # Values originate from fixed test endpoints/paths and contain no newlines.
                env_path.write_text("".join(f'{k}="{v}"\n' for k, v in values.items()))
                env_path.chmod(0o600)
                names = [item["slice"], item["worker_service"], item["agent_service"]]
                for name in names:
                    text = files["etc/systemd/system/" + name].decode()
                    lines = []
                    for line in text.splitlines():
                        if line.startswith(("User=", "Group=", "EnvironmentFile=", "WorkingDirectory=")):
                            continue
                        if line == "[Service]":
                            lines += [line, f"WorkingDirectory={self.root}", f"EnvironmentFile={env_path}"]
                            continue
                        if line.startswith("ExecStartPre="):
                            line = (
                                f"ExecStartPre={sys.executable} {ROOT / 'deploy/scripts/run_role_worker.py'} "
                                f"--role {role} --node-id {node} --config {cfg_path} --wait-ready"
                            )
                        elif line.startswith("ExecStart="):
                            if name == item["worker_service"]:
                                line = (
                                    f"ExecStart={sys.executable} {ROOT / 'deploy/scripts/run_role_worker.py'} "
                                    f"--role {role} --node-id {node} --config {cfg_path}"
                                )
                            else:
                                line = f"ExecStart={sys.executable} -m algoos_cli.main {role}-agent --config {cfg_path}"
                        lines.append(line)
                    target = unit_dir / name
                    with target.open("x") as stream:
                        stream.write("\n".join(lines) + "\n")
                    self.unit_paths.append(target)
                self.units += [item["worker_service"], item["agent_service"]]
                self.slices.append(item["slice"])
        self.ctl("daemon-reload")
        for node in self.node_ids:
            self.ctl("start", self.records[node]["worker_service"])
            self._wait_socket(Path(json.loads(self.node_configs[node].read_text())["native_socket"]), node)

    def _start_agents(self):
        for node in self.node_ids:
            self.ctl("start", self.records[node]["agent_service"])

    def _wait_for_cluster(self):
        super()._wait_for_cluster()

        def admitted():
            rows = {n["node_id"]: n for n in self.list_nodes()}
            return all(
                n in rows and rows[n]["admitted"] and rows[n]["slots_total"] == self.records[n]["slots"]
                for n in self.node_ids
            )

        _wait_until(admitted, self.startup_timeout, "role admission for all execution nodes")

    def stop(self):
        for name in ("api", "control"):
            if name in self.processes:
                self.stop_process(name)
        if self.units:
            log = subprocess.run(
                ["journalctl", "--user", *[v for n in self.units for v in ("-u", n)], "--no-pager", "-n", "400"],
                capture_output=True,
                text=True,
                check=False,
            )
            (self.logs / "role-services.log").write_text(log.stdout + log.stderr)
            self.ctl("stop", *reversed(self.units), *self.slices, check=False)
            self.ctl("reset-failed", *self.units, check=False)
        for path in self.unit_paths:
            path.unlink(missing_ok=True)
        if self.unit_paths:
            self.ctl("daemon-reload", check=False)
        super().stop()
