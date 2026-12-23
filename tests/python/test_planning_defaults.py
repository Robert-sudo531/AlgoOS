"""Incomplete role inputs, unit conversions and bounded recovery against the real planner."""

from __future__ import annotations

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest

from deploy.offline.plan_roles import digest, plan_roles, solver_options
from deploy.offline.planning_defaults import ROOT, Completer, CompletionError, load_policy, quantity, read_json


@pytest.fixture
def original():
    return json.loads((ROOT / "planning/examples/role_input_evaluation.json").read_text())


@pytest.fixture
def policy():
    return load_policy()[0]


@pytest.fixture(scope="module")
def planner():
    path = Path(os.environ.get("ALGOOS_PLANNER_BINARY", ROOT / "build/planning/algoos-plan"))
    if not path.is_file():
        pytest.skip("build planner or set ALGOOS_PLANNER_BINARY")
    return path.resolve()


def complete(data, policy, **kwargs):
    engine = Completer(policy, **kwargs)
    return engine.complete(data), engine.changes


@pytest.mark.parametrize(
    "value,unit,expected",
    [
        ("256 MiB", "bytes", 268435456),
        ("1.5 GiB", "bytes", 1610612736),
        ("256 MB", "bytes", 256000000),
        ("1,024 KB", "bytes", 1024000),
        ("1 Gbps", "mbps", 1000),
        ("12.5 MB/s", "mbps", 100),
        ("2 s", "ms", 2000),
        ("0 ms", "ms", 0),
        ("1 min", "seconds", 60),
        ("4 cores", "cores", 4),
        ("1e3", "count", 1000),
        ("2.0", "count", 2),
        ("0", "number", 0),
    ],
)
def test_explicit_units(value, unit, expected):
    assert quantity(value, unit) == expected


@pytest.mark.parametrize("value", [True, False, float("nan"), float("inf"), "1.2 potatoes", "1,5 MiB"])
def test_uninterpretable_numbers_are_not_silently_coerced(value):
    with pytest.raises(CompletionError):
        quantity(value, "bytes")


@pytest.mark.parametrize("value", [None, "", "  ", "unknown", "N/A", -1, True, "bad", "inf", float("inf")])
def test_missing_or_invalid_numeric_values_default(original, policy, value):
    original["machines"][2]["memory_bytes"] = value
    result, changes = complete(original, policy)
    assert result["machines"][2]["memory_bytes"] == policy["machine"]["memory_bytes"]
    assert any(c["path"] == "/machines/2/memory_bytes" and "defaulted" in c["action"] for c in changes)


def test_complete_valid_input_preserves_all_values(original, policy):
    saved = copy.deepcopy(original)
    result, changes = complete(original, policy)
    assert original == saved and result == original
    assert not any("defaulted" in c["action"] or "assumed" in c["action"] for c in changes)


def test_legal_zero_is_preserved(original, policy):
    for m in original["machines"]:
        m["cache_bytes"] = 0
        m["reserved_resources"] = {"cpu_cores": 0, "memory_bytes": 0}
        m["network"]["rtt_ms"] = 0
    p = original["problems"][0]
    p.update(expected_submissions=0, input_bytes_per_case=0, output_bytes_per_case=0)
    p["costs"]["eval"]["cpu_ms"] = 0
    p["artifacts"]["answer_bytes_per_case"] = 0
    result, _ = complete(original, policy)
    assert result == original


def test_minimal_one_host(policy):
    raw = {"machines": [{"machine_id": "host"}], "problems": [{"problem_id": "sum"}]}
    result, changes = complete(raw, policy)
    assert result["machines"][0]["fixed_roles"] == ["control", "data"]
    assert result["machines"][0]["allowed_roles"] == ["compile", "eval", "special"]
    assert result["workload"]["problem_count"] == 1 and changes
    assert raw == {"machines": [{"machine_id": "host"}], "problems": [{"problem_id": "sum"}]}


@pytest.mark.parametrize("group", ["network", "reserved_resources"])
def test_invalid_nested_group_can_be_rebuilt(original, policy, group):
    original["machines"][2][group] = "unavailable"
    result, changes = complete(original, policy)
    assert isinstance(result["machines"][2][group], dict)
    assert any(c["action"] == "invalid_group_defaulted" for c in changes)


