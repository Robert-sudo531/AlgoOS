"""Target-side transactional role configuration manager (JSON RPC over local exec or SSH)."""

from __future__ import annotations

import base64
import copy
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

# Offline releases carry deploy/scripts beside the installed project wheel.
APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))
sys.path[:0] = [
    str(APP / p)
    for p in (
        "nodes/workers/public/python",
        "nodes/control/python",
        "nodes/data/python",
        "nodes/workers/compile/agent",
        "nodes/workers/eval/agent",
        "nodes/workers/special/agent",
    )
]

from algoos_nodes.native_client import NativeClient  # noqa: E402
from algoos_nodes.resource_runtime import worker_capabilities  # noqa: E402

from deploy.scripts.install_role_runtime import load_package  # noqa: E402


def require(value, message):
    if not value:
        raise RuntimeError(message)


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def sha(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def atomic(path, raw, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink(), "refusing a symlink target")
    pending = path.with_name(path.name + ".auto-pending")
    require(not pending.is_symlink(), "refusing a pending symlink")
    with pending.open("wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    pending.chmod(mode)
    pending.replace(path)


def document(path, value):
    atomic(path, encoded(value))


def read(path, default=None):
    require(not path.is_symlink(), "metadata file is a symlink")
    return json.loads(path.read_text()) if path.is_file() else copy.deepcopy(default)


def capacity():
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, value = line.partition(":")
        if key in {"MemTotal", "MemAvailable"}:
            memory[key] = int(value.split()[0]) * 1024
    return {
        "cpu_cores": os.cpu_count() or 1,
        "memory_bytes": memory["MemTotal"],
        "available_memory_bytes": memory["MemAvailable"],
        "hostname": socket.gethostname(),
        "physical_instance_sha256": sha(Path("/proc/sys/kernel/random/boot_id").read_bytes()),
    }


def environment(path):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        key, separator, raw = line.partition("=")
        require(separator and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key), "invalid shared environment entry")
        words = shlex.split(raw, comments=False)
        require(len(words) <= 1, "quote spaces in shared environment values")
        values[key] = words[0] if words else ""
    return values


class Target:
    def __init__(self, config):
        self.cfg = config
        self.user = config["mode"] == "isolated_user"
        self.root = Path(config["root"])
        require(self.root.is_absolute() and ".." not in self.root.parts, "invalid root")
        require(
            (self.user and str(self.root).startswith("/tmp/") and self.root != Path("/tmp"))
            or (not self.user and self.root == Path("/") and os.geteuid() == 0),
            "target authority/root mismatch",
        )
        require(not any(p.is_symlink() for p in (self.root, *self.root.parents)), "root contains a symlink")
        self.state = self.root / "var/lib/algoos/auto-deployment"
        self.pause = self.state / "pause.json"
        require(
            not any(p.is_symlink() for p in (self.state, *self.state.parents)), "state directory contains a symlink"
        )
        self.unit_root = (
            Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd/user"
            if self.user
            else Path("/etc/systemd/system")
        )

    def ctl(self, *words, check=True):
        return subprocess.run(
            ["systemctl", *(["--user"] if self.user else []), *words],
            capture_output=True,
            text=True,
            check=check,
            timeout=self.cfg.get("service_timeout_s", 45),
        )

    def current(self):
        return read(
            self.state / "current.json",
            {"cluster_id": self.cfg["cluster_id"], "signature": None, "nodes": [], "units": [], "file_sha256": {}},
        )

    def status(self):
        current = self.current()
        require(current["cluster_id"] == self.cfg["cluster_id"], "target belongs to another deployment cluster")
        pending = read(self.state / "transaction.json")
        return {
            "current": current,
            "transaction": pending,
            "decision": read(self.state / "decision.json"),
            "ingress_paused": self.pause.exists(),
        }

    @contextmanager
    def mutex(self):
        self.state.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not self.user and self.cfg["control"]:
            import grp

            # The API checks whether pause.json exists even before a rollout starts.
            os.chown(self.state, 0, grp.getgrnam("algoos").gr_gid)
            self.state.chmod(0o710)
        else:
            self.state.chmod(0o750)
        fd = os.open(self.state / ".manager.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def path(self, logical):
        if logical.startswith("unit:"):
            name = logical[5:]
            require(re.fullmatch(r"algoos[-_][A-Za-z0-9_@.-]+\.(service|slice)", name), "invalid unit path")
            path = self.unit_root / name
        else:
            relative = PurePosixPath(logical)
            require(not relative.is_absolute() and ".." not in relative.parts, "invalid relative path")
            require(
                logical in {"etc/algoos/role_roster.json", "etc/algoos/control-mode.env"}
                or re.fullmatch(r"etc/algoos/(nodes|resources|instances)/[A-Za-z0-9_-]+\.(json|env)", logical),
                "file outside role configuration scope",
            )
            path = self.root / logical
        require(not any(p.is_symlink() for p in (path, *path.parents)), "managed path contains a symlink")
        return path

    def unit_state(self, name):
        result = self.ctl("show", name, "--property=LoadState,ActiveState,UnitFileState,ControlGroup", check=False)
        value = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        missing = any(s in result.stderr.lower() for s in ("not found", "could not be found", "not loaded"))
        require(
            result.returncode == 0 or value.get("LoadState") == "not-found" or missing,
            "cannot inspect systemd unit: " + result.stderr[-500:],
        )
        return value or {"LoadState": "not-found", "ActiveState": "inactive", "UnitFileState": ""}

    def probe(self):
        info = capacity()
        info["mode"] = self.cfg["mode"]
        require(
            {"cpu", "memory", "pids"} <= set(Path("/sys/fs/cgroup/cgroup.controllers").read_text().split()),
            "cgroup v2 CPU/memory/pids support is required",
        )
        if not self.user:
            import grp
            import pwd

            grp.getgrnam("algoos")
            pwd.getpwnam("algoos")
        release = {}
        for name in ("algoos_nodes", "algoos_control", "algoos_api", "algoos_compile", "algoos_eval", "algoos_special"):
            spec = importlib.util.find_spec(name)
            if spec and spec.submodule_search_locations:
                for file in sorted(Path(next(iter(spec.submodule_search_locations))).glob("*.py")):
                    release[name + "/" + file.name] = sha(file.read_bytes())
        worker_root = Path(self.cfg["runtime_root"]) / "build/cpp"
        info["worker_capabilities"] = {}
        for role in ("compile", "eval", "special"):
            binary = worker_root / ("algoos-" + role)
            if binary.is_file():
                info["worker_capabilities"][role] = worker_capabilities(binary, role)
                release["worker/" + role] = sha(binary.read_bytes())
        require(
            (Path(self.cfg["app_root"]) / "deploy/scripts/run_role_worker.py").is_file(),
            "updated offline release required",
        )
        release["run_role_worker"] = sha(
            (Path(self.cfg["app_root"]) / "deploy/scripts/run_role_worker.py").read_bytes()
        )
        info["release_sha256"] = sha(encoded(release))
        require(Path(self.cfg["shared_env_file"]).is_file(), "shared service endpoints/credentials are not installed")
        env = environment(Path(self.cfg["shared_env_file"]))
        if self.user:
            require(
                self.cfg.get("trusted_fixtures") is True and env.get("ALGOOS_FULL_SANDBOX") == "0",
                "isolated mode requires explicit trusted fixtures",
            )
        info["namespace_and_seccomp"] = env.get("ALGOOS_FULL_SANDBOX", "1") != "0"
        for key, relative in (("cache_disk_free", "var/cache/algoos"), ("work_disk_free", "var/lib/algoos")):
            parent = self.root / relative
            while not parent.exists():
                parent = parent.parent
            info[key] = shutil.disk_usage(parent).free
        return info

    def api(self, path, *, method="GET", body=None):
        import httpx

        env = environment(Path(self.cfg["shared_env_file"]))
        headers = {"Authorization": "Bearer " + env.get("ALGOOS_API_TOKEN", "")}
        result = httpx.request(
            method, self.cfg["api_url"] + path, json=body, headers=headers, timeout=5, trust_env=False
        )
        try:
            return result.status_code, result.json()
        except ValueError as error:
            raise RuntimeError(f"{method} {path} returned HTTP {result.status_code} without JSON") from error

    def render(self, payload, folder):
        files = {}
        nodes = []
        units = []
        package = payload.get("package")
        if package:
            temp = folder / "package"
            document(temp / "manifest.json", package["manifest"])
            for name, text in package["files"].items():
                relative = PurePosixPath(name)
                require(not relative.is_absolute() and ".." not in relative.parts, "unsafe package file")
                atomic(temp / "root" / name, text.encode(), package["manifest"]["file_modes"][name])
            metadata, validated = load_package(temp)
            require(metadata["machine_id"] == self.cfg["machine_id"], "package machine mismatch")
            require(
                self.user or (not metadata["example_only"] and metadata["activation_ready"]), "example package rejected"
            )
            for item in metadata["instances"]:
                node, role = item["node_id"], item["role"]
                require(node.endswith("-" + self.cfg["namespace"]), "node is outside configured namespace")
                nodes.append(item)
                units += [item["worker_service"], item["agent_service"], item["slice"]]
            for name, raw in validated.items():
                if name.startswith("etc/systemd/system/"):
                    unit = Path(name).name
                    text = raw.decode()
                    if unit.endswith(".service"):
                        item = next(n for n in nodes if unit in {n["worker_service"], n["agent_service"]})
                        role, node = item["role"], item["node_id"]
                        config = self.root / f"etc/algoos/nodes/{node}.json"
                        lines = []
                        for line in text.splitlines():
                            if self.user and line.startswith(("User=", "Group=")):
                                continue
                            if line.startswith("WorkingDirectory="):
                                line = "WorkingDirectory=" + str(Path(self.cfg["app_root"]))
                            elif line.startswith("EnvironmentFile="):
                                line = "EnvironmentFile=" + (
                                    self.cfg["shared_env_file"]
                                    if "algoos.env" in line
                                    else str(self.root / f"etc/algoos/instances/{node}.env")
                                )
                            elif line.startswith(("ExecStart=", "ExecStartPre=")):
                                prefix = line.split("=", 1)[0] + "="
                                if prefix == "ExecStartPre=" or unit == item["worker_service"]:
                                    command = [
                                        self.cfg["python"],
                                        str(Path(self.cfg["app_root"]) / "deploy/scripts/run_role_worker.py"),
                                        "--role",
                                        role,
                                        "--node-id",
                                        node,
                                        "--config",
                                        str(config),
                                    ]
                                    if prefix == "ExecStartPre=":
                                        command += ["--wait-ready"]
                                else:
                                    command = [
                                        self.cfg["python"],
                                        "-m",
                                        "algoos_cli.main",
                                        role + "-agent",
                                        "--config",
                                        str(config),
                                    ]
                                line = prefix + shlex.join(command)
                            lines.append(line)
                        text = "\n".join(lines) + "\n"
                    files["unit:" + unit] = {"text": text, "mode": 0o644}
                elif name.startswith("etc/algoos/nodes/"):
                    value = json.loads(raw)
                    for key in ("native_socket", "work_root", "cache_root", "resource_profile"):
                        value[key] = str(self.root / value[key].lstrip("/"))
                    files[name] = {"text": encoded(value).decode(), "mode": 0o640}
                elif name.startswith("etc/algoos/instances/"):
                    files[name] = {
                        "text": raw.decode()
                        + (
                            "ALGOOS_SCHEDULING_STRATEGY=cache_aware\nALGOOS_PLANNING_MODE=dynamic\n"
                            'ALGOOS_PLACEMENT_PLAN=\nALGOOS_ROLE_MANIFEST=\nALGOOS_ROOT="'
                        )
                        + self.cfg["runtime_root"]
                        + '"\nPYTHONDONTWRITEBYTECODE=1\n',
                        "mode": 0o640,
                    }
                else:
                    files[name] = {"text": raw.decode(), "mode": 0o640}
        if self.cfg["control"]:
            from algoos_control.role_binding import RoleRoster

            roster = payload.get("roster")
            require(isinstance(roster, dict), "control roster is required")
            path = folder / "checked_roster.json"
            document(path, roster)
            checked = RoleRoster.read(path)
            require(checked.control_node_id == self.cfg["control_node_id"], "control identity mismatch")
            require(self.user or not roster.get("example_only"), "example control roster rejected")
            files["etc/algoos/role_roster.json"] = {"text": encoded(roster).decode(), "mode": 0o640}
            mode = (
                "ALGOOS_PLANNING_MODE=roles\nALGOOS_SCHEDULING_STRATEGY=cache_aware\nALGOOS_PLACEMENT_PLAN=\n"
                f"ALGOOS_ROLE_MANIFEST={self.root / 'etc/algoos/role_roster.json'}\n"
                f"ALGOOS_CONTROL_NODE_ID={self.cfg['control_node_id']}\n"
            )
            files["etc/algoos/control-mode.env"] = {"text": mode, "mode": 0o640}
        for name in files:
            self.path(name)
        return {
            "files": files,
            "nodes": nodes,
            "units": units,
            "signature": payload["signature"],
            "release_sha256": payload["release_sha256"],
        }

    def snapshot(self, desired):
        current = self.current()
        files = {}
        for name in set(current["file_sha256"]) | set(desired["files"]):
            path = self.path(name)
            require(not path.exists() or path.is_file(), "managed target is not a file")
            files[name] = (
                None
                if not path.exists()
                else {
                    "content": base64.b64encode(path.read_bytes()).decode(),
                    "mode": stat.S_IMODE(path.stat().st_mode),
                    "uid": path.stat().st_uid,
                    "gid": path.stat().st_gid,
                }
            )
        adopted = [
            f"algoos-{role}-{kind}@{node}.service"
            for node in self.cfg.get("adopt_node_ids", [])
            for role in ("compile", "eval", "special")
            if node.startswith(role + "-")
            for kind in ("agent", "worker")
        ]
        units = set(current["units"]) | set(desired["units"]) | set(adopted)
        if self.cfg["control"]:
            units |= {self.cfg["control_unit"], self.cfg["api_unit"]}
        return {"current": current, "files": files, "units": {name: self.unit_state(name) for name in units}}

    def begin(self, payload):
        tx = payload["transaction_id"]
        require(re.fullmatch(r"[a-f0-9]{32}", tx), "invalid transaction identity")
        current = self.current()
        require(current["cluster_id"] == self.cfg["cluster_id"], "target already managed by another cluster")
        require(
            not (self.state / "transaction.json").exists(), "unfinished transaction requires automatic recovery first"
        )
        folder = self.state / "transactions" / tx
        require(not folder.exists(), "transaction identity already used")
        folder.mkdir(parents=True, mode=0o700)
        desired = self.render(payload, folder)
        probe = self.probe()
        require(probe["release_sha256"] == desired["release_sha256"], "release changed since planning probe")
        metadata = (payload.get("package") or {}).get("manifest")
        if metadata:
            require(
                metadata["host_required_cpu_cores"] <= probe["cpu_cores"]
                and metadata["host_required_memory_bytes"] <= probe["memory_bytes"],
                "target capacity is too small",
            )
            require(
                metadata["persistent_cache_bytes"] + metadata["staging_bytes"] + metadata["disk_reserve_bytes"]
                <= min(probe["cache_disk_free"], probe["work_disk_free"]),
                "insufficient disk headroom",
            )
        for name, expected in current["file_sha256"].items():
            path = self.path(name)
            require(
                path.is_file() and sha(path.read_bytes()) == expected,
                "managed files changed outside deployment; cannot silently overwrite them",
            )
        if not self.user:
            active = self.ctl(
                "list-units",
                "--state=active",
                "--no-legend",
                "--plain",
                "algoos-*-agent@*.service",
                "algoos-*-worker@*.service",
            ).stdout
            allowed = set(current["units"]) | set(desired["units"])
            for node in self.cfg.get("adopt_node_ids", []):
                role = node.split("-", 1)[0]
                allowed |= {f"algoos-{role}-{kind}@{node}.service" for kind in ("agent", "worker")}
            require(
                all(line.split()[0] in allowed for line in active.splitlines() if line.split()),
                "active instances are outside the configured adoption scope",
            )
        if self.cfg["control"]:
            status, health = self.api("/healthz")
            require(
                status == 200
                and health.get("deployment_pause_supported")
                and type(health.get("submission_inflight")) is int,
                "install API submission-gate and in-flight counter support first",
            )
            require(not self.pause.exists(), "an existing ingress pause is not owned by this rollout")
        before = self.snapshot(desired)
        document(folder / "before.json", before)
        document(folder / "desired.json", desired)
        transaction = {
            "transaction_id": tx,
            "phase": "prepared",
            "signature": desired["signature"],
            "participants": payload.get("participants", []),
            "started_at": time.time(),
        }
        document(self.state / "transaction.json", transaction)
        return transaction

    def transaction(self, tx):
        record = read(self.state / "transaction.json")
        require(record and record["transaction_id"] == tx, "stale transaction owner")
        folder = self.state / "transactions" / tx
        return record, folder, read(folder / "before.json"), read(folder / "desired.json")

    def phase(self, record, phase):
        record["phase"] = phase
        record["updated_at"] = time.time()
        document(self.state / "transaction.json", record)

    def quiesce(self, payload):
        require(self.cfg["control"], "quiesce belongs to control target")
        record, _folder, _before, _desired = self.transaction(payload["transaction_id"])
        document(self.pause, {"transaction_id": record["transaction_id"], "reason": "automatic role deployment"})
        self.phase(record, "ingress_paused")
        code, _check = self.api("/api/v1/submissions", method="POST", body={})
        require(code == 503, "API does not observe its configured submission-pause file")
        import psycopg

        env = environment(Path(self.cfg["shared_env_file"]))
        require(env.get("ALGOOS_DB_DSN"), "shared database endpoint is required for draining")
        deadline = time.monotonic() + payload["timeout_s"]
        started = time.monotonic()
        samples = []
        while True:
            with psycopg.connect(env["ALGOOS_DB_DSN"], connect_timeout=5) as connection:
                jobs = connection.execute(
                    "SELECT count(*) FROM submissions WHERE status NOT IN ('FINAL','CE','CANCELLED')"
                ).fetchone()[0]
                cases = connection.execute(
                    "SELECT count(*) FROM submission_cases WHERE state NOT IN ('DONE','CANCELLED')"
                ).fetchone()[0]
                unpublished = connection.execute("SELECT count(*) FROM outbox WHERE published_at IS NULL").fetchone()[0]
                busy = connection.execute(
                    "SELECT count(*) FROM eval_nodes WHERE role<>'control' AND slots_used>0 "
                    "AND status='ALIVE' AND last_heartbeat>now()-interval '8 seconds'"
                ).fetchone()[0]
            api_code, api_health = self.api("/healthz")
            require(
                api_code == 200 and type(api_health.get("submission_inflight")) is int, "API drain counter unavailable"
            )
            samples.append(
                {
                    "jobs": jobs,
                    "cases": cases,
                    "unpublished": unpublished,
                    "busy_nodes": busy,
                    "inflight_submissions": api_health["submission_inflight"],
                }
            )
            if not any(samples[-1].values()):
                break
            require(time.monotonic() < deadline, "accepted tasks did not drain; old deployment will be restored")
            time.sleep(0.2)
        self.phase(record, "drained")
        return {"elapsed_seconds": time.monotonic() - started, "samples": samples}

    def stop(self, payload):
        record, _folder, before, _desired = self.transaction(payload["transaction_id"])
        self.phase(record, "stopping")
        if self.cfg["control"]:
            self.ctl("stop", self.cfg["control_unit"], self.cfg["api_unit"])
        services = [n for n in before["units"] if "agent@" in n or "worker@" in n]
        services = [
            n
            for n in services
            if before["units"][n].get("ActiveState") in {"active", "activating", "deactivating", "reloading"}
        ]
        if services:
            self.ctl("stop", *sorted(services, key=lambda n: "worker@" in n))
        self.phase(record, "stopped")
        return {"stopped": services}

    def apply(self, payload):
        record, _folder, before, desired = self.transaction(payload["transaction_id"])
        require(record["phase"] == "stopped", "stop the owned services before applying files")
        for name, prior in before["files"].items():
            path = self.path(name)
            require(
                (prior is None and not path.exists())
                or (prior is not None and path.is_file() and path.read_bytes() == base64.b64decode(prior["content"])),
                "configuration changed after snapshot",
            )
        self.phase(record, "applying")
        if not self.user:
            import grp
            import pwd

            gid = grp.getgrnam("algoos").gr_gid
            shared = self.root / "run/algoos"
            shared.mkdir(parents=True, exist_ok=True)
            shared.chmod(0o775)
            os.chown(shared, 0, gid)
        else:
            (self.root / "run/algoos").mkdir(parents=True, exist_ok=True)
        for name in before["files"]:
            if name not in desired["files"]:
                self.path(name).unlink(missing_ok=True)
        for name, file in desired["files"].items():
            path = self.path(name)
            atomic(path, file["text"].encode(), file["mode"])
            if not self.user and name.startswith("etc/algoos/"):
                os.chown(path, 0, gid)
        for item in desired["nodes"]:
            for base in (
                self.root / f"var/lib/algoos/{item['role']}/{item['node_id']}",
                self.root / f"var/cache/algoos/{item['node_id']}",
            ):
                base.mkdir(parents=True, exist_ok=True)
                if not self.user:
                    uid = pwd.getpwnam("algoos").pw_uid if item["role"] == "compile" else 0
                    os.chown(base, uid, gid if uid else 0)
        self.ctl("daemon-reload")
        self.phase(record, "files_applied")
        return {"written": len(desired["files"])}

    def start(self, payload):
        record, _folder, _before, desired = self.transaction(payload["transaction_id"])
        require(record["phase"] == "files_applied", "configuration not applied")
        self.phase(record, "starting")
        for node in desired["nodes"]:
            for key in ("worker_service", "agent_service"):
                self.ctl("start", node[key])
        if self.cfg["control"]:
            self.ctl("start", self.cfg["control_unit"], self.cfg["api_unit"])
        self.phase(record, "started")
        return self.check_runtime(desired)

    def check_runtime(self, desired=None):
        if desired is None:
            current = self.current()
            desired = {"nodes": current["nodes"], "files": {}, "units": current["units"]}
        values = []
        for node in desired["nodes"]:
            budget = self.ctl("show", node["slice"], "--property=ControlGroup", "--value").stdout.strip()
            require(budget, "instance slice has no cgroup")
            group = Path("/sys/fs/cgroup") / budget.lstrip("/")
            cpu = tuple(map(int, (group / "cpu.max").read_text().split()))
            memory = int((group / "memory.max").read_text())
            require(
                cpu == (node["cpu_quota_us"], node["cpu_period_us"]) and memory == node["memory_max_bytes"],
                "effective kernel resource limits differ from the package",
            )
            for key in ("agent_service", "worker_service"):
                state = self.unit_state(node[key])
                require(state.get("ActiveState") == "active", "role service is not active")
                require(
                    Path(state.get("ControlGroup", "")).parent.name == node["slice"], "role service left shared slice"
                )
            path = self.root / f"etc/algoos/nodes/{node['node_id']}.json"
            config = json.loads(path.read_text())
            result = NativeClient(config["native_socket"], timeout=2).ping()
            require(result.get("status") == "ready", "native worker is not ready")
            values.append({"node_id": node["node_id"], "cpu_max": cpu, "memory_max": memory})
        return {"resources": values}

    def health(self):
        for name, expected in self.current()["file_sha256"].items():
            require(
                self.path(name).is_file() and sha(self.path(name).read_bytes()) == expected,
                "managed configuration drift",
            )
        result = self.check_runtime()
        if self.cfg["control"]:
            code, health = self.api("/healthz")
            require(code == 200, "control API not healthy")
            roster_path = self.root / "etc/algoos/role_roster.json"
            expected = sha(roster_path.read_bytes()) if roster_path.is_file() else None
            require(
                health.get("planning_mode") == "roles" and health.get("role_roster_sha256") == expected,
                "API mode/roster does not match installed deployment",
            )
            code, response = self.api("/api/v1/nodes")
            require(code == 200, "cannot query registered instances")
            roster = json.loads(roster_path.read_text())
            rows = {n["node_id"]: n for n in response["items"]}
            for node in roster["nodes"]:
                row = rows.get(node["node_id"], {})
                require(
                    row.get("admitted") is True
                    and row.get("status") == "ALIVE"
                    and row.get("slots_total") == node["slots_total"]
                    and row.get("resource_profile_sha256") == node["profile_sha256"],
                    "instances not yet admitted",
                )
            result["control"] = {"health": health, "registered_nodes": [rows[n["node_id"]] for n in roster["nodes"]]}
        return result

    def ready(self, payload):
        _record, _folder, _before, desired = self.transaction(payload["transaction_id"])
        self.check_runtime(desired)
        if self.cfg["control"]:
            return self.control_ready()
        return self.check_runtime(desired)

    def control_ready(self):
        code, health = self.api("/healthz")
        require(
            code == 200 and health.get("planning_mode") == "roles" and health.get("deployment_paused"),
            "new API must be healthy while ingress stays paused",
        )
        roster_path = self.root / "etc/algoos/role_roster.json"
        roster = json.loads(roster_path.read_text())
        require(health.get("role_roster_sha256") == sha(roster_path.read_bytes()), "new API loaded the wrong roster")
        code, response = self.api("/api/v1/nodes")
        require(code == 200, "cannot query role admission")
        rows = {r["node_id"]: r for r in response["items"]}
        for node in roster["nodes"]:
            row = rows.get(node["node_id"], {})
            require(
                row.get("admitted") is True
                and row.get("status") == "ALIVE"
                and row.get("resource_profile_sha256") == node["profile_sha256"]
                and row.get("slots_total") == node["slots_total"],
                "waiting for live capacity admission",
            )
        return {"health": health, "nodes": [rows[n["node_id"]] for n in roster["nodes"]]}

    def decide(self, payload):
        require(self.cfg["control"], "decision belongs to control target")
        record, _folder, _before, desired = self.transaction(payload["transaction_id"])
        require(record["phase"] == "started", "deployment has not reached readiness")
        decision = {
            "transaction_id": record["transaction_id"],
            "decision": "commit",
            "signature": desired["signature"],
            "participants": record["participants"],
        }
        document(self.state / "decision.json", decision)
        return decision

    def commit(self, payload):
        record, _folder, before, desired = self.transaction(payload["transaction_id"])
        state = {
            "cluster_id": self.cfg["cluster_id"],
            "signature": desired["signature"],
            "nodes": desired["nodes"],
            "units": desired["units"],
            "release_sha256": desired["release_sha256"],
            "file_sha256": {k: sha(self.path(k).read_bytes()) for k in desired["files"]},
        }
        if not self.user:
            old = [
                u
                for u, v in before["units"].items()
                if u not in desired["units"]
                and ("worker@" in u or "agent@" in u)
                and v.get("UnitFileState", "").startswith("enabled")
            ]
            if old:
                self.ctl("disable", *old)
            services = [u for u in desired["units"] if u.endswith(".service")]
            if services:
                self.ctl("enable", *services)
        document(self.state / "current.json", state)
        self.phase(record, "committed")
        return state

    def resume(self, payload):
        require(self.cfg["control"], "only control manages ingress")
        owner = read(self.pause)
        require(
            not owner or owner.get("transaction_id") == payload["transaction_id"], "pause belongs to another operation"
        )
        self.pause.unlink(missing_ok=True)
        return {"ingress_paused": False}

    def finish(self, payload):
        record, folder, _before, _desired = self.transaction(payload["transaction_id"])
        require(record["phase"] == "committed", "commit target before finishing")
        document(folder / "completed.json", record)
        (self.state / "transaction.json").unlink()
        return {"finished": True}

    def rollback(self, payload):
        record, _folder, before, desired = self.transaction(payload["transaction_id"])
        if record["phase"] in {"prepared", "ingress_paused", "drained"}:
            self.phase(record, "rolled_back")
            return {"restored_files": 0, "services_unchanged": True}
        if self.cfg["control"]:
            document(
                self.pause, {"transaction_id": record["transaction_id"], "reason": "restoring previous role deployment"}
            )
            self.ctl("stop", self.cfg["control_unit"], self.cfg["api_unit"], check=False)
        services = {u for u in desired["units"] if u.endswith(".service")}
        if services:
            self.ctl("stop", *sorted(services))
        for name, prior in before["files"].items():
            path = self.path(name)
            if prior is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, base64.b64decode(prior["content"]), prior["mode"])
                if not self.user:
                    os.chown(path, prior["uid"], prior["gid"])
        self.ctl("daemon-reload")
        if not self.user:
            for unit, old in before["units"].items():
                if old.get("UnitFileState", "").startswith("enabled"):
                    self.ctl("enable", *(["--runtime"] if old["UnitFileState"].endswith("runtime") else []), unit)
                elif unit in desired["units"] and unit.endswith(".service"):
                    self.ctl("disable", unit, check=False)
        old_active = [u for u, v in before["units"].items() if v.get("ActiveState") == "active"]
        for unit in sorted(old_active, key=lambda u: (u == self.cfg["api_unit"], "agent@" in u, u)):
            self.ctl("start", unit)
        document(self.state / "current.json", before["current"])
        for name, old in before["files"].items():
            path = self.path(name)
            require(
                (old is None and not path.exists())
                or (old is not None and path.is_file() and path.read_bytes() == base64.b64decode(old["content"])),
                "rollback file verification failed",
            )
        for unit in old_active:
            require(self.unit_state(unit).get("ActiveState") == "active", "previous active service did not restart")
        self.phase(record, "rolled_back")
        return {"restored_files": len(before["files"]), "restored_active_units": old_active}

    def release_rollback(self, payload):
        record, folder, _before, _desired = self.transaction(payload["transaction_id"])
        require(record["phase"] == "rolled_back", "rollback has not completed")
        document(folder / "rolled_back.json", record)
        (self.state / "transaction.json").unlink()
        return {"released": True}

    def restored_health(self, payload):
        record, _folder, before, _desired = self.transaction(payload["transaction_id"])
        require(record["phase"] == "rolled_back", "rollback not completed")
        self.check_runtime({"nodes": before["current"]["nodes"]})
        if self.cfg["control"]:
            code, _health = self.api("/healthz")
            require(code == 200, "old API did not recover")
            if before["current"]["signature"]:
                result = self.control_ready()
                return result
        return {"restored": True}

    def dispatch(self, action, payload):
        if action in {"probe", "status", "health"}:
            return getattr(self, action)()
        require(
            action
            in {
                "begin",
                "quiesce",
                "stop",
                "apply",
                "start",
                "ready",
                "decide",
                "commit",
                "resume",
                "finish",
                "rollback",
                "release_rollback",
                "restored_health",
            },
            "unknown target action",
        )
        with self.mutex():
            return getattr(self, action)(payload)


def main():
    try:
        raw = sys.stdin.buffer.read(64 * 1024 * 1024 + 1)
        require(len(raw) <= 64 * 1024 * 1024, "target request exceeds 64 MiB")
        request = json.loads(raw)
        result = Target(request["config"]).dispatch(request["action"], request.get("payload", {}))
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
        return 0
    except Exception as error:
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
