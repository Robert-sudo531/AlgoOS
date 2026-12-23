"""Per-instance systemd budget and delegated Worker launch contract."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from algoos_config import NodeConfig, load_node_config

RESOURCE_API = 1
CPU_PERIOD_US = 1_000_000
CPU_QUOTA_STEP_US = CPU_PERIOD_US // 10_000
MIN_CPU_QUOTA_US = 1_000
PAGE_BYTES = 4096


def runtime_lock(config: NodeConfig, *, exclusive: bool = False) -> int:
    """Worker keeps a shared lock across exec; explicit recovery requires exclusive access."""
    root = Path(config.work_root)
    require(root.is_absolute() and root != Path("/"), "unsafe runtime work root")
    require(not any(p.is_symlink() for p in (root, *root.parents)), "runtime work root contains a symlink")
    root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(root / ".runtime.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        # POSIX locks belong to the Worker PID, survive exec, and cannot be unlocked by a forked job.
        fcntl.lockf(descriptor, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except OSError as error:
        os.close(descriptor)
        raise ResourceError("runtime files are in use; stop Agent and Worker before recovery") from error
    return descriptor


def recover_stopped(config: NodeConfig, *, user_manager: bool = False) -> dict:
    """Remove only recognised task leftovers after both units and their children stop."""
    require(config.resource_profile is not None and config.machine_id is not None, "recovery requires a role profile")
    profile = json.loads(Path(config.resource_profile).read_bytes())
    require(
        profile.get("node_id") == config.node_id
        and profile.get("role") == config.role
        and profile.get("slice") == slice_name(config.node_id),
        "recovery profile identity mismatch",
    )
    worker = f"algoos-{config.role}-worker@{config.node_id}.service"
    agent = f"algoos-{config.role}-agent@{config.node_id}.service"
    require(
        profile.get("worker_service") == worker and profile.get("agent_service") == agent,
        "recovery service identity mismatch",
    )
    descriptor = runtime_lock(config, exclusive=True)
    try:
        for unit in (agent, worker):
            run = subprocess.run(
                [
                    "systemctl",
                    *(["--user"] if user_manager else []),
                    "show",
                    unit,
                    "--property=ActiveState,ControlGroup",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            values = dict(line.split("=", 1) for line in run.stdout.splitlines() if "=" in line)
            require(values.get("ActiveState") in {"inactive", "failed"}, "recovery requires stopped Agent and Worker")
            relative = values.get("ControlGroup", "")
            if relative:
                require(
                    relative.startswith("/") and ".." not in Path(relative).parts and Path(relative).name == unit,
                    "unexpected runtime cgroup identity",
                )
                group = Path("/sys/fs/cgroup") / relative.lstrip("/")
                if group.exists():
                    require(
                        not any(p.read_text().strip() for p in group.rglob("cgroup.procs")),
                        "runtime cgroup still has live processes",
                    )
        root = Path(config.work_root)
        prefixes = {"compile": ("compile-",), "eval": ("case-", "raw-"), "special": ("special-",)}[config.role]
        native_name = re.compile(r"(?:" + "|".join(re.escape(p) for p in prefixes) + r")[0-9]+-[0-9]+")
        candidates = [
            p
            for p in root.iterdir()
            if native_name.fullmatch(p.name)
            or (config.role == "compile" and re.fullmatch(r"compile-[a-z0-9_]{8}", p.name))
        ]
        require(all(p.is_dir() and not p.is_symlink() for p in candidates), "invalid runtime task directory")
        staging = root / "cache_staging"
        require(not staging.is_symlink(), "staging root is a symlink")
        if staging.exists():
            candidates += [p for p in staging.iterdir() if re.fullmatch(r"algoos-job-[a-z0-9_]{8}", p.name)]
        cache = Path(config.cache_root)
        require(not any(p.is_symlink() for p in (cache, *cache.parents)), "cache root contains a symlink")
        for category in ("bin", "bundle", "checker", "input", "answer", "output"):
            directory = cache / category
            require(not directory.is_symlink(), "cache category is a symlink")
            if directory.exists():
                candidates += list(directory.glob(".part-*"))
        # Validate the whole deletion set before touching any entry; never follow links.
        files = [p for candidate in candidates for p in (candidate, *candidate.rglob("*"))]
        require(
            not any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in files),
            "recovery refuses symlinks or special files in task leftovers",
        )
        removed = [
            {"path": str(p), "bytes": sum(f.stat().st_size for f in (p, *p.rglob("*")) if f.is_file())}
            for p in candidates
        ]
        for path in candidates:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        return {
            "status": "recovered",
            "node_id": config.node_id,
            "removed": removed,
            "persistent_cache_preserved": True,
            "services_started": False,
        }
    finally:
        os.close(descriptor)


def runtime_identity(config: NodeConfig, *, strict: bool = True) -> dict | None:
    """Observed capacities bound to the deployed per-instance profile file."""
    if config.resource_profile is None:
        return None
    raw = Path(config.resource_profile).read_bytes()
    profile = json.loads(raw)
    require(
        config.machine_id is not None and profile["node_id"] == config.node_id and profile["role"] == config.role,
        "runtime registration profile identity mismatch",
    )
    require(
        profile["slots"] == config.max_parallel
        and profile["cache_bytes"] == config.cache_max_bytes
        and profile["staging_max_bytes_per_job"] == config.staging_max_bytes_per_job,
        "runtime registration profile capacity differs from Agent config",
    )
    rows = [line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::")]
    require(len(rows) == 1, "runtime registration requires cgroup v2")
    current = Path("/sys/fs/cgroup") / rows[0].lstrip("/")
    require(
        current.name == f"algoos-{config.role}-agent@{config.node_id}.service"
        and current.parent.name == profile["slice"] == slice_name(config.node_id),
        "Agent is outside its declared shared slice",
    )
    budget = current.parent
    require((budget / profile["worker_service"]).is_dir(), "Worker is outside the Agent's shared slice")
    cpu, period = map(int, (budget / "cpu.max").read_text().split())
    memory = int((budget / "memory.max").read_text())
    if strict:
        require(
            (cpu, period, memory) == (profile["cpu_quota_us"], profile["cpu_period_us"], profile["memory_max_bytes"]),
            "effective runtime capacity differs from profile",
        )
    return {
        "node_id": config.node_id,
        "role": config.role,
        "machine_id": config.machine_id,
        "profile_sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "runtime_api": RESOURCE_API,
        "cpu_quota_us": cpu,
        "cpu_period_us": period,
        "memory_max_bytes": memory,
    }


class ResourceError(ValueError):
    pass


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ResourceError(reason)


def slice_name(node_id: str) -> str:
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", node_id) is not None, "invalid node identity")
    # Hex avoids slice hierarchy separators and collisions between '-'/'_'.
    return "algoos_" + node_id.encode("ascii").hex() + ".slice"


def cpu_quota(cpu_cores: int | float) -> tuple[int, int, str]:
    """Round down to the precision of systemd's percentage parser."""
    require(type(cpu_cores) in (int, float), "CPU quota must be a number")
    value = Decimal(str(cpu_cores))
    require(value.is_finite() and value > 0, "CPU quota must be positive and finite")
    steps = (value * CPU_PERIOD_US / CPU_QUOTA_STEP_US).to_integral_value(rounding=ROUND_DOWN)
    quota = int(steps) * CPU_QUOTA_STEP_US
    require(
        MIN_CPU_QUOTA_US <= quota <= 2**63 - 1,
        "CPU budget is outside the representable quota range (minimum 0.001 core)",
    )
    percentage = Decimal(quota) * 100 / CPU_PERIOD_US
    return quota, CPU_PERIOD_US, format(percentage, "f") + "%"


