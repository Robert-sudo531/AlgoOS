"""Offline role-plan rendering against the real C++ and NodeConfig readers."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from algoos_config import load_node_config

from deploy.offline.render_role_config import (
    ConfigurationError,
    canonical_host,
    parse_json,
    prepare_bundle,
    render_bundle,
)

ROOT = Path(__file__).resolve().parents[2]


def digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    planner = Path(os.environ.get("ALGOOS_PLANNER_BINARY", ROOT / "build/plan/algoos-plan")).resolve()
    if not planner.is_file():
        pytest.skip("build algoos-plan or set ALGOOS_PLANNER_BINARY")
    directory = tmp_path_factory.mktemp("role-source")
    original = directory / "input.json"
    shutil.copyfile(ROOT / "planning/examples/role_input_evaluation.json", original)
    generated = subprocess.run(
        [str(planner), "roles-greedy", "--input", str(original)], capture_output=True, check=True
    )
    plan = directory / "plan.json"
    plan.write_bytes(generated.stdout)
    inventory = directory / "inventory.json"
    shutil.copyfile(ROOT / "deploy/inventory/role_machines.example.json", inventory)
    return original, plan, inventory, planner


@pytest.fixture
def case(sources, tmp_path):
    paths = []
    for source in sources[:3]:
        target = tmp_path / source.name
        target.write_bytes(source.read_bytes())
        paths.append(target)
    return (*paths, sources[3])


def mutate(path: Path, change):
    data = json.loads(path.read_bytes())
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def bind_plan(original: Path, plan: Path):
    mutate(plan, lambda p: p.update(input_sha256=digest(original.read_bytes())))


def test_real_readers_and_budget_fidelity(case, tmp_path):
    original, plan, inventory, _planner = case
    before = [p.read_bytes() for p in case[:3]]
    output = tmp_path / "bundle"
    manifest = render_bundle(*case, output)
    assert manifest["status"] == "preview"
    assert manifest["activation_ready"] is False
    assert manifest["deployment_executed"] is False
    assert manifest["live_host_checks_performed"] is False
    assert manifest["input_sha256"] == digest(original.read_bytes())
    assert [p.read_bytes() for p in case[:3]] == before
    # This is the actual current runtime loader, not a copied validation stub.
    assert Path(inspect.getfile(load_node_config)).resolve().is_relative_to(ROOT)
    source = json.loads(plan.read_bytes())
    by_id = {a["node_id"]: a for m in source["machines"] for a in m["allocations"]}
    assert manifest["instance_count"] == len(by_id)
    assert manifest["machine_count"] == len(source["machines"])
    configs = list(output.glob("machines/*/nodes/*.json"))
    assert len(configs) == len(by_id)
    for path in configs:
        config = load_node_config(path)
        allocation = by_id[config.node_id]
        assert config.role == allocation["role"]
        assert config.max_parallel == allocation["slots"]
        assert config.cache_max_bytes == allocation["cache_bytes"]
        assert config.native_socket == f"/run/algoos/{config.node_id}.sock"
        root = path.parent.parent
        assert (root / "instances" / (config.node_id + ".env")).read_text() == (
            f"ALGOOS_WORKERS={config.max_parallel}\n"
        )
        resource = json.loads((root / "resources" / (config.node_id + ".json")).read_bytes())
        assert resource["limits"] == {k: allocation[k] for k in ("cpu_cores", "memory_bytes", "slots", "cache_bytes")}
        assert resource["scope"] == "agent_worker_children"
        assert resource["enforcement_status"] == "not_applied"
    assert not list(output.rglob("node-slots.env"))
    assert not list(output.rglob("*.service"))
    for relative, sha in manifest["file_sha256"].items():
        assert digest((output / relative).read_bytes()) == sha
    for name, path in [
        ("role_input.json", original),
        ("deployment_plan.json", plan),
        ("machine_inventory.json", inventory),
    ]:
        assert (output / "sources" / name).read_bytes() == path.read_bytes()
    for machine in manifest["machines"]:
        expected = next(m for m in source["machines"] if m["machine_id"] == machine["machine_id"])
        assert machine["fixed_roles"] == sorted(expected["fixed_roles"])
    assert manifest["runtime_policy"] == "cache_aware"


def test_repeat_produces_identical_preview(case, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    assert render_bundle(*case, first) == render_bundle(*case, second)
    a = {str(p.relative_to(first)): p.read_bytes() for p in first.rglob("*") if p.is_file()}
    b = {str(p.relative_to(second)): p.read_bytes() for p in second.rglob("*") if p.is_file()}
    assert a == b


@pytest.mark.parametrize("status", ["draft", "needs_information", "infeasible"])
def test_nonready_plan_rejected_before_output(case, tmp_path, status):
    mutate(case[1], lambda p: p.update(status=status))
    output = tmp_path / "rejected"
    with pytest.raises(ConfigurationError):
        render_bundle(*case, output)
    assert not output.exists()


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.update(example_only=True),
        lambda p: p.update(input_sha256="sha256:" + "0" * 64),
        lambda p: p["machines"][2]["allocations"][0].update(node_id="eval-conflict"),
        lambda p: p["machines"][2]["allocations"][0].update(cpu_cores=100),
        lambda p: p["machines"][2]["allocations"][0].update(slots=True),
        lambda p: p["machines"][0].update(fixed_roles=[]),
        lambda p: p["machines"][2]["allocations"][0].update(node_id="compile-../../escape"),
        lambda p: p["estimated_metrics"].update(estimated_makespan_ms=0),
        lambda p: p["estimated_metrics"].update(estimated_download_bytes=0),
    ],
)
def test_bad_plan_semantics_or_prediction(case, tmp_path, change):
    mutate(case[1], change)
    output = tmp_path / "rejected"
    with pytest.raises(ConfigurationError):
        render_bundle(*case, output)
    assert not output.exists()


def test_duplicate_node_id_is_not_accepted(case, tmp_path):
    def duplicate(p):
        nodes = [a for m in p["machines"] for a in m["allocations"] if a["role"] == "eval"]
        assert len(nodes) == 2
        nodes[1]["node_id"] = nodes[0]["node_id"]

    mutate(case[1], duplicate)
    with pytest.raises(ConfigurationError):
        render_bundle(*case, tmp_path / "out")


@pytest.mark.parametrize(
    "change",
    [
        lambda x: x["machines"].pop(),
        lambda x: x["machines"].append(dict(x["machines"][0])),
        lambda x: x["machines"][1].update(host=x["machines"][0]["host"].upper() + "."),
        lambda x: x["machines"][2].update(cpu_cores=1),
        lambda x: x["machines"][2].update(memory_bytes=1),
        lambda x: x["machines"][2].update(cache_bytes=0),
        lambda x: x["machines"][2].update(cpu_cores=True),
        lambda x: x["machines"][2].update(host="ssh://user@host"),
        lambda x: x["machines"][2].update(machine_id="extra-host"),
    ],
)
def test_bad_inventory_mapping(case, tmp_path, change):
    mutate(case[2], change)
    with pytest.raises(ConfigurationError):
        render_bundle(*case, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_input_reformat_breaks_raw_hash(case, tmp_path):
    case[0].write_bytes(case[0].read_bytes() + b"\n")
    with pytest.raises(ConfigurationError, match="raw input"):
        render_bundle(*case, tmp_path / "out")


def test_zero_cache_remains_zero_without_fabricated_capacity(case, tmp_path):
    def no_cache(x):
        for machine in x["machines"]:
            for a in machine["allocations"]:
                a["cache_bytes"] = 0

    mutate(case[1], no_cache)
    evaluated = subprocess.run(
        [str(case[3]), "evaluate", "--input", str(case[0]), "--plan", str(case[1])], capture_output=True, check=True
    )
    metrics = json.loads(evaluated.stdout)["estimated_metrics"]
    mutate(
        case[1],
        lambda p: p.update(
            estimated_metrics={k: metrics[k] for k in ("estimated_makespan_ms", "estimated_download_bytes")}
        ),
    )
    manifest = render_bundle(*case, tmp_path / "zero")
    assert manifest["activation_ready"] is False
    for path in (tmp_path / "zero").glob("machines/*/nodes/*.json"):
        assert load_node_config(path).cache_max_bytes == 0


def test_existing_output_and_symlink_preserved(case, tmp_path):
    output = tmp_path / "existing"
    output.mkdir()
    keep = output / "notes.txt"
    keep.write_text("user content")
    with pytest.raises(ConfigurationError, match="already exists"):
        render_bundle(*case, output)
    assert keep.read_text() == "user content"
    link = tmp_path / "alias"
    link.symlink_to(output)
    with pytest.raises(ConfigurationError):
        render_bundle(*case, link)
    assert keep.read_text() == "user content"


def test_zero_demand_only_retains_physical_machine_descriptors(case, tmp_path):
    def idle(x):
        for problem in x["problems"]:
            problem.update(expected_submissions=0, artifacts=None)

    mutate(case[0], idle)
    generated = subprocess.run([str(case[3]), "roles-greedy", "--input", str(case[0])], capture_output=True, check=True)
    case[1].write_bytes(generated.stdout)
    output = tmp_path / "idle"
    manifest = render_bundle(*case, output)
    assert manifest["instance_count"] == 0
    assert manifest["machine_count"] == 4
    assert not list(output.glob("machines/*/nodes/*.json"))
    assert len(list(output.glob("machines/*/machine.json"))) == 4


@pytest.mark.parametrize(
    "raw",
    [
        b'{"kind":1,"kind":2}',
        b'{"x":NaN}',
        b'{"x":1e999}',
        b'{"x":"\\u0000"}',
        b'{"x":9223372036854775808}',
        b'{"x":"\xff"}',
    ],
)
def test_strict_json_rejects_ambiguous_values(raw):
    with pytest.raises(ConfigurationError):
        parse_json(raw)


@pytest.mark.parametrize("host", ["user@host", "host:22", "256.1.2.3", "127.000.0.1", "a/b", "-bad"])
def test_invalid_host_not_interpreted_as_command(host):
    with pytest.raises(ConfigurationError):
        canonical_host(host)


def test_ip_and_dns_normalization():
    assert canonical_host("Worker.Example.Invalid.") == "worker.example.invalid"
    assert canonical_host("2001:0db8::1") == "2001:db8::1"


def test_bad_validator_reply_rejected(case, tmp_path):
    fake = tmp_path / "bad-planner"
    fake.write_text("#!/bin/sh\nprintf '%s\\n' '{\"status\":\"model_ready\"}'\n")
    fake.chmod(0o700)
    with pytest.raises(ConfigurationError, match="response"):
        prepare_bundle(*case[:3], fake)
