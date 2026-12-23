"""Validated one-time targets and file-only preparation for automatic role deployment."""

from __future__ import annotations

import copy
import json
import re
import shlex
import subprocess
from pathlib import Path

from deploy.offline.plan_roles import digest, write_json
from deploy.offline.planning_defaults import CompletionError, read_json, require

IDENTITY = re.compile(r"[A-Za-z0-9_-]{1,64}")
UNIT = re.compile(r"algoos-[A-Za-z0-9_@.-]+\.service")
DEFAULT_RUNTIME = {
    "outside_instances_memory_bytes": 256 << 20,
    "instance_overhead_memory_bytes": 128 << 20,
    "staging_max_bytes_per_job": 64 << 20,
    "disk_reserve_bytes": 256 << 20,
}


def load_config(path):
    path = Path(path).absolute()
    raw = read_json(path.read_bytes())
    require(
        isinstance(raw, dict) and raw.get("kind") == "role_automatic_deployment" and raw.get("version") == 1,
        "unsupported automatic deployment configuration",
    )
    require(type(raw.get("version")) is int, "configuration version must be an integer")
    require(raw.get("example_only") is False, "edit the one-time example target configuration before deployment")
    require(IDENTITY.fullmatch(raw.get("cluster_id", "")) is not None, "invalid cluster identity")
    namespace = raw.get("node_suffix", raw["cluster_id"])
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,16}", namespace) is not None, "node_suffix must be 1..16 safe characters")
    targets = raw.get("targets")
    require(isinstance(targets, list) and targets, "target machines are required")
    result = copy.deepcopy(raw)
    result["node_suffix"] = namespace
    result["targets"] = {}
    hosts = set()
    for item in targets:
        require(
            isinstance(item, dict) and IDENTITY.fullmatch(item.get("machine_id", "")) is not None,
            "target machine identity required",
        )
        name = item["machine_id"]
        require(name not in result["targets"], "duplicate target machine")
        mode = item.get("mode", "system")
        require(mode in {"system", "isolated_user"}, "unsupported deployment mode")
        transport = item.get("transport", "ssh")
        require(transport in {"ssh", "local"}, "unsupported deployment transport")
        host = item.get("host", "")
        require(re.fullmatch(r"[A-Za-z0-9_.:-]+", host) is not None and not host.startswith("-"), "invalid target host")
        require(host.lower() not in hosts, "one physical target cannot count as multiple machines")
        hosts.add(host.lower())
        require(transport != "ssh" or mode == "system", "SSH targets use system services")
        root = Path(item.get("root", "/"))
        require(root.is_absolute() and ".." not in root.parts, "absolute target root required")
        if mode == "system":
            require(str(root) == "/", "system mode applies to the actual target root")
        else:
            require(
                transport == "local" and str(root).startswith("/tmp/") and root != Path("/tmp"),
                "isolated user mode requires a dedicated /tmp root",
            )
            require(item.get("trusted_fixtures") is True, "isolated mode is for trusted fixtures")
        cfg = copy.deepcopy(item)
        cfg.update(mode=mode, transport=transport, root=str(root), cluster_id=raw["cluster_id"], namespace=namespace)
        for key, default in (("app_root", "/opt/algoos"), ("python", "/opt/algoos/.venv/bin/python")):
            value = cfg.get(key, default)
            require(
                isinstance(value, str) and Path(value).is_absolute() and "\n" not in value and "\0" not in value,
                f"invalid target {key}",
            )
            cfg[key] = value
        cfg["runtime_root"] = cfg.get("runtime_root", cfg["app_root"])
        cfg["shared_env_file"] = cfg.get("shared_env_file", str(root / "etc/algoos/algoos.env"))
        require(
            Path(cfg["runtime_root"]).is_absolute() and Path(cfg["shared_env_file"]).is_absolute(),
            "absolute runtime paths required",
        )
        cfg["runtime"] = DEFAULT_RUNTIME | cfg.get("runtime", {})
        for key, value in cfg["runtime"].items():
            require(
                key in DEFAULT_RUNTIME and type(value) is int and value >= (0 if key == "disk_reserve_bytes" else 1),
                "invalid runtime service headroom",
            )
        for key in ("api_unit", "control_unit"):
            cfg[key] = cfg.get(key, "algoos-" + key.removesuffix("_unit") + ".service")
            require(UNIT.fullmatch(cfg[key]) is not None, "invalid control/API unit identity")
        cfg["control_node_id"] = raw.get("control_node_id", "control-01")
        require(
            isinstance(cfg["control_node_id"], str) and IDENTITY.fullmatch(cfg["control_node_id"]),
            "invalid control_node_id",
        )
        require(
            not any(
                char in str(cfg[key])
                for key in ("root", "app_root", "python", "runtime_root", "shared_env_file")
                for char in ("\r", "\n", "\0", "%")
            ),
            "unsupported control character/specifier in runtime path",
        )
        cfg["api_url"] = cfg.get("api_url", "http://127.0.0.1:8080")
        require(
            re.fullmatch(r"https?://[A-Za-z0-9_.:\[\]-]+(?::[0-9]+)?", cfg["api_url"]) is not None,
            "control api_url must have no credentials or path",
        )
        cfg["adopt_node_ids"] = cfg.get("adopt_node_ids", [])
        require(
            all(isinstance(n, str) and IDENTITY.fullmatch(n) for n in cfg["adopt_node_ids"]),
            "invalid adopted node identity",
        )
        cfg["control"] = name == raw.get("control_machine_id")
        if transport == "local":
            cfg["sudo"] = cfg.get("sudo", False)
            require(
                type(cfg["sudo"]) is bool and not (mode == "isolated_user" and cfg["sudo"]),
                "invalid local sudo setting",
            )
        cfg["service_timeout_s"] = raw.get("service_timeout_s", 45)
        require(
            type(cfg["service_timeout_s"]) is int and 1 <= cfg["service_timeout_s"] <= 120, "invalid service timeout"
        )
        if transport == "ssh":
            require(
                re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,31}", cfg.get("ssh_user", "root")) is not None,
                "invalid SSH user",
            )
            require(type(cfg.get("ssh_port", 22)) is int and 1 <= cfg.get("ssh_port", 22) <= 65535, "invalid SSH port")
            cfg["ssh_user"] = cfg.get("ssh_user", "root")
            cfg["sudo"] = cfg.get("sudo", cfg["ssh_user"] != "root")
            require(type(cfg["sudo"]) is bool, "invalid SSH sudo setting")
        result["targets"][name] = cfg
    require(raw.get("control_machine_id") in result["targets"], "control_machine_id is outside targets")
    for key, default in (("drain_timeout_s", 120), ("readiness_timeout_s", 60)):
        result[key] = raw.get(key, default)
        require(type(result[key]) is int and 1 <= result[key] <= 600, "invalid deployment timeout")
    return result


