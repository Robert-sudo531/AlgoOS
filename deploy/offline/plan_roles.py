"""R1 automatic input completion and bounded offline solving; R2 deployment is separate."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from jsonschema import Draft202012Validator

from deploy.offline.planning_defaults import (
    MISSING,
    ROOT,
    Completer,
    CompletionError,
    load_policy,
    read_json,
    require,
)


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    pending = path.with_name(path.name + ".pending")
    pending.write_bytes(raw)
    pending.replace(path)
    return raw


def solver_options(policy, supplied=None):
    supplied = dict(supplied or {})
    require(not set(supplied) - set(policy["solver"]), "unknown solver option")
    converter = Completer(policy)
    options = {}
    for key, maximum, integer, minimum in [
        ("seed", 2**32 - 1, True, 0),
        ("iterations", 5000, True, 0),
        ("budget", 512, True, 1),
        ("timeout_s", 300, False, 0.1),
    ]:
        options[key] = supplied.get(key, MISSING)
        converter.num(
            options,
            key,
            policy["solver"][key],
            "/solver",
            unit="seconds" if key == "timeout_s" else "count",
            integer=integer,
            minimum=minimum,
        )
        if options[key] > maximum:
            converter.record("/solver/" + key, options[key], maximum, "parameter_capped", "bounded search parameter")
            options[key] = maximum
    old = supplied.get("algorithm", policy["solver"]["algorithm"])
    chosen = {"sa": "anneal", "simulated_annealing": "anneal"}.get(str(old).strip().lower(), str(old).strip().lower())
    if chosen not in {"greedy", "anneal"}:
        chosen = policy["solver"]["algorithm"]
    options["algorithm"] = chosen
    if chosen != old:
        converter.record("/solver/algorithm", old, chosen, "parameter_defaulted", "supported offline algorithm")
    return options, converter.changes


def find_planner(provided, adjustments):
    candidates = [Path(provided)] if provided else []
    if os.environ.get("ALGOOS_PLANNER_BINARY"):
        candidates.append(Path(os.environ["ALGOOS_PLANNER_BINARY"]))
    candidates += [
        ROOT / "build/planning/algoos-plan",
        ROOT / "build/plan/algoos-plan",
        ROOT / "build/role_offline/planning/algoos-plan",
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            if provided and candidate != Path(provided):
                adjustments.append({"path": "/planner", "action": "planner_path_fallback", "value": str(candidate)})
            return candidate.resolve()
    raise CompletionError("no executable algoos-plan found; build it or supply --planner")


class Run:
    def __init__(self, output):
        output = Path(output).resolve()
        output.mkdir(parents=True, exist_ok=True)
        self.path = output / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_auto_roles_" + uuid4().hex[:8])
        self.path.mkdir(mode=0o700)
        self.manifest = {
            "kind": "automatic_role_planning_run",
            "version": 1,
            "phase": "R1",
            "status": "RUNNING",
            "deployment_executed": False,
            "R2_report_and_automatic_deployment": "not implemented in this batch",
            "attempts": [],
            "fallbacks": [],
        }
        self.schema = Draft202012Validator(
            json.loads((ROOT / "planning/schemas/role_output_v2.schema.json").read_text())
        )
        self.save()

    def save(self):
        write_json(self.path / "manifest.json", self.manifest)

    def command(self, planner, words, timeout, label):
        folder = self.path / "attempts" / f"{len(self.manifest['attempts']):03d}_{label}"
        folder.mkdir(parents=True)
        command = [str(planner), *map(str, words)]
        started = time.monotonic()
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
            stdout, stderr, code = result.stdout, result.stderr, result.returncode
            category = "completed"
        except subprocess.TimeoutExpired as error:
            stdout, stderr, code = error.stdout or b"", error.stderr or b"", None
            category = "timeout"
        except OSError as error:
            stdout, stderr, code = b"", str(error).encode(), None
            category = "launch_error"
        (folder / "stdout.txt").write_bytes(stdout)
        (folder / "stderr.txt").write_bytes(stderr)
        record = {
            "command": command,
            "category": category,
            "returncode": code,
            "elapsed_seconds": round(time.monotonic() - started, 6),
            "logs": str(folder.relative_to(self.path)),
        }
        self.manifest["attempts"].append(record)
        self.save()
        try:
            body = read_json(stdout)
        except ValueError:
            body = {
                "status": category if code is None else "invalid_response",
                "error": stderr.decode("utf-8", errors="replace")[-1000:],
            }
        if not isinstance(body, dict):
            body = {"status": "invalid_response"}
        return body, record

    def candidate(self, planner, source, options, algorithm, budget, label):
        report = self.path / "search_reports" / (label + ".json")
        report.parent.mkdir(exist_ok=True)
        args = ["roles-" + algorithm, "--input", source, "--report", report]
        if algorithm == "greedy":
            args += ["--budget", budget]
        else:
            args += ["--greedy-budget", budget, "--seed", options["seed"], "--iterations", options["iterations"]]
        body, record = self.command(planner, args, options["timeout_s"], label)
        if record["returncode"] != 0 or body.get("status") != "ready":
            return None, body
        try:
            self.schema.validate(body)
            require(
                body["input_sha256"] == digest(source.read_bytes()),
                "planner input fingerprint differs from completed input",
            )
            path = self.path / "candidates" / (label + ".json")
            write_json(path, body)
            for verb, expected in [("inspect", "model_ready"), ("evaluate", "evaluated")]:
                checked, check_record = self.command(
                    planner, [verb, "--input", source, "--plan", path], options["timeout_s"], label + "_" + verb
                )
                require(
                    check_record["returncode"] == 0 and checked.get("status") == expected, verb + " rejected candidate"
                )
                if verb == "evaluate":
                    for key, value in body["estimated_metrics"].items():
                        require(
                            math.isclose(value, checked["estimated_metrics"][key], rel_tol=1e-9, abs_tol=1e-8),
                            "candidate predictions differ from independent evaluation",
                        )
        except (ValueError, KeyError, TypeError) as error:
            return None, {"status": "candidate_rejected", "error": str(error)}
        except Exception as error:
            # jsonschema errors are separate classes; a malformed native response must never become ready.
            return None, {"status": "candidate_rejected", "error": str(error)}
        return body, body


def plan_roles(input_path, output, *, planner=None, policy_path=None, options=None):
    run = Run(output)
    try:
        raw = Path(input_path).read_bytes()
        (run.path / "input.original.json").write_bytes(raw)
        original = read_json(raw)
        require(isinstance(original, dict), "role input must be a JSON object")
        policy, policy_notes = load_policy(Path(policy_path) if policy_path else None)
        settings, parameter_notes = solver_options(policy, options)
        adjustments = policy_notes + parameter_notes
        write_json(run.path / "defaults_policy.json", policy)
        binary = find_planner(planner, adjustments)
        run.manifest.update(
            original_input_sha256=digest(raw),
            policy_id=policy["policy_id"],
            policy_sha256=digest((run.path / "defaults_policy.json").read_bytes()),
            planner=str(binary),
            planner_sha256=digest(binary.read_bytes()),
            options=settings,
            parameter_adjustments=adjustments,
        )
        chosen = None
        greedy = None
        completion = None
        last_failure = None
        for compact in (False, True):
            engine = Completer(policy, compact=compact)
            source = run.path / "inputs" / ("compact.json" if compact else "baseline.json")
            try:
                completed = engine.complete(original)
            finally:
                write_json(source.with_suffix(".changes.json"), engine.changes)
                run.manifest.setdefault("input_profiles", []).append(
                    {
                        "profile": "compact" if compact else "baseline",
                        "changes": str(source.with_suffix(".changes.json").relative_to(run.path)),
                    }
                )
                run.save()
            if (
                compact
                and completion is not None
                and all(
                    p["costs"][role] == old["costs"][role]
                    or (
                        p["costs"][role] is not None
                        and old["costs"][role] is not None
                        and p["costs"][role]["memory_bytes"] == old["costs"][role]["memory_bytes"]
                    )
                    for p, old in zip(completed["problems"], completion["problems"], strict=True)
                    for role in ("compile", "eval", "special")
                )
            ):
                break
            completion = completed
            write_json(source, completed)
            write_json(source.with_suffix(".changes.json"), engine.changes)
            for budget in dict.fromkeys((settings["budget"], 1)):
                label = ("compact" if compact else "baseline") + "_greedy_" + str(budget)
                greedy, failure = run.candidate(binary, source, settings, "greedy", budget, label)
                if greedy is not None:
                    chosen = greedy
                    break
                last_failure = failure
                run.manifest["fallbacks"].append(
                    {
                        "stage": label,
                        "result": failure.get("status", "unknown"),
                        "reason": failure.get("error") or failure.get("diagnostics", []),
                    }
                )
                run.save()
                if failure.get("status") == "infeasible":
                    break
            if chosen is not None:
                if compact:
                    run.manifest["fallbacks"].append(
                        {
                            "stage": "compact_estimated_memory",
                            "reason": "baseline estimates failed; only unspecified cost-memory estimates changed",
                        }
                    )
                if settings["algorithm"] == "anneal":
                    anneal, failure = run.candidate(
                        binary,
                        source,
                        settings,
                        "anneal",
                        settings["budget"],
                        ("compact" if compact else "baseline") + "_anneal",
                    )
                    if (
                        anneal is not None
                        and anneal["estimated_metrics"]["estimated_makespan_ms"]
                        <= greedy["estimated_metrics"]["estimated_makespan_ms"] + 1e-8
                    ):
                        chosen = anneal
                    else:
                        run.manifest["fallbacks"].append(
                            {
                                "stage": "keep_validated_greedy",
                                "reason": failure.get("status", "anneal did not improve the baseline"),
                            }
                        )
                write_json(run.path / "input.completed.json", completed)
                write_json(
                    run.path / "normalization.json",
                    {
                        "policy_id": policy["policy_id"],
                        "profile": "compact" if compact else "baseline",
                        "changes": engine.changes,
                        "original_input_sha256": digest(raw),
                        "completed_input_sha256": digest((run.path / "input.completed.json").read_bytes()),
                    },
                )
                write_json(run.path / "deployment_plan.json", chosen)
                estimated = [
                    x["path"] for x in engine.changes if "defaulted" in x["action"] or "assumed" in x["action"]
                ]
                run.manifest.update(
                    status="ready",
                    selected_algorithm=chosen["algorithm"],
                    completed_input_sha256=digest((run.path / "input.completed.json").read_bytes()),
                    configuration_input_file="input.completed.json",
                    selected_plan="deployment_plan.json",
                    estimated_or_defaulted_fields=estimated,
                    automatic_resource_verification_required=any(p.startswith("/machines/") for p in estimated),
                    normalization="normalization.json",
                )
                break
        if chosen is None:
            summary = {
                key: last_failure[key]
                for key in ("status", "error", "diagnostics")
                if last_failure and key in last_failure
            }
            raise CompletionError(
                "no validated role plan after bounded recovery; " + json.dumps(summary, ensure_ascii=False)
            )
    except Exception as error:
        run.manifest.update(
            status="failed",
            error={
                "type": type(error).__name__,
                "message": str(error),
                "next_action": "check identities, fixed locations and budgets; inspect attempts/default records",
            },
        )
    run.save()
    return {
        "status": run.manifest["status"],
        "output": str(run.path),
        "selected_algorithm": run.manifest.get("selected_algorithm"),
        "error": run.manifest.get("error"),
        "deployment_executed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "work/planning/auto")
    parser.add_argument("--planner", type=Path)
    parser.add_argument("--defaults-policy", type=Path)
    for option in ("algorithm", "seed", "iterations", "budget", "timeout-s"):
        parser.add_argument("--" + option)
    args = parser.parse_args()
    options = {
        key: value
        for key in ("algorithm", "seed", "iterations", "budget", "timeout_s")
        if (value := getattr(args, key)) is not None
    }
    try:
        receipt = plan_roles(
            args.input, args.output, planner=args.planner, policy_path=args.defaults_policy, options=options
        )
    except (OSError, ValueError) as error:
        receipt = {"status": "failed", "error": str(error), "deployment_executed": False}
    print(json.dumps(receipt, ensure_ascii=False))
    return 0 if receipt["status"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