def test_numeric_strings_and_role_aliases(original, policy):
    original["machines"][2].update(
        cpu_cores="3 cores", memory_bytes="4 GiB", allowed_roles="compiler, evaluation, evaluation"
    )
    result, _ = complete(original, policy)
    assert result["machines"][2]["allowed_roles"] == ["compile", "eval"]
    assert result["machines"][2]["cpu_cores"] == 3
    assert result["machines"][2]["memory_bytes"] == 4294967296


def test_inferred_reservation_fits_small_known_host(original, policy):
    original["machines"][2]["memory_bytes"] = 64 << 20
    original["machines"][2].pop("reserved_resources")
    result, _ = complete(original, policy)
    assert result["machines"][2]["memory_bytes"] == 64 << 20
    assert result["machines"][2]["reserved_resources"]["memory_bytes"] <= 64 << 20


def test_unknown_capacity_follows_known_reservation(original, policy):
    m = original["machines"][2]
    m["cpu_cores"] = None
    m["memory_bytes"] = None
    m["reserved_resources"] = {"cpu_cores": 5, "memory_bytes": 8 << 30}
    result, changes = complete(original, policy)
    m = result["machines"][2]
    assert m["cpu_cores"] > 5 and m["memory_bytes"] > 8 << 30
    assert any(c["action"] == "assumed_capacity_reconciled" for c in changes)


def test_known_capacity_conflict_is_not_hidden(original, policy):
    original["machines"][2]["reserved_resources"]["cpu_cores"] = 4
    with pytest.raises(CompletionError, match="known machine capacity"):
        complete(original, policy)
    assert original["machines"][2]["cpu_cores"] == 3


@pytest.mark.parametrize(
    "case",
    ["duplicate_machine", "duplicate_problem", "duplicate_control", "unsupported_role", "unknown_field", "version"],
)
def test_ambiguous_identity_or_contract_still_fails(original, policy, case):
    if case == "duplicate_machine":
        original["machines"][3]["machine_id"] = original["machines"][2]["machine_id"]
    if case == "duplicate_problem":
        original["problems"][1]["problem_id"] = original["problems"][0]["problem_id"]
    if case == "duplicate_control":
        original["machines"][2]["fixed_roles"] = ["control"]
    if case == "unsupported_role":
        original["machines"][2]["allowed_roles"] = ["database"]
    if case == "unknown_field":
        original["machines"][2]["memroy_bytes"] = 1024
    if case == "version":
        original["version"] = 1
    with pytest.raises(CompletionError):
        complete(original, policy)


def test_missing_profiles_and_declared_counts(original, policy):
    original["workload"]["problem_count"] = 3
    result, changes = complete(original, policy)
    assert len(result["problems"]) == 3 and result["problems"][2]["problem_id"] == "problem-default-3"
    assert any(c["action"] == "identity_assumed" for c in changes)
    original["workload"]["problem_count"] = 1
    result, changes = complete(original, policy)
    assert result["workload"]["problem_count"] == 2
    assert any(c["action"] == "count_reconciled" for c in changes)


def test_policy_override_recovers_invalid_values(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"machine": {"memory_bytes": -1, "cpu_cores": 4}, "solver": {"seed": 0}, "extra": 1}))
    result, notes = load_policy(path)
    assert result["machine"]["cpu_cores"] == 4 and result["machine"]["memory_bytes"] == 4294967296
    assert result["solver"]["seed"] == 0
    assert any(n["action"] == "invalid_policy_value_ignored" for n in notes)
    assert any(n["action"] == "unknown_policy_key_ignored" for n in notes)


@pytest.mark.parametrize("body", ["{broken", '{"machine":1,"machine":2}', "[]"])
def test_unusable_override_falls_back_to_builtin(tmp_path, body):
    path = tmp_path / "bad.json"
    path.write_text(body)
    p, notes = load_policy(path)
    assert p["policy_id"] == "conservative-v1" and notes[0]["action"] == "builtin_policy_fallback"


def test_duplicate_json_or_invalid_utf8_is_final_error():
    for raw in (b'{"machines":[],"machines":[1]}', b"\xff"):
        with pytest.raises(CompletionError):
            read_json(raw)
    assert read_json(b"\xef\xbb\xbf{}") == {}