def slice_unit(node_id: str, cpu_cores: float, memory_bytes: int) -> str:
    require(
        type(memory_bytes) is int and memory_bytes >= PAGE_BYTES and memory_bytes % PAGE_BYTES == 0,
        "group RAM budget must be positive and page-aligned",
    )
    _, _, percent = cpu_quota(cpu_cores)
    return (
        f"[Unit]\nDescription=AlgoOS shared Agent/Worker budget for {node_id}\n\n[Slice]\n"
        f"CPUAccounting=yes\nMemoryAccounting=yes\nCPUQuota={percent}\nCPUQuotaPeriodSec=1s\n"
        f"MemoryMax={memory_bytes}\nMemorySwapMax=0\n"
    )


def service_units(role: str, node_id: str) -> dict[str, str]:
    require(role in {"compile", "eval", "special"} and node_id.startswith(role + "-"), "role/identity mismatch")
    budget = slice_name(node_id)
    worker = f"algoos-{role}-worker@{node_id}.service"
    agent = f"algoos-{role}-agent@{node_id}.service"
    user = "algoos" if role == "compile" else "root"
    base = (
        f"Type=simple\nUser={user}\nGroup={user}\nWorkingDirectory=/opt/algoos\n"
        f"Slice={budget}\nEnvironmentFile=-/etc/algoos/algoos.env\n"
        f"EnvironmentFile=/etc/algoos/instances/{node_id}.env\n"
        "Restart=on-failure\nRestartSec=2\nKillMode=control-group\n"
    )
    delegate = "Delegate=cpu memory pids\n" if role in {"eval", "special"} else ""
    worker_text = (
        f"[Unit]\nDescription=AlgoOS native {role} worker {node_id}\nAfter=network-online.target\n\n"
        f"[Service]\n{base}{delegate}"
        f"ExecStart=/opt/algoos/.venv/bin/python /opt/algoos/deploy/scripts/run_role_worker.py "
        f"--role {role} --node-id {node_id} --config /etc/algoos/nodes/{node_id}.json\n\n"
        "[Install]\nWantedBy=multi-user.target\n"
    )
    agent_text = (
        f"[Unit]\nDescription=AlgoOS {role} agent {node_id}\nAfter={worker}\nRequires={worker}\n\n"
        f"[Service]\n{base}"
        f"ExecStartPre=/opt/algoos/.venv/bin/python /opt/algoos/deploy/scripts/run_role_worker.py "
        f"--role {role} --node-id {node_id} --config /etc/algoos/nodes/{node_id}.json --wait-ready\n"
        f"ExecStart=/opt/algoos/.venv/bin/algoos {role}-agent "
        f"--config /etc/algoos/nodes/{node_id}.json\n\n[Install]\nWantedBy=multi-user.target\n"
    )
    return {worker: worker_text, agent: agent_text}


