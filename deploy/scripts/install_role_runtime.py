"""Validate/stage P4.2 packages; explicit root-only apply/activate for target VMs."""

from __future__ import annotations

import argparse
import grp
import hashlib
import ipaddress
import json
import math
import os
import pwd
import shutil
import socket
import stat
import subprocess
import time
from pathlib import Path, PurePosixPath

from algoos_config import load_node_config
from algoos_nodes.cache import CACHE_JOB_API
from algoos_nodes.native_client import NativeClient
from algoos_nodes.resource_runtime import (
    RESOURCE_API,
    cpu_quota,
    require,
    service_units,
    slice_name,
    slice_unit,
    worker_capabilities,
)


def sha256(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def encoded(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def read_json(path: Path) -> dict:
    require(path.stat().st_size <= 16 * 1024 * 1024, "runtime JSON exceeds size limit")

    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result and "\0" not in key, "duplicate/NUL runtime JSON key")
            result[key] = value
        return result

    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs)
    require(isinstance(data, dict), "runtime JSON must be an object")
    return data


def count(value, label: str, minimum: int = 0) -> int:
    require(type(value) is int and minimum <= value <= 2**63 - 1, f"invalid runtime integer: {label}")
    return value


def payload_path(package: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    require(not relative.is_absolute() and ".." not in relative.parts, "unsafe runtime payload path")
    path = package / "root" / name
    for parent in [path, *path.parents]:
        if parent == package:
            break
        require(not parent.is_symlink(), "runtime payload contains a symlink")
    return path


def load_package(package: Path) -> tuple[dict, dict[str, bytes]]:
    require(not package.is_symlink(), "runtime package must not be a symlink")
    require(not (package / "manifest.json").is_symlink(), "runtime manifest is a symlink")
    manifest = read_json(package / "manifest.json")
    require(not (package / "root").is_symlink(), "runtime payload root is a symlink")
    require(
        (manifest.get("kind"), manifest.get("version"), manifest.get("status"))
        == ("role_runtime_package", 1, "prepared"),
        "not a prepared runtime package",
    )
    require(manifest.get("runtime_api") == RESOURCE_API and CACHE_JOB_API == 1, "install updated Python runtime first")
    require(
        type(manifest.get("version")) is int and type(manifest.get("runtime_api")) is int,
        "runtime versions must be integers",
    )
    for field in (
        "outside_memory_floor_bytes",
        "host_required_memory_bytes",
        "persistent_cache_bytes",
        "staging_bytes",
        "disk_reserve_bytes",
    ):
        count(manifest[field], field)
    require(
        type(manifest["outside_cpu_cores"]) in (int, float)
        and math.isfinite(manifest["outside_cpu_cores"])
        and manifest["outside_cpu_cores"] >= 0,
        "invalid outside CPU reservation",
    )
    require(type(manifest.get("example_only")) is bool, "example flag absent")
    require(manifest.get("activation_ready") is (not manifest["example_only"]), "invalid activation flag")
    expected = {}
    nodes = set()
    for item in manifest["instances"]:
        node, role = item["node_id"], item["role"]
        require(type(node) is str and role in {"compile", "eval", "special"}, "invalid instance role or ID")
        for field in (
            "slots",
            "workload_memory_bytes",
            "overhead_memory_bytes",
            "memory_max_bytes",
            "staging_max_bytes_per_job",
        ):
            count(item[field], field, 1)
        count(item["cache_bytes"], "cache_bytes")
        require(node not in nodes and item["slice"] == slice_name(node), "instance identity collision")
        nodes.add(node)
        require(
            item["memory_max_bytes"] == item["workload_memory_bytes"] + item["overhead_memory_bytes"],
            "memory overhead accounting changed",
        )
        quota, period, _ = cpu_quota(item["cpu_cores"])
        require((item["cpu_quota_us"], item["cpu_period_us"]) == (quota, period), "effective CPU quota changed")
        config_path = payload_path(package, f"etc/algoos/nodes/{node}.json")
        read_json(config_path)
        config = load_node_config(config_path)
        require(
            config.node_id == node
            and config.role == role
            and config.max_parallel == item["slots"]
            and config.cache_max_bytes == item["cache_bytes"]
            and config.staging_max_bytes_per_job == item["staging_max_bytes_per_job"],
            "runtime config/budget mismatch",
        )
        if manifest.get("registration_api") == 1:
            require(
                config.machine_id == manifest["machine_id"]
                and config.resource_profile == f"/etc/algoos/resources/{node}.json",
                "registration profile path mismatch",
            )
        require(
            config.native_socket == f"/run/algoos/{node}.sock"
            and config.work_root == f"/var/lib/algoos/{role}/{node}"
            and config.cache_root == f"/var/cache/algoos/{node}",
            "noncanonical runtime paths",
        )
        expected[f"etc/algoos/nodes/{node}.json"] = config_path.read_bytes()
        expected[f"etc/algoos/instances/{node}.env"] = f"ALGOOS_WORKERS={item['slots']}\n".encode()
        expected[f"etc/algoos/resources/{node}.json"] = encoded(item)
        expected[f"etc/systemd/system/{item['slice']}"] = slice_unit(
            node, item["cpu_cores"], item["memory_max_bytes"]
        ).encode()
        for unit, text in service_units(role, node).items():
            expected["etc/systemd/system/" + unit] = text.encode()
        require(
            item["worker_service"] == f"algoos-{role}-worker@{node}.service"
            and item["agent_service"] == f"algoos-{role}-agent@{node}.service",
            "service identity mismatch",
        )
    require(nodes, "runtime package has no execution instances")
    require(set(expected) == set(manifest["files_sha256"]) == set(manifest["file_modes"]), "runtime file set changed")
    actual = {str(p.relative_to(package / "root")) for p in (package / "root").rglob("*") if p.is_file()}
    require(actual == set(expected), "unlisted runtime files")
    for name, raw in expected.items():
        path = package / "root" / name
        for parent in path.parents:
            if parent == package:
                break
            require(not parent.is_symlink(), "runtime payload contains a directory symlink")
        require(
            not path.is_symlink() and path.read_bytes() == raw and sha256(raw) == manifest["files_sha256"][name],
            f"runtime payload changed: {name}",
        )
        require(
            manifest["file_modes"][name] == (0o644 if name.startswith("etc/systemd/") else 0o640),
            "unexpected runtime file mode",
        )
    memory = sum(i["memory_max_bytes"] for i in manifest["instances"]) + manifest["outside_memory_floor_bytes"]
    require(memory == manifest["host_required_memory_bytes"], "host memory requirement changed")
    require(
        sum(i["cpu_cores"] for i in manifest["instances"]) + manifest["outside_cpu_cores"]
        == manifest["host_required_cpu_cores"],
        "host CPU requirement changed",
    )
    require(
        sum(i["cache_bytes"] for i in manifest["instances"]) == manifest["persistent_cache_bytes"],
        "persistent cache accounting changed",
    )
    require(
        sum(i["slots"] * i["staging_max_bytes_per_job"] for i in manifest["instances"]) == manifest["staging_bytes"],
        "staging accounting changed",
    )
    return manifest, expected


def safe_target(root: Path, relative: str) -> Path:
    parts = PurePosixPath(relative)
    require(not parts.is_absolute() and ".." not in parts.parts, "unsafe installation path")
    target = root / relative
    for part in [target, *target.parents]:
        if part == root.parent:
            break
        require(not part.is_symlink(), "installation path contains a symlink")
    return target


def stage_package(package: Path, root: Path, *, live: bool = False) -> dict:
    manifest, files = load_package(package)
    require(not root.is_symlink(), "staging root is a symlink")
    root = root.resolve()
    require(root != Path("/") or (live and os.geteuid() == 0), "use explicit --apply for live root")
    receipt = {
        "kind": "role_runtime_receipt",
        "version": 1,
        "status": "staged",
        "package_sha256": sha256((package / "manifest.json").read_bytes()),
        "machine_id": manifest["machine_id"],
        "node_ids": [i["node_id"] for i in manifest["instances"]],
        "deployment_executed": False,
    }
    receipt_path = safe_target(root, "var/lib/algoos/role-runtime/" + receipt["package_sha256"][7:] + ".json")
    require(not receipt_path.exists() or receipt_path.read_bytes() == encoded(receipt), "existing receipt differs")
    for name, raw in files.items():
        path = safe_target(root, name)
        require(
            not path.exists() or (path.is_file() and path.read_bytes() == raw),
            f"existing file differs; nothing overwritten: {path}",
        )
        require(
            not path.exists() or stat.S_IMODE(path.stat().st_mode) == manifest["file_modes"][name],
            f"existing file mode differs: {path}",
        )
    # Conflict checking completes before the first destination file is created.
    for name, raw in files.items():
        path = safe_target(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(raw)
            path.chmod(manifest["file_modes"][name])
    path = receipt_path
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with path.open("xb") as stream:
            stream.write(encoded(receipt))
    return receipt


def live_checks(manifest: dict, app_root: Path) -> None:
    require(os.geteuid() == 0, "--apply requires root on the target VM")
    require(
        not manifest["example_only"] and manifest["activation_ready"], "example runtime packages cannot be activated"
    )
    require(manifest.get("registration_api") == 1, "regenerate runtime package with registration identity")
    controllers = Path("/sys/fs/cgroup/cgroup.controllers")
    require(
        controllers.is_file() and {"cpu", "memory", "pids"} <= set(controllers.read_text().split()),
        "cgroup v2 CPU/memory/pids controllers required",
    )
    safe_target(Path("/"), "run/algoos")
    for item in manifest["instances"]:
        safe_target(Path("/"), f"var/lib/algoos/{item['role']}/{item['node_id']}")
        safe_target(Path("/"), f"var/cache/algoos/{item['node_id']}")
    names = {socket.gethostname().lower(), socket.getfqdn().lower()}
    addresses = subprocess.run(["ip", "-j", "address", "show"], capture_output=True, text=True, check=True)
    ips = {
        str(ipaddress.ip_address(a["local"]))
        for link in json.loads(addresses.stdout)
        for a in link.get("addr_info", [])
        if a.get("family") in {"inet", "inet6"}
    }
    require(manifest["host"].lower() in names | ips, "package is mapped to another host")
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        memory[key] = int(value.split()[0]) * 1024
    require((os.cpu_count() or 0) >= manifest["host_required_cpu_cores"], "target CPU capacity too small")
    require(memory["MemTotal"] >= manifest["host_required_memory_bytes"], "target RAM capacity too small")
    require(
        memory["MemAvailable"] >= sum(i["memory_max_bytes"] for i in manifest["instances"]),
        "insufficient currently available RAM for declared group maxima",
    )
    require(Path("/etc/algoos/algoos.env").is_file(), "install shared service endpoints/credentials first")
    pwd.getpwnam("algoos")
    grp.getgrnam("algoos")
    require((app_root / "deploy/scripts/run_role_worker.py").is_file(), "install updated offline release first")
    for role in {i["role"] for i in manifest["instances"]}:
        worker_capabilities(app_root / "build/cpp" / ("algoos-" + role), role)
    # Projected persistent and active-job storage must fit each backing volume.
    required = {}
    for base, amount in [
        (Path("/var/cache/algoos"), manifest["persistent_cache_bytes"]),
        (Path("/var/lib/algoos"), manifest["staging_bytes"]),
    ]:
        parent = base
        while not parent.exists():
            parent = parent.parent
        device = parent.stat().st_dev
        previous = required.get(device, (parent, 0))
        required[device] = (parent, previous[1] + amount)
    for parent, amount in required.values():
        require(
            shutil.disk_usage(parent).free >= amount + manifest["disk_reserve_bytes"],
            "insufficient disk headroom for persistent cache plus active job snapshots",
        )
    active = subprocess.run(
        [
            "systemctl",
            "list-units",
            "--state=active",
            "--no-legend",
            "--plain",
            "algoos-*-agent@*.service",
            "algoos-*-worker@*.service",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    own = {i[k] for i in manifest["instances"] for k in ("worker_service", "agent_service")}
    for line in active.stdout.splitlines():
        require(line.split()[0] in own, "other AlgoOS instances are active; migrate them explicitly in P4.3")


def verify_limits(manifest: dict) -> None:
    for item in manifest["instances"]:
        query = subprocess.run(
            ["systemctl", "show", item["slice"], "--property=ControlGroup", "--value"],
            capture_output=True,
            text=True,
            check=True,
        )
        path = Path("/sys/fs/cgroup") / query.stdout.strip().lstrip("/")
        require(
            tuple(map(int, (path / "cpu.max").read_text().split())) == (item["cpu_quota_us"], item["cpu_period_us"]),
            "effective kernel CPU quota differs",
        )
        require(int((path / "memory.max").read_text()) == item["memory_max_bytes"], "effective memory limit differs")
        for key in ("worker_service", "agent_service"):
            child = subprocess.run(
                ["systemctl", "show", item[key], "--property=ControlGroup", "--value"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            require(Path(child).parent.name == item["slice"], "Agent/Worker is outside shared slice")


def apply_package(package: Path, *, activate: bool = False) -> dict:
    manifest, _ = load_package(package)
    app_root = Path("/opt/algoos")
    live_checks(manifest, app_root)
    receipt = stage_package(package, Path("/"), live=True)
    gid = grp.getgrnam("algoos").gr_gid
    shared = Path("/run/algoos")
    shared.mkdir(exist_ok=True)
    os.chown(shared, 0, gid)
    shared.chmod(0o775)
    for item in manifest["instances"]:
        uid = pwd.getpwnam("algoos").pw_uid if item["role"] == "compile" else 0
        for base in (
            Path("/var/lib/algoos") / item["role"] / item["node_id"],
            Path("/var/cache/algoos") / item["node_id"],
        ):
            base.mkdir(parents=True, exist_ok=True)
            os.chown(base, uid, gid if uid else 0)
        for base in ("nodes", "instances", "resources"):
            suffix = ".env" if base == "instances" else ".json"
            os.chown(Path("/etc/algoos") / base / (item["node_id"] + suffix), 0, gid)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    if not activate:
        return receipt | {"status": "installed_not_started"}
    started = []
    try:
        for item in manifest["instances"]:
            for key in ("worker_service", "agent_service"):
                active = subprocess.run(["systemctl", "is-active", "--quiet", item[key]], check=False)
                if active.returncode != 0:
                    subprocess.run(["systemctl", "start", item[key]], check=True)
                    started.append(item[key])
        verify_limits(manifest)
        for item in manifest["instances"]:
            config = load_node_config(Path("/etc/algoos/nodes") / (item["node_id"] + ".json"))
            deadline = time.monotonic() + 10
            while True:
                try:
                    result = NativeClient(config.native_socket).call({"cmd": "ping"})
                    require(result.get("status") == "ready", "native readiness failed")
                    break
                except (OSError, RuntimeError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
        units = [i[k] for i in manifest["instances"] for k in ("worker_service", "agent_service")]
        subprocess.run(["systemctl", "enable", *units], check=True)
    except Exception:
        # Stop only the units this invocation started; leave installed files for review.
        for unit in reversed(started):
            subprocess.run(["systemctl", "stop", unit], check=False)
        raise
    return receipt | {"status": "activated", "deployment_executed": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stage-root", type=Path)
    group.add_argument("--apply", action="store_true")
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    try:
        require(not args.activate or args.apply, "--activate requires explicit --apply")
        if args.apply:
            result = apply_package(args.package, activate=args.activate)
        elif args.stage_root:
            require(args.stage_root.resolve() != Path("/"), "use explicit --apply for the live root")
            result = stage_package(args.package, args.stage_root)
        else:
            manifest, _ = load_package(args.package)
            result = {
                "status": "package_checked",
                "machine_id": manifest["machine_id"],
                "activation_ready": manifest["activation_ready"],
                "deployment_executed": False,
            }
    except (ValueError, OSError, subprocess.SubprocessError, KeyError) as error:
        print(json.dumps({"status": "rejected", "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