def test_solver_parameter_normalisation(policy):
    options, notes = solver_options(
        policy, {"seed": -1, "iterations": 99999, "budget": 0, "timeout_s": "1 min", "algorithm": "unknown"}
    )
    assert options == {"seed": 7, "iterations": 5000, "budget": 32, "timeout_s": 60, "algorithm": "anneal"}
    assert notes


def test_compact_profile_only_changes_unspecified_costs(original, policy):
    original["problems"][0]["costs"]["eval"]["memory_bytes"] = None
    baseline, _ = complete(original, policy)
    compact, _ = complete(original, policy, compact=True)
    assert (
        compact["problems"][0]["costs"]["eval"]["memory_bytes"]
        < baseline["problems"][0]["costs"]["eval"]["memory_bytes"]
    )
    assert compact["problems"][1]["costs"] == baseline["problems"][1]["costs"]


def test_real_partial_input_keeps_dual_hashes(tmp_path, planner):
    source = ROOT / "planning/examples/role_input_partial.json"
    raw = source.read_bytes()
    receipt = plan_roles(source, tmp_path, planner=planner, options={"budget": 4, "iterations": 12})
    assert receipt["status"] == "ready", receipt
    output = Path(receipt["output"])
    manifest = json.loads((output / "manifest.json").read_text())
    plan = json.loads((output / "deployment_plan.json").read_text())
    assert (output / "input.original.json").read_bytes() == raw == source.read_bytes()
    assert manifest["original_input_sha256"] == digest(raw)
    assert (
        plan["input_sha256"]
        == manifest["completed_input_sha256"]
        == digest((output / "input.completed.json").read_bytes())
    )
    assert not manifest["deployment_executed"] and manifest["automatic_resource_verification_required"]


def test_real_minimal_input_preserves_existing_outputs(tmp_path, planner):
    source = tmp_path / "input.json"
    source.write_text('{"machines":[{"machine_id":"host"}]}')
    keep = tmp_path / "notes.txt"
    keep.write_text("operator notes")
    a = plan_roles(source, tmp_path, planner=planner, options={"algorithm": "greedy", "budget": 4})
    b = plan_roles(source, tmp_path, planner=planner, options={"algorithm": "greedy", "budget": 4})
    assert a["status"] == b["status"] == "ready", (a, b)
    assert a["output"] != b["output"] and keep.read_text() == "operator notes"
    assert (Path(a["output"]) / "deployment_plan.json").read_bytes() == (
        Path(b["output"]) / "deployment_plan.json"
    ).read_bytes()


def test_real_complete_input_matches_strict_solver(original, tmp_path, planner):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(original))
    receipt = plan_roles(source, tmp_path / "runs", planner=planner, options={"algorithm": "greedy", "budget": 4})
    assert receipt["status"] == "ready", receipt
    actual = json.loads((Path(receipt["output"]) / "deployment_plan.json").read_text())
    strict = json.loads(
        subprocess.check_output([str(planner), "roles-greedy", "--input", str(source), "--budget", "4"])
    )
    actual.pop("input_sha256")
    strict.pop("input_sha256")
    assert actual == strict


def test_real_known_infeasibility_stays_failure(original, tmp_path, planner):
    for m in original["machines"]:
        m["allowed_roles"] = [r for r in m["allowed_roles"] if r != "compile"]
    source = tmp_path / "input.json"
    source.write_text(json.dumps(original))
    receipt = plan_roles(source, tmp_path / "runs", planner=planner, options={"budget": 4, "iterations": 4})
    assert receipt["status"] == "failed" and not receipt["deployment_executed"]
    manifest = json.loads((Path(receipt["output"]) / "manifest.json").read_text())
    assert manifest["attempts"] and (Path(receipt["output"]) / "inputs/baseline.changes.json").exists()


def test_anneal_timeout_keeps_validated_greedy(tmp_path, planner):
    script = tmp_path / "planner"
    script.write_text(
        '#!/usr/bin/python3\nimport os,sys,time\nif sys.argv[1]=="roles-anneal": time.sleep(3)\n'
        f"os.execv({str(planner)!r},[{str(planner)!r},*sys.argv[1:]])\n"
    )
    script.chmod(0o755)
    receipt = plan_roles(
        ROOT / "planning/examples/role_input_evaluation.json",
        tmp_path / "runs",
        planner=script,
        options={"timeout_s": 0.5, "budget": 4, "iterations": 4},
    )
    assert receipt["status"] == "ready" and receipt["selected_algorithm"] == "greedy", receipt
    manifest = json.loads((Path(receipt["output"]) / "manifest.json").read_text())
    assert any(x["category"] == "timeout" for x in manifest["attempts"])
    assert any(x["stage"] == "keep_validated_greedy" for x in manifest["fallbacks"])