def worker_capabilities(binary: Path, role: str) -> dict:
    run = subprocess.run(
        [str(binary), "--runtime-api-version"], capture_output=True, text=True, check=False, timeout=10
    )
    require(run.returncode == 0, f"{role} Worker is stale; rebuild/reinstall runtime API 1")
    try:
        data = json.loads(run.stdout)
    except ValueError as error:
        raise ResourceError("Worker runtime capability response is invalid") from error
    require(
        data.get("kind") == "worker_runtime_capabilities"
        and data.get("role") == role
        and data.get("resource_api") == RESOURCE_API,
        "Worker runtime capability mismatch",
    )
    if role in {"eval", "special"}:
        require(data.get("delegated_cgroup_root") is True, "Worker lacks delegated cgroup-root support")
    return data


def delegated_job_root(
    role: str,
    node_id: str,
    *,
    cgroup_mount: Path = Path("/sys/fs/cgroup"),
    proc_cgroup: Path = Path("/proc/self/cgroup"),
) -> Path:
    require(role in {"eval", "special"}, "only sandbox Workers need delegated job groups")
    rows = [line[3:] for line in proc_cgroup.read_text().splitlines() if line.startswith("0::")]
    require(len(rows) == 1, "cgroup v2 unified membership required")
    relative = Path(rows[0])
    require(relative.is_absolute() and ".." not in relative.parts, "invalid current cgroup path")
    root = cgroup_mount / str(relative).lstrip("/")
    if root.name == "supervisor":
        root = root.parent
    require(
        root.name == f"algoos-{role}-worker@{node_id}.service" and root.parent.name == slice_name(node_id),
        "Worker must run inside its assigned systemd service and shared slice",
    )
    require(
        {"cpu", "memory", "pids"} <= set((root / "cgroup.controllers").read_text().split()),
        "required controllers are not delegated",
    )
    supervisor = root / "supervisor"
    supervisor.mkdir(exist_ok=True)
    (supervisor / "cgroup.procs").write_text(str(os.getpid()))
    # Parent must contain no processes before enabling domain controllers.
    (root / "cgroup.subtree_control").write_text("+cpu +memory +pids")
    jobs = root / "jobs"
    jobs.mkdir(exist_ok=True)
    (jobs / "cgroup.subtree_control").write_text("+cpu +memory +pids")
    require(
        {"cpu", "memory", "pids"} <= set((jobs / "cgroup.subtree_control").read_text().split()),
        "failed to enable delegated job controllers",
    )
    return jobs


