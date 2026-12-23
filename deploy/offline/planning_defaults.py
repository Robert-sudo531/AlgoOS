"""Deterministic preparation of incomplete role inputs; the C++ validator stays strict."""

from __future__ import annotations

import copy
import json
import math
import re
from decimal import Decimal, DecimalException
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "planning/defaults_policy.json"
MAX_INT = 2**63 - 1
MISSING = object()
UNKNOWN = {"", "unknown", "n/a", "na", "null", "none", "?"}
ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
UNITS = {
    "bytes": {
        "B": 1,
        "byte": 1,
        "bytes": 1,
        "KB": 1000,
        "MB": 1000**2,
        "GB": 1000**3,
        "KiB": 1024,
        "MiB": 1024**2,
        "GiB": 1024**3,
    },
    "ms": {"ms": 1, "s": 1000, "sec": 1000, "min": 60000},
    "seconds": {"ms": Decimal("0.001"), "s": 1, "sec": 1, "min": 60},
    "mbps": {
        "Mbps": 1,
        "mbps": 1,
        "Mbit/s": 1,
        "Gbps": 1000,
        "Gbit/s": 1000,
        "Kbps": Decimal("0.001"),
        "MB/s": 8,
        "GB/s": 8000,
        "KB/s": Decimal("0.008"),
    },
    "cores": {"core": 1, "cores": 1, "vCPU": 1, "核": 1},
    "count": {"cases": 1, "次": 1, "个": 1},
    "number": {},
}


class CompletionError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise CompletionError(message)


def safe(value):
    if value is MISSING:
        return {"absent": True}
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [safe(v) for v in value]
    return value


def read_json(raw: bytes):
    require(len(raw) <= 16 * 1024 * 1024, "input exceeds 16 MiB")

    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result and "\0" not in key, "duplicate or NUL JSON key; input is ambiguous")
            result[key] = value
        return result

    try:
        return json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=pairs,
            parse_int=lambda value: int(value) if len(value.lstrip("-")) <= 19 else Decimal(value),
        )
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CompletionError(f"cannot interpret JSON input: {error}") from error


def absent(value):
    return value is MISSING or value is None or (isinstance(value, str) and value.strip().lower() in UNKNOWN)


def quantity(value, unit, *, integer=False, minimum=0, maximum=MAX_INT, exclusive=False):
    require(type(value) in (int, float, str, Decimal), "number required; boolean is not numeric")
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*[^\d]*", text):
            text = text.replace(",", "")
        match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\d]*)", text)
        require(match is not None, "unrecognised numeric text")
        number, suffix = match.groups()
        suffix = suffix.strip()
        require(not suffix or suffix in UNITS[unit], f"unsupported or ambiguous {unit} unit: {suffix}")
        factor = UNITS[unit].get(suffix, 1)
    else:
        number, factor = str(value), 1
    try:
        number = Decimal(number) * Decimal(str(factor))
        require(
            number.is_finite() and (number > minimum if exclusive else number >= minimum) and number <= maximum,
            "numeric value outside supported range",
        )
        require(not integer or number == number.to_integral_value(), "integer quantity required")
        return int(number) if integer else float(number)
    except DecimalException as error:
        raise CompletionError("invalid numeric quantity") from error