@pytest.mark.parametrize(
    "path",
    [
        ("machines", 2, "cpu_cores"),
        ("machines", 2, "cpu_score"),
        ("machines", 2, "memory_bytes"),
        ("machines", 2, "cache_bytes"),
        ("machines", 2, "network"),
        ("machines", 2, "network", "bandwidth_mbps"),
        ("machines", 2, "network", "rtt_ms"),
        ("machines", 2, "reserved_resources"),
        ("machines", 2, "reserved_resources", "cpu_cores"),
        ("machines", 2, "reserved_resources", "memory_bytes"),
        ("problems", 1, "test_case_count"),
        ("problems", 1, "expected_submissions"),
        ("problems", 1, "input_bytes_per_case"),
        ("problems", 1, "output_bytes_per_case"),
        ("problems", 1, "size_parameters"),
        ("problems", 1, "time_complexity"),
        ("problems", 1, "space_complexity"),
        ("problems", 1, "limits"),
        ("problems", 1, "costs"),
        ("problems", 1, "costs", "special"),
        ("problems", 1, "artifacts"),
        ("problems", 1, "artifacts", "checker_bytes"),
        ("reference_cpu",),
        ("workload",),
        ("workload", "problem_count"),
        ("workload", "arrival_pattern"),
        ("workload", "cache_state"),
    ],
)
def test_each_missing_field_group_passes_real_cpp_solver(original, policy, tmp_path, planner, path):
    value = original
    for key in path[:-1]:
        value = value[key]
    value.pop(path[-1])
    result, _ = complete(original, policy)
    file = tmp_path / "completed.json"
    file.write_text(json.dumps(result))
    plan = json.loads(subprocess.check_output([str(planner), "roles-greedy", "--input", str(file), "--budget", "1"]))
    assert plan["status"] == "ready"


def test_extreme_numbers_are_recorded_as_defaults(original, policy):
    for value in ("1e99999999", "9" * 5000):
        original["machines"][2]["memory_bytes"] = value
        result, changes = complete(original, policy)
        assert result["machines"][2]["memory_bytes"] == 4294967296
        assert changes
    raw = ('{"machines":[{"machine_id":"host","memory_bytes":' + "9" * 5000 + "}]}").encode()
    result, changes = complete(read_json(raw), policy)
    assert result["machines"][0]["memory_bytes"] == 4294967296
    json.dumps(changes, allow_nan=False)


def test_invalid_short_policy_timeout_falls_back(tmp_path):
    file = tmp_path / "policy.json"
    file.write_text('{"solver":{"timeout_s":0.001}}')
    policy, notes = load_policy(file)
    options, _ = solver_options(policy)
    assert options["timeout_s"] == 30 and notes


def test_fractional_policy_measures_are_supported(tmp_path):
    file = tmp_path / "policy.json"
    file.write_text(
        json.dumps(
            {
                "machine": {"cpu_score": 1.5, "rtt_ms": 0.25},
                "costs": {"eval": {"cpu_ms": 0.5}},
                "solver": {"timeout_s": 0.5},
            }
        )
    )
    policy, notes = load_policy(file)
    assert policy["machine"]["cpu_score"] == 1.5 and policy["machine"]["rtt_ms"] == 0.25
    assert policy["costs"]["eval"]["cpu_ms"] == 0.5 and policy["solver"]["timeout_s"] == 0.5
    assert not any(c["action"] == "invalid_policy_value_ignored" for c in notes)


def test_generated_problem_ids_do_not_clash_with_supplied_ids(policy):
    raw = {"machines": [{"machine_id": "host"}], "problems": [{}, {"problem_id": "problem-default-1"}]}
    completed, _ = complete(raw, policy)
    assert len({p["problem_id"] for p in completed["problems"]}) == 2
    assert completed["problems"][1]["problem_id"] == "problem-default-1"