def worker_command(config: NodeConfig, root: Path, job_root: Path | None = None) -> list[str]:
    binary = root / "build/cpp" / ("algoos-" + config.role)
    command = [
        str(binary),
        "--socket",
        config.native_socket,
        "--work-root",
        config.work_root,
        "--workers",
        str(config.max_parallel),
    ]
    if config.role == "eval":
        command += ["--node-id", config.node_id]
    if config.role in {"eval", "special"}:
        require(job_root is not None, "delegated job root is required")
        command += ["--cgroup-root", str(job_root)]
    return command


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=["compile", "eval", "special"], required=True)
    parser.add_argument("--node-id", required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--wait-ready", action="store_true")
    parser.add_argument("--recover-stopped", action="store_true")
    parser.add_argument("--user-manager", action="store_true", help="use user systemd for local isolated recovery")
    args = parser.parse_args()
    try:
        config = load_node_config(args.config)
        require(config.role == args.role and config.node_id == args.node_id, "Worker/config identity mismatch")
        require(not (args.wait_ready and args.recover_stopped), "readiness and recovery are separate operations")
        require(not args.user_manager or args.recover_stopped, "--user-manager only applies to explicit recovery")
        if args.recover_stopped:
            print(json.dumps(recover_stopped(config, user_manager=args.user_manager)))
            return 0
        require(
            int(os.environ.get("ALGOOS_WORKERS", "0")) == config.max_parallel,
            "per-instance Worker and Agent slot counts differ",
        )
        if args.wait_ready:
            from algoos_nodes.native_client import NativeClient

            deadline = time.monotonic() + 15
            while True:
                try:
                    require(
                        NativeClient(config.native_socket, timeout=1).ping().get("status") == "ready",
                        "native readiness response invalid",
                    )
                    return 0
                except (OSError, RuntimeError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
        root = Path(os.environ.get("ALGOOS_ROOT", "/opt/algoos"))
        # The native process and its children keep this lock; recovery cannot race a new launch.
        lock = runtime_lock(config)
        os.set_inheritable(lock, True)
        capabilities = worker_capabilities(root / "build/cpp" / ("algoos-" + config.role), config.role)
        jobs = delegated_job_root(config.role, config.node_id) if config.role != "compile" else None
        command = worker_command(config, root, jobs)
        if config.role in {"eval", "special"} and os.environ.get("ALGOOS_FULL_SANDBOX", "1") == "0":
            require(
                capabilities.get("namespace_independent_cgroups") is True,
                "rebuild Worker with independent namespace/cgroup development support",
            )
            # Local integration profile keeps shared/per-job cgroups enabled.
            command += ["--no-namespaces", "--no-seccomp", "--writable-root"]
        os.execv(command[0], command)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"role Worker launch rejected: {error}", flush=True)
        return 1
    return 0
