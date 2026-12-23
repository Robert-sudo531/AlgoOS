"""Disposable infrastructure whose execution instances are created only by R2."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx

from .local_cluster import BUILD, ROOT, LocalCluster, _wait_until


class AutomaticCluster(LocalCluster):
    def __init__(self, *, planner, **kwargs):
        super().__init__(problems=("a_plus_b", "special_pair"), strategy="cache_aware", **kwargs)
        self.planner = Path(planner)
        self.nonce = uuid4().hex[:8]
        self.rootfs = self.root / "managed"
        self.control_unit = "algoos-r2-" + self.nonce + "-control.service"
        self.api_unit = "algoos-r2-" + self.nonce + "-api.service"
        self.unit_paths = []
        self.compile_node_ids = self.eval_node_ids = self.special_node_ids = self.node_ids = ()

    def ctl(self, *args, check=True):
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, check=check, timeout=60)

    def _start_workers(self):
        # Native processes are intentionally absent until automatic deployment runs.
        release = self.root / "release"
        (release / "build/cpp").mkdir(parents=True)
        for role in ("compile", "eval", "special"):
            (release / "build/cpp" / ("algoos-" + role)).symlink_to(BUILD / ("algoos-" + role))

    def _start_agents(self):
        pass

    def _start_control_and_api(self):
        self.rootfs.mkdir()
        env_file = self.rootfs / "etc/algoos/algoos.env"
        env_file.parent.mkdir(parents=True)
        self.env.update(
            ALGOOS_PLANNING_MODE="dynamic",
            ALGOOS_SCHEDULING_STRATEGY="cache_aware",
            ALGOOS_PLACEMENT_PLAN="",
            ALGOOS_ROLE_MANIFEST="",
            ALGOOS_FULL_SANDBOX="0",
            ALGOOS_CONTROL_NODE_ID="control-r2-" + self.nonce,
            ALGOOS_DEPLOYMENT_PAUSE_FILE=str(self.rootfs / "var/lib/algoos/auto-deployment/pause.json"),
            ALGOOS_SUBMIT_RATE_LIMIT="0",
        )
        env_file.write_text("".join(f'{k}="{v}"\n' for k, v in self.env.items()))
        env_file.chmod(0o600)
        unit_root = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd/user"
        unit_root.mkdir(parents=True, exist_ok=True)
        for unit, command in [
            (self.control_unit, [sys.executable, "-m", "algoos_cli.main", "control"]),
            (
                self.api_unit,
                [sys.executable, "-m", "algoos_cli.main", "api", "--host", "127.0.0.1", "--port", str(self.api_port)],
            ),
        ]:
            text = (
                f"[Unit]\nDescription=AlgoOS isolated R2 base {unit}\n\n[Service]\nType=simple\n"
                f"WorkingDirectory={ROOT}\nEnvironmentFile={env_file}\n"
                f"EnvironmentFile=-{self.rootfs}/etc/algoos/control-mode.env\n"
                f"ExecStart={shlex.join(command)}\nKillMode=control-group\nRestart=no\n"
            )
            path = unit_root / unit
            with path.open("x") as stream:
                stream.write(text)
            self.unit_paths.append(path)
        self.ctl("daemon-reload")
        self.ctl("start", self.control_unit, self.api_unit)
        self._client = httpx.Client(
            base_url=f"http://127.0.0.1:{self.api_port}",
            headers={"Authorization": "Bearer " + self.api_token},
            timeout=10,
            trust_env=False,
        )
        _wait_until(lambda: self.client.get("/healthz").status_code == 200, self.startup_timeout, "R2 base API")
        config = {
            "kind": "role_automatic_deployment",
            "version": 1,
            "example_only": False,
            "cluster_id": "r2-" + self.nonce,
            "node_suffix": "r2-" + self.nonce,
            "control_machine_id": "local-host",
            "control_node_id": "control-r2-" + self.nonce,
            "drain_timeout_s": 45,
            "readiness_timeout_s": 45,
            "targets": [
                {
                    "machine_id": "local-host",
                    "host": "localhost",
                    "transport": "local",
                    "mode": "isolated_user",
                    "trusted_fixtures": True,
                    "root": str(self.rootfs),
                    "app_root": str(ROOT),
                    "runtime_root": str(self.root / "release"),
                    "python": sys.executable,
                    "shared_env_file": str(env_file),
                    "api_url": f"http://127.0.0.1:{self.api_port}",
                    "api_unit": self.api_unit,
                    "control_unit": self.control_unit,
                    "runtime": {
                        "outside_instances_memory_bytes": 256 << 20,
                        "instance_overhead_memory_bytes": 128 << 20,
                        "staging_max_bytes_per_job": 64 << 20,
                        "disk_reserve_bytes": 64 << 20,
                    },
                }
            ],
        }
        self.deployment_config = self.root / "deployment.json"
        self.deployment_config.write_text(json.dumps(config, indent=2))
        self.input_path = self.root / "planning_input.json"
        source = json.loads((ROOT / "planning/examples/role_input_evaluation.json").read_text())
        source["description"] = "R2 local isolated functional rollout; no cross-machine performance claim"
        source["machines"] = [
            {
                "machine_id": "local-host",
                "cpu_cores": 4,
                "cpu_score": 1,
                "memory_bytes": 4 << 30,
                "cache_bytes": 16 << 20,
                "network": {"bandwidth_mbps": 100, "rtt_ms": 1},
                "reserved_resources": {"cpu_cores": 1, "memory_bytes": 1 << 30},
                "fixed_roles": ["control", "data"],
                "allowed_roles": ["compile", "eval", "special"],
            }
        ]
        for problem in source["problems"]:
            problem["expected_submissions"] = 2
        self.input_path.write_text(json.dumps(source, ensure_ascii=False, indent=2))

    def _wait_for_cluster(self):
        pass

    def owned_units(self):
        units = {self.control_unit, self.api_unit}
        state = self.rootfs / "var/lib/algoos/auto-deployment"
        for path in state.glob("transactions/*/desired.json"):
            units.update(json.loads(path.read_text())["units"])
        return units

    def refresh_nodes(self):
        state = json.loads((self.rootfs / "var/lib/algoos/auto-deployment/current.json").read_text())
        nodes = state["nodes"]
        for role in ("compile", "eval", "special"):
            setattr(self, role + "_node_ids", tuple(n["node_id"] for n in nodes if n["role"] == role))
        self.node_ids = self.compile_node_ids + self.eval_node_ids + self.special_node_ids
        return state

    def stop(self):
        units = self.owned_units()
        if units:
            log = subprocess.run(
                ["journalctl", "--user", *[v for u in units for v in ("-u", u)], "--no-pager", "-n", "500"],
                capture_output=True,
                text=True,
                check=False,
            )
            (self.logs / "automatic-services.log").write_text(log.stdout + log.stderr)
            self.ctl("stop", *units, check=False)
            self.ctl("reset-failed", *units, check=False)
        unit_root = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd/user"
        for unit in units:
            (unit_root / unit).unlink(missing_ok=True)
        self.ctl("daemon-reload", check=False)
        super().stop()