def test_long_policy_label_still_produces_valid_sources(tmp_path):
    file = tmp_path / "policy.json"
    file.write_text(json.dumps({"policy_id": "a" * 180}))
    policy, _ = load_policy(file)
    completed, _ = complete({"machines": [{"machine_id": "host"}]}, policy)
    assert len(completed["problems"][0]["costs"]["compile"]["source"]) <= 180


def test_compact_defaults_recover_without_enlarging_known_capacity(tmp_path, planner):
    raw = {
        "machines": [
            {
                "machine_id": "host",
                "cpu_cores": 2,
                "memory_bytes": 300 << 20,
                "reserved_resources": {"cpu_cores": 0, "memory_bytes": 0},
                "fixed_roles": ["control", "data"],
                "allowed_roles": ["compile", "eval", "special"],
            }
        ],
        "problems": [{"problem_id": "p", "judge_mode": "special"}],
    }
    source = tmp_path / "input.json"
    source.write_text(json.dumps(raw))
    receipt = plan_roles(source, tmp_path / "runs", planner=planner, options={"algorithm": "greedy", "budget": 4})
    assert receipt["status"] == "ready", receipt
    output = Path(receipt["output"])
    norm = json.loads((output / "normalization.json").read_text())
    completed = json.loads((output / "input.completed.json").read_text())
    assert norm["profile"] == "compact" and completed["machines"][0]["memory_bytes"] == 300 << 20
    assert (output / "inputs/baseline.json").exists()


def test_budget_one_retry_recovers_real_solver(tmp_path, planner):
    script = tmp_path / "planner"
    script.write_text(
        "#!/usr/bin/python3\nimport os,sys,json\n"
        'if sys.argv[1]=="roles-greedy" and sys.argv[sys.argv.index("--budget")+1]!="1":\n'
        ' print(json.dumps({"status":"draft","diagnostics":["injected search limit"]})); sys.exit(1)\n'
        f"os.execv({str(planner)!r},[{str(planner)!r},*sys.argv[1:]])\n"
    )
    script.chmod(0o755)
    receipt = plan_roles(
        ROOT / "planning/examples/role_input_evaluation.json",
        tmp_path / "runs",
        planner=script,
        options={"algorithm": "greedy", "budget": 4},
    )
    assert receipt["status"] == "ready", receipt
    manifest = json.loads((Path(receipt["output"]) / "manifest.json").read_text())
    assert any(r["stage"] == "baseline_greedy_4" for r in manifest["fallbacks"])


def test_planner_response_is_independently_checked(tmp_path, planner):
    script = tmp_path / "planner"
    script.write_text(
        "#!/usr/bin/python3\nimport os,sys,json,subprocess\n"
        f"backend={str(planner)!r}\n"
        'if sys.argv[1]=="roles-anneal":\n'
        " r=subprocess.run([backend,*sys.argv[1:]],capture_output=True,check=True); p=json.loads(r.stdout)\n"
        ' p["estimated_metrics"]["estimated_makespan_ms"]=0; print(json.dumps(p)); sys.exit(0)\n'
        "os.execv(backend,[backend,*sys.argv[1:]])\n"
    )
    script.chmod(0o755)
    receipt = plan_roles(
        ROOT / "planning/examples/role_input_evaluation.json",
        tmp_path / "runs",
        planner=script,
        options={"budget": 4, "iterations": 4},
    )
    assert receipt["status"] == "ready" and receipt["selected_algorithm"] == "greedy", receipt
    manifest = json.loads((Path(receipt["output"]) / "manifest.json").read_text())
    assert any(r["stage"] == "keep_validated_greedy" for r in manifest["fallbacks"])


def test_automatic_entry_only_calls_offline_planner(tmp_path, planner, monkeypatch):
    original_run = subprocess.run
    calls = []

    def run(command, **kwargs):
        assert command[0] == str(planner)
        assert command[1] in {"roles-greedy", "roles-anneal", "inspect", "evaluate"}
        calls.append(command)
        return original_run(command, **kwargs)

    monkeypatch.setattr("deploy.offline.plan_roles.subprocess.run", run)
    receipt = plan_roles(
        ROOT / "planning/examples/role_input_partial.json",
        tmp_path,
        planner=planner,
        options={"budget": 4, "iterations": 4},
    )
    assert receipt["status"] == "ready" and calls