class Transport:
    def __init__(self, config):
        self.config = config

    def call(self, action, payload=None, *, timeout=180):
        cfg = self.config
        request = {"config": cfg, "action": action, "payload": payload or {}}
        command = [cfg["python"], str(Path(cfg["app_root"]) / "deploy/scripts/role_deployment.py")]
        if action == "probe" and payload is not None and payload.get("runtime_required") is False:
            basic = (
                "import os,json,hashlib,shutil,socket; from pathlib import Path; "
                'm={k:int(v.split()[0])*1024 for line in Path("/proc/meminfo").read_text().splitlines() '
                'for k,_,v in [line.partition(":")] if k in ("MemTotal","MemAvailable")}; '
                'r={"cpu_cores":os.cpu_count() or 1,"memory_bytes":m["MemTotal"],'
                '"available_memory_bytes":m["MemAvailable"],"hostname":socket.gethostname(),'
                '"physical_instance_sha256":"sha256:"+hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes()).hexdigest(),'
                '"cache_disk_free":shutil.disk_usage("/").free,"work_disk_free":shutil.disk_usage("/").free}; '
                'print(json.dumps({"ok":True,"result":r}))'
            )
            command = ["/usr/bin/python3", "-c", basic]
        if cfg["transport"] == "local" and cfg.get("sudo"):
            command = ["sudo", "-n", *command]
        if cfg["transport"] == "ssh":
            remote = (["sudo", "-n"] if cfg.get("sudo") else []) + command
            command = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=10", "-p", str(cfg.get("ssh_port", 22))]
            if cfg.get("identity_file"):
                command += ["-i", cfg["identity_file"]]
            command += [cfg.get("ssh_user", "root") + "@" + cfg["host"], shlex.join(remote)]
        result = subprocess.run(
            command,
            input=json.dumps(request, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        try:
            response = json.loads(result.stdout)
        except ValueError as error:
            raise CompletionError(
                f"{cfg['machine_id']}/{action}: target did not return JSON (exit {result.returncode})"
            ) from error
        require(
            result.returncode == 0 and response.get("ok") is True,
            f"{cfg['machine_id']}/{action}: {response.get('error', result.stderr[-500:])}",
        )
        return response["result"]


def package_payload(path):
    manifest = json.loads((path / "manifest.json").read_text())
    return {
        "manifest": manifest,
        "files": {name: (path / "root" / name).read_text() for name in manifest["files_sha256"]},
    }


def operational_plan(plan, source, planner, suffix, output):
    """Stable namespace and representable quotas; independently re-evaluate the effective plan."""
    from algoos_nodes.resource_runtime import cpu_quota

    effective = copy.deepcopy(plan)
    for machine in effective["machines"]:
        for allocation in machine["allocations"]:
            allocation["node_id"] += "-" + suffix
            require(len(allocation["node_id"]) <= 64, "namespaced node identity is too long")
            quota, period, _ = cpu_quota(allocation["cpu_cores"])
            allocation["cpu_cores"] = quota / period
            allocation["memory_bytes"] = ((allocation["memory_bytes"] + 4095) // 4096) * 4096
    path = output / "effective_plan.json"
    write_json(path, effective)
    command = [str(planner), "evaluate", "--input", str(source), "--plan", str(path)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    require(result.returncode == 0, "effective role quotas do not fit the verified envelope")
    metrics = json.loads(result.stdout)["estimated_metrics"]
    effective["estimated_metrics"] = {k: metrics[k] for k in ("estimated_makespan_ms", "estimated_download_bytes")}
    write_json(path, effective)
    return path


def runtime_signature(packages, roster, probes):
    identity = {
        "nodes": roster["nodes"],
        "control_node_id": roster["control_node_id"],
        "policy": "cache_aware",
        "packages": {k: v["files_sha256"] for k, v in packages.items()},
        "releases": {k: v.get("release_sha256") for k, v in probes.items() if v.get("release_sha256")},
    }
    return digest(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode())


class Coordinator:
    """Control target's durable commit decision fences rollback versus finalization."""

    def __init__(self, config, output, *, transport_factory=Transport, fault=None):
        self.config = config
        self.output = output
        self.factory = transport_factory
        self.fault = fault
        self.events = []
        self.control_id = config["control_machine_id"]

    def event(self, phase, machine=None, detail=None):
        self.events.append({"phase": phase, "machine_id": machine, "detail": detail})
        write_json(self.output / "deployment_events.json", self.events)
        if self.fault:
            self.fault(phase, machine)

    def wait(self, action, clients, tx):
        import time

        deadline = time.monotonic() + self.config["readiness_timeout_s"]
        while True:
            errors = []
            values = {}
            for machine, client in clients.items():
                try:
                    values[machine] = client.call(action, {"transaction_id": tx})
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                    errors.append(str(error))
            if not errors:
                return values
            require(time.monotonic() < deadline, "; ".join(errors))
            time.sleep(0.2)

    def complete_commit(self, clients, tx):
        control = clients[self.control_id]
        for machine, client in clients.items():
            status = client.call("status")
            if status["transaction"] is None:
                decision = control.call("status")["decision"]
                require(decision and status["current"]["signature"] == decision["signature"], "missing commit journal")
                continue
            last = None
            for _ in range(3):
                try:
                    client.call("commit", {"transaction_id": tx})
                    last = None
                    break
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                    last = error
            require(last is None, f"{machine}: committed deployment metadata could not be finalized: {last}")
        self.wait("health", clients, tx)
        control.call("resume", {"transaction_id": tx})
        for client in clients.values():
            if client.call("status")["transaction"]:
                client.call("finish", {"transaction_id": tx})
        return {"status": "applied", "transaction_id": tx, "deployment_executed": True, "ingress_paused": False}

    def recover_pending(self, clients, statuses):
        pending = {machine: value["transaction"] for machine, value in statuses.items() if value["transaction"]}
        if not pending:
            return None
        identities = {value["transaction_id"] for value in pending.values()}
        require(len(identities) == 1, "conflicting unfinished transactions need inspection")
        tx = identities.pop()
        decision = statuses[self.control_id]["decision"]
        active = {machine: clients[machine] for machine in pending}
        if decision and decision.get("transaction_id") == tx and decision.get("decision") == "commit":
            for client in active.values():
                client.call("commit", {"transaction_id": tx})
            self.wait("health", clients, tx)
            clients[self.control_id].call("resume", {"transaction_id": tx})
            for client in active.values():
                client.call("finish", {"transaction_id": tx})
            result = {"status": "previous_commit_completed", "transaction_id": tx}
        else:
            require(self.control_id in active, "unfinished worker transaction has no control journal")
            order = [m for m in active if m != self.control_id] + [self.control_id]
            for machine in order:
                active[machine].call("rollback", {"transaction_id": tx})
            self.wait("restored_health", active, tx)
            active[self.control_id].call("resume", {"transaction_id": tx})
            for client in active.values():
                client.call("release_rollback", {"transaction_id": tx})
            result = {"status": "previous_rollback_completed", "transaction_id": tx}
        self.event("pending_recovered", detail=result)
        return result

    def deploy(self, payloads, signature):
        from uuid import uuid4

        clients = {m: self.factory(self.config["targets"][m]) for m in payloads}
        require(self.control_id in clients, "control target missing from deployment")
        control = clients[self.control_id]
        statuses = {m: c.call("status") for m, c in clients.items()}
        self.recover_pending(clients, statuses)
        statuses = {m: c.call("status") for m, c in clients.items()}
        if all(s["current"]["signature"] == signature and not s["transaction"] for s in statuses.values()):
            try:
                healthy = {m: c.call("health") for m, c in clients.items()}
                self.event("unchanged", detail={"signature": signature})
                return {"status": "unchanged", "deployment_executed": False, "signature": signature, "health": healthy}
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
                self.event("reconcile_lifecycle")
        tx = uuid4().hex
        begun = {}
        decided = False
        try:
            # Controller owns the recovery journal before any worker target begins.
            order = [self.control_id] + [m for m in clients if m != self.control_id]
            for machine in order:
                payload = payloads[machine] | {"transaction_id": tx, "participants": list(clients)}
                clients[machine].call("begin", payload)
                begun[machine] = clients[machine]
                self.event("prepared", machine)
            drain = control.call(
                "quiesce",
                {"transaction_id": tx, "timeout_s": self.config["drain_timeout_s"]},
                timeout=self.config["drain_timeout_s"] + 30,
            )
            self.event("drained", self.control_id, drain)
            for machine in order:
                clients[machine].call("stop", {"transaction_id": tx})
                self.event("stopped", machine)
             for machine in order:
                clients[machine].call("apply", {"transaction_id": tx})
                self.event("files_applied", machine)
            # Workers first; the controller sees ready heartbeats from the new generation.
            start_order = [m for m in clients if m != self.control_id] + [self.control_id]
            for machine in start_order:
                clients[machine].call("start", {"transaction_id": tx})
                self.event("started", machine)
            ready = self.wait("ready", clients, tx)
            self.event("ready", detail=ready)
            control.call("decide", {"transaction_id": tx})
            decided = True
            self.event("commit_decided", self.control_id)
            result = self.complete_commit(clients, tx)
            result.update(signature=signature, ready=ready, drain=drain)
            self.event("applied")
            return result
        except BaseException as error:
            # A lost SSH response must not turn a durable commit into a rollback.
            try:
                final = control.call("status")["decision"]
                decided = decided or bool(
                    final and final.get("transaction_id") == tx and final.get("decision") == "commit"
                )
            except Exception as decision_error:
                return {
                    "status": "decision_unknown",
                    "deployment_executed": bool(begun),
                    "transaction_id": tx,
                    "error": str(error),
                    "recovery_error": str(decision_error),
                    "ingress": "left paused if already gated",
                }
            if decided:
                try:
                    result = self.complete_commit(clients, tx)
                    result["recovered_finalization"] = str(error)
                    return result
                except Exception as finish_error:
                    return {
                        "status": "committed_pending_recovery",
                        "deployment_executed": True,
                        "transaction_id": tx,
                        "error": str(error),
                        "recovery_error": str(finish_error),
                        "ingress": "inspect pause state",
                    }
            failures = []
            order = [m for m in begun if m != self.control_id] + ([self.control_id] if self.control_id in begun else [])
            for machine in order:
                try:
                    begun[machine].call("rollback", {"transaction_id": tx})
                except Exception as rollback_error:
                    failures.append(f"{machine}: {rollback_error}")
            if not failures and begun:
                try:
                    self.wait("restored_health", begun, tx)
                    if self.control_id in begun:
                        control.call("resume", {"transaction_id": tx})
                    for client in begun.values():
                        client.call("release_rollback", {"transaction_id": tx})
                except Exception as rollback_error:
                    failures.append(str(rollback_error))
            result = {
                "status": "rollback_failed" if failures else ("rolled_back" if begun else "failed_before_change"),
                "deployment_executed": bool(begun),
                "transaction_id": tx,
                "error": str(error),
                "rollback_errors": failures,
                "previous_signature": statuses[self.control_id]["current"]["signature"],
                "proposed_signature": signature,
                "ingress_paused": bool(failures),
            }
            self.event(result["status"], detail=result)
            return result