def load_policy(path: Path | None = None):
    base = read_json(POLICY_PATH.read_bytes())
    changes = []
    if path is None:
        return base, changes
    try:
        override = read_json(path.read_bytes())
        require(isinstance(override, dict), "default policy override must be an object")
    except (OSError, ValueError) as error:
        return base, [{"path": "/policy", "action": "builtin_policy_fallback", "reason": str(error)}]

    def merge(target, patch, prefix=""):
        for key, value in patch.items():
            at = prefix + "/" + key
            if key not in target:
                changes.append({"path": at, "action": "unknown_policy_key_ignored"})
                continue
            old = target[key]
            try:
                if isinstance(old, dict):
                    require(isinstance(value, dict), "policy section must be an object")
                    merge(old, value, at)
                    continue
                if key in {"kind", "version"}:
                    require(type(value) is type(old) and value == old, "unsupported defaults policy version")
                elif isinstance(old, (int, float)):
                    zero_ok = key in {
                        "cache_bytes",
                        "reserved_cpu_cores",
                        "reserved_memory_bytes",
                        "rtt_ms",
                        "expected_submissions",
                        "seed",
                        "iterations",
                        "cpu_ms",
                        "input_bytes_per_case",
                        "output_bytes_per_case",
                        "answer_bytes_per_case",
                    }
                    maximum = {"seed": 2**32 - 1, "iterations": 5000, "budget": 512, "timeout_s": 300}.get(key, MAX_INT)
                    value = quantity(
                        value,
                        "number",
                        integer=key
                        in {
                            "cpu_cores",
                            "memory_bytes",
                            "cache_bytes",
                            "reserved_memory_bytes",
                            "test_case_count",
                            "expected_submissions",
                            "input_bytes_per_case",
                            "output_bytes_per_case",
                            "memory_limit_bytes",
                            "source_bytes",
                            "binary_bytes",
                            "answer_bytes_per_case",
                            "checker_bytes",
                            "seed",
                            "iterations",
                            "budget",
                        },
                        minimum=0.1 if key == "timeout_s" else 0,
                        exclusive=not zero_ok and key != "timeout_s",
                        maximum=maximum,
                    )
                else:
                    require(
                        isinstance(value, str) and 0 < len(value) <= 180 and "\0" not in value, "invalid policy text"
                    )
                    if key == "algorithm":
                        require(value in {"greedy", "anneal"}, "unknown solver algorithm")
                    if key == "judge_mode":
                        require(value in {"normal", "special"}, "unknown default judge mode")
                    if key == "arrival_pattern":
                        require(value in {"batch", "uniform"}, "unknown default arrival pattern")
                    if key == "cache_state":
                        require(value == "cold", "only cold-cache scenarios are currently supported")
                target[key] = value
                changes.append({"path": at, "action": "policy_override", "value": safe(value)})
            except CompletionError as error:
                changes.append(
                    {"path": at, "action": "invalid_policy_value_ignored", "value": safe(value), "reason": str(error)}
                )

    merge(base, override)
    return base, changes


class Completer:
    def __init__(self, policy, *, compact=False):
        self.policy = policy
        self.compact = compact
        self.changes = []

    def record(self, path, before, after, action, reason):
        self.changes.append(
            {
                "path": path,
                "original": safe(before),
                "value": safe(after),
                "action": action,
                "reason": reason,
                "policy_id": self.policy["policy_id"],
            }
        )

    def obj(self, value, path, allowed):
        if absent(value):
            self.record(path, value, {}, "object_defaulted", "missing group expanded before field completion")
            return {}
        if not isinstance(value, dict) and path.rsplit("/", 1)[-1] in {
            "network",
            "reserved_resources",
            "workload",
            "limits",
            "costs",
            "artifacts",
            "size_parameters",
            "compile",
            "eval",
            "special",
        }:
            self.record(
                path, value, {}, "invalid_group_defaulted", "invalid group replaced before completing its fields"
            )
            return {}
        require(isinstance(value, dict), f"{path}: expected an object; cannot infer field ownership")
        unknown = set(value) - set(allowed)
        require(not unknown, f"{path}: unknown fields {sorted(unknown)}; check spelling instead of losing constraints")
        return copy.deepcopy(value)

    def num(
        self, obj, key, default, path, *, unit="number", integer=False, minimum=0, exclusive=False, maximum=MAX_INT
    ):
        old = obj.get(key, MISSING)
        at = path + "/" + key
        try:
            require(not absent(old), "value is missing")
            value = quantity(old, unit, integer=integer, minimum=minimum, exclusive=exclusive, maximum=maximum)
            if type(old) is not type(value) or old != value:
                self.record(at, old, value, "numeric_normalized", "explicit numeric/unit conversion")
        except CompletionError as error:
            value = quantity(default, "number", integer=integer, minimum=minimum, exclusive=exclusive, maximum=maximum)
            self.record(at, old, value, "defaulted" if absent(old) else "invalid_value_defaulted", str(error))
        obj[key] = value
        return value

    def text(self, obj, key, default, path, *, maximum=180, nullable=False):
        old = obj.get(key, MISSING)
        if nullable and old is None:
            return
        if absent(old) or not isinstance(old, str):
            value = str(default).replace("\0", "").strip()[:maximum] or "estimated"
            self.record(path + "/" + key, old, value, "text_defaulted", "missing or invalid descriptive text")
        else:
            value = old.replace("\0", "").strip()[:maximum] or default
            if value != old:
                self.record(path + "/" + key, old, value, "text_normalized", "whitespace/NUL/length normalised")
        obj[key] = value

    def identifier(self, obj, key, path, default=None):
        old = obj.get(key, MISSING)
        if absent(old) and default:
            obj[key] = default
            self.record(
                path + "/" + key,
                old,
                default,
                "identity_assumed",
                "placeholder problem identity for offline estimation",
            )
            return default
        value = str(old).strip() if type(old) in (str, int) else ""
        require(
            ID.fullmatch(value) is not None,
            f"{path}/{key}: provide a unique identifier (machine identity cannot be guessed)",
        )
        obj[key] = value
        if type(old) is not str or old != value:
            self.record(path + "/" + key, old, value, "identity_normalized", "unambiguous identifier conversion")
        return value

    def roles(self, value, path, choices):
        original = value
        if isinstance(value, str):
            value = re.split(r"[,|\s]+", value.strip())
        require(isinstance(value, list), f"{path}: role list required")
        aliases = {
            "compiler": "compile",
            "evaluation": "eval",
            "checker": "special",
            "controller": "control",
            "storage": "data",
        }
        result = []
        for role in value:
            require(isinstance(role, str), f"{path}: invalid role value")
            role = aliases.get(role.strip().lower(), role.strip().lower())
            require(role in choices, f"{path}: unsupported role {role}")
            if role not in result:
                result.append(role)
        if original != result:
            self.record(path, original, result, "roles_normalized", "role aliases/list spelling and exact duplicates")
        return result

    def complete(self, raw):
        data = self.obj(
            raw,
            "",
            {"kind", "version", "description", "reference_cpu", "runtime_policy", "machines", "problems", "workload"},
        )
        for key, expected in (("kind", "role_planning_input"), ("version", 2)):
            old = data.get(key, MISSING)
            require(absent(old) or (type(old) is type(expected) and old == expected), f"unsupported {key}: {old}")
            if absent(old):
                self.record("/" + key, old, expected, "header_defaulted", "v2 role-input header")
            data[key] = expected
        self.text(data, "description", "Autocompleted offline role-planning scenario", "", maximum=500)
        self.text(data, "reference_cpu", "Estimated reference single core, cpu_score=1; calibration pending", "")
        if data.get("runtime_policy") != "cache_aware":
            self.record(
                "/runtime_policy",
                data.get("runtime_policy", MISSING),
                "cache_aware",
                "policy_normalized",
                "new role planning uses cache_aware",
            )
            data["runtime_policy"] = "cache_aware"
        require(
            isinstance(data.get("machines"), list) and 1 <= len(data["machines"]) <= 4096,
            "/machines: provide at least one machine_id; the machine topology cannot be inferred",
        )
        machines = []
        ids = set()
        unspecified_fixed = []
        unspecified_allowed = []
        machine_defaults = self.policy["machine"]
        for i, item in enumerate(data["machines"]):
            path = f"/machines/{i}"
            m = self.obj(
                item,
                path,
                {
                    "machine_id",
                    "cpu_cores",
                    "cpu_score",
                    "memory_bytes",
                    "cache_bytes",
                    "network",
                    "reserved_resources",
                    "fixed_roles",
                    "allowed_roles",
                },
            )
            name = self.identifier(m, "machine_id", path)
            require(name not in ids, f"{path}/machine_id: duplicate machine identity {name}")
            ids.add(name)
            for key, unit, integer, positive in [
                ("cpu_cores", "cores", True, True),
                ("cpu_score", "number", False, True),
                ("memory_bytes", "bytes", True, True),
                ("cache_bytes", "bytes", True, False),
            ]:
                self.num(m, key, machine_defaults[key], path, unit=unit, integer=integer, exclusive=positive)
            net = self.obj(m.get("network", MISSING), path + "/network", {"bandwidth_mbps", "rtt_ms"})
            self.num(
                net,
                "bandwidth_mbps",
                machine_defaults["bandwidth_mbps"],
                path + "/network",
                unit="mbps",
                exclusive=True,
            )
            self.num(net, "rtt_ms", machine_defaults["rtt_ms"], path + "/network", unit="ms")
            m["network"] = net
            reserve = self.obj(
                m.get("reserved_resources", MISSING), path + "/reserved_resources", {"cpu_cores", "memory_bytes"}
            )
            self.num(
                reserve,
                "cpu_cores",
                min(machine_defaults["reserved_cpu_cores"], m["cpu_cores"] / 4),
                path + "/reserved_resources",
                unit="cores",
            )
            self.num(
                reserve,
                "memory_bytes",
                min(machine_defaults["reserved_memory_bytes"], m["memory_bytes"] // 8),
                path + "/reserved_resources",
                unit="bytes",
                integer=True,
            )
            for key, headroom in (("cpu_cores", 1), ("memory_bytes", machine_defaults["memory_bytes"])):
                was_estimated = any(
                    c["path"] == path + "/" + key and c["action"] in {"defaulted", "invalid_value_defaulted"}
                    for c in self.changes
                )
                if was_estimated and reserve[key] >= m[key]:
                    value = math.ceil(reserve[key]) + headroom
                    require(value <= MAX_INT, path + ": reservation leaves no representable capacity")
                    self.record(
                        path + "/" + key,
                        m[key],
                        value,
                        "assumed_capacity_reconciled",
                        "unknown capacity estimate adjusted around a supplied reservation; verify actual host",
                    )
                    m[key] = value
            require(
                reserve["cpu_cores"] <= m["cpu_cores"] and reserve["memory_bytes"] <= m["memory_bytes"],
                f"{path}: provided reservation exceeds known machine capacity; capacity was not enlarged",
            )
            m["reserved_resources"] = reserve
            if absent(m.get("fixed_roles", MISSING)):
                unspecified_fixed.append(i)
                m["fixed_roles"] = []
            else:
                m["fixed_roles"] = self.roles(m["fixed_roles"], path + "/fixed_roles", {"control", "data"})
            if absent(m.get("allowed_roles", MISSING)):
                unspecified_allowed.append(i)
            else:
                m["allowed_roles"] = self.roles(
                    m["allowed_roles"], path + "/allowed_roles", {"compile", "eval", "special"}
                )
            machines.append(m)
        for role in ("control", "data"):
            found = [i for i, m in enumerate(machines) if role in m["fixed_roles"]]
            require(len(found) <= 1, f"multiple fixed {role} identities; cannot choose which machine to move")
            if not found:
                candidates = sorted(unspecified_fixed, key=lambda i: (role not in machines[i]["machine_id"].lower(), i))
                require(
                    candidates,
                    f"fixed {role} is absent and all fixed_roles were supplied; specify its location",
                )
                i = candidates[0]
                machines[i]["fixed_roles"].append(role)
                self.record(
                    f"/machines/{i}/fixed_roles",
                    raw["machines"][i].get("fixed_roles", MISSING),
                    machines[i]["fixed_roles"][:],
                    "infrastructure_assumed",
                    "fixed location inferred from machine identity/order; verify against inventory",
                )
        for i in unspecified_fixed:
            if not machines[i]["fixed_roles"]:
                self.record(f"/machines/{i}/fixed_roles", MISSING, [], "defaulted", "no fixed infrastructure assigned")
        for i in unspecified_allowed:
            roles = [] if machines[i]["fixed_roles"] else ["compile", "eval", "special"]
            machines[i]["allowed_roles"] = roles
        if not any(m["allowed_roles"] for m in machines) and unspecified_allowed:
            machines[unspecified_allowed[0]]["allowed_roles"] = ["compile", "eval", "special"]
        for i in unspecified_allowed:
            self.record(
                f"/machines/{i}/allowed_roles",
                raw["machines"][i].get("allowed_roles", MISSING),
                machines[i]["allowed_roles"],
                "defaulted",
                "allow execution on unassigned hosts; co-locate when it is the only inferred option",
            )
        data["machines"] = machines
        w = self.obj(
            data.get("workload", MISSING), "/workload", {"problem_count", "arrival_pattern", "window_ms", "cache_state"}
        )
        problems = data.get("problems", [])
        if absent(problems):
            problems = []
        require(isinstance(problems, list), "/problems: profile list required")
        self.num(w, "problem_count", max(1, len(problems)), "/workload", integer=True, exclusive=True)
        require(
            w["problem_count"] <= 100000 and len(problems) <= 100000, "problem count exceeds supported input bounds"
        )
        if w["problem_count"] < len(problems):
            self.record(
                "/workload/problem_count",
                w["problem_count"],
                len(problems),
                "count_reconciled",
                "provided profile list determines its own size",
            )
            w["problem_count"] = len(problems)
        require(
            w["problem_count"] - len(problems) <= 256,
            "too many absent problem identities; provide profiles or a smaller explicit scenario",
        )
        while len(problems) < w["problem_count"]:
            problems.append({})
        self.complete_problems(data, problems)
        for key, choices in [("arrival_pattern", {"batch", "uniform"}), ("cache_state", {"cold"})]:
            if w.get(key) not in choices:
                self.record(
                    "/workload/" + key,
                    w.get(key, MISSING),
                    self.policy["workload"][key],
                    "defaulted",
                    "use supported deterministic workload scenario",
                )
                w[key] = self.policy["workload"][key]
        if w["arrival_pattern"] == "batch":
            if w.get("window_ms", MISSING) is not None:
                self.record(
                    "/workload/window_ms",
                    w.get("window_ms", MISSING),
                    None,
                    "not_applicable",
                    "batch arrivals have no window",
                )
            w["window_ms"] = None
        else:
            self.num(w, "window_ms", self.policy["workload"]["window_ms"], "/workload", unit="ms", exclusive=True)
        data["workload"] = w
        schema = json.loads((ROOT / "planning/schemas/role_input_v2.schema.json").read_text())
        error = next(Draft202012Validator(schema).iter_errors(data), None)
        require(error is None, f"completed input failed schema validation: {error.message if error else ''}")
        return data

    def complete_problems(self, data, problems):
        defaults = self.policy["problem"]
        result = []
        ids = set()
        supplied_ids = {
            str(p["problem_id"]).strip()
            for p in problems
            if isinstance(p, dict) and type(p.get("problem_id")) in (str, int) and not absent(p["problem_id"])
        }
        for i, item in enumerate(problems):
            path = f"/problems/{i}"
            p = self.obj(
                item,
                path,
                {
                    "problem_id",
                    "judge_mode",
                    "test_case_count",
                    "expected_submissions",
                    "size_parameters",
                    "input_bytes_per_case",
                    "output_bytes_per_case",
                    "time_complexity",
                    "space_complexity",
                    "limits",
                    "costs",
                    "artifacts",
                },
            )
            placeholder = f"problem-default-{i + 1}"
            suffix = 2
            while placeholder in ids or placeholder in supplied_ids:
                placeholder = f"problem-default-{i + 1}-{suffix}"
                suffix += 1
            name = self.identifier(p, "problem_id", path, default=placeholder)
            require(name not in ids, f"{path}: duplicate problem identity {name}")
            ids.add(name)
            mode = p.get("judge_mode", MISSING)
            if absent(mode):
                mode = defaults["judge_mode"]
                self.record(
                    path + "/judge_mode",
                    p.get("judge_mode", MISSING),
                    mode,
                    "defaulted",
                    "normal unless special mode is supplied",
                )
            mode = {"common": "normal", "acm": "normal", "spj": "special"}.get(
                str(mode).strip().lower(), str(mode).strip().lower()
            )
            require(mode in {"normal", "special"}, f"{path}/judge_mode: unrecognised judge semantics")
            p["judge_mode"] = mode
            for key, unit, positive in [
                ("test_case_count", "count", True),
                ("expected_submissions", "count", False),
                ("input_bytes_per_case", "bytes", False),
                ("output_bytes_per_case", "bytes", False),
            ]:
                self.num(p, key, defaults[key], path, unit=unit, integer=True, exclusive=positive)
            sizes = self.obj(
                p.get("size_parameters", MISSING),
                path + "/size_parameters",
                p["size_parameters"].keys() if isinstance(p.get("size_parameters"), dict) else [],
            )
            for key in list(sizes):
                require(
                    re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", key) is not None,
                    f"{path}: invalid size-parameter identity",
                )
                if absent(sizes[key]):
                    sizes[key] = None
                else:
                    self.num(sizes, key, 0, path + "/size_parameters")
            p["size_parameters"] = sizes
            for key in ("time_complexity", "space_complexity"):
                self.text(p, key, "unknown (cost estimates used)", path, maximum=256, nullable=True)
            limits = self.obj(p.get("limits", MISSING), path + "/limits", {"time_ms", "memory_bytes"})
            self.num(limits, "time_ms", defaults["time_limit_ms"], path + "/limits", unit="ms", exclusive=True)
            self.num(
                limits,
                "memory_bytes",
                defaults["memory_limit_bytes"],
                path + "/limits",
                unit="bytes",
                integer=True,
                exclusive=True,
            )
            p["limits"] = limits
            costs = self.obj(p.get("costs", MISSING), path + "/costs", {"compile", "eval", "special"})
            for role in ("compile", "eval", "special"):
                if role == "special" and mode == "normal":
                    if costs.get(role, MISSING) is not None:
                        self.record(
                            path + "/costs/special",
                            costs.get(role, MISSING),
                            None,
                            "not_applicable",
                            "normal problem has no checker workload",
                        )
                    costs[role] = None
                    continue
                cost = self.obj(costs.get(role, MISSING), path + "/costs/" + role, {"cpu_ms", "memory_bytes", "source"})
                values = self.policy["costs"][role]
                self.num(cost, "cpu_ms", values["cpu_ms"], path + "/costs/" + role, unit="ms")
                memory = (
                    min(self.policy["compact_costs"][role]["memory_bytes"], values["memory_bytes"])
                    if self.compact
                    else values["memory_bytes"]
                )
                self.num(
                    cost, "memory_bytes", memory, path + "/costs/" + role, unit="bytes", integer=True, exclusive=True
                )
                self.text(
                    cost,
                    "source",
                    f"{self.policy['policy_id']}: {'compact' if self.compact else 'baseline'} estimates",
                    path + "/costs/" + role,
                )
                costs[role] = cost
            p["costs"] = costs
            artifacts = self.obj(
                p.get("artifacts", MISSING),
                path + "/artifacts",
                {"source_bytes", "binary_bytes", "answer_bytes_per_case", "checker_bytes", "source"},
            )
            for key in ("source_bytes", "binary_bytes", "answer_bytes_per_case", "checker_bytes"):
                if key == "checker_bytes" and mode == "normal":
                    if artifacts.get(key, MISSING) is not None:
                        self.record(
                            path + "/artifacts/" + key,
                            artifacts.get(key, MISSING),
                            None,
                            "not_applicable",
                            "normal problem needs no checker object",
                        )
                    artifacts[key] = None
                    continue
                default = (
                    p["output_bytes_per_case"] if key == "answer_bytes_per_case" else self.policy["artifacts"][key]
                )
                self.num(
                    artifacts,
                    key,
                    default,
                    path + "/artifacts",
                    unit="bytes",
                    integer=True,
                    exclusive=key != "answer_bytes_per_case",
                )
            self.text(artifacts, "source", f"{self.policy['policy_id']}: object-size estimates", path + "/artifacts")
            p["artifacts"] = artifacts
            result.append(p)
        data["problems"] = result
