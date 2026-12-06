"""Cross-package control configuration using the real planner and runtime readers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from algoos_config import Settings, load_node_config
from algoos_control.deployment_mode import DeploymentMode
from algoos_control.role_binding import RoleRoster

from deploy.offline.prepare_role_control import prepare_control
from deploy.offline.prepare_role_runtime import write_runtime
from deploy.offline.render_role_config import render_bundle
from deploy.scripts.install_role_runtime import load_package

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def control_sources(tmp_path_factory):
    planner = Path(os.environ.get("ALGOOS_PLANNER_BINARY", ROOT / "build/plan/algoos-plan")).resolve()
    if not planner.is_file():
        pytest.skip("build planner or set ALGOOS_PLANNER_BINARY")
    root = tmp_path_factory.mktemp("role-control")
    plan = root / "plan.json"
    original = ROOT / "planning/examples/role_input_evaluation.json"
    plan.write_bytes(subprocess.check_output([str(planner), "roles-greedy", "--input", str(original)]))
    preview = root / "preview"
    render_bundle(original, plan, ROOT / "deploy/inventory/role_machines.example.json", planner, preview)
    packages = []
    for machine in json.loads(plan.read_bytes())["machines"]:
        if machine["allocations"]:
            package = root / machine["machine_id"]
            write_runtime(
                preview,
                ROOT / "deploy/inventory/role_runtime_policy.example.json",
                planner,
                machine["machine_id"],
                package,
            )
            packages.append(package)
    return preview, packages, planner


def generate(sources, output, *, packages=None, control_id="control-01"):
    preview, original, planner = sources
    return prepare_control(preview, original if packages is None else packages, planner, control_id, output)


def test_roster_preserves_runtime_identity_and_effective_budget(control_sources, tmp_path):
    output = tmp_path / "control"
    manifest = generate(control_sources, output)
    roster = RoleRoster.read(output / "role_roster.json")
    expected = {}
    for package in control_sources[1]:
        metadata, files = load_package(package)
        for item in metadata["instances"]:
            node = item["node_id"]
            config = load_node_config(package / "root/etc/algoos/nodes" / (node + ".json"))
            expected[node] = item
            actual = roster.nodes[node]
            assert actual["machine_id"] == metadata["machine_id"] == config.machine_id
            assert actual["slots_total"] == item["slots"] == config.max_parallel
            assert actual["memory_max_bytes"] == item["workload_memory_bytes"] + item["overhead_memory_bytes"]
            assert (actual["cpu_quota_us"], actual["cpu_period_us"]) == (item["cpu_quota_us"], item["cpu_period_us"])
            raw = files[f"etc/algoos/resources/{node}.json"]
            assert actual["profile_sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert set(roster.nodes) == set(expected)
    assert manifest["roster_sha256"] == roster.sha256
    assert manifest["deployment_executed"] is False
    assert manifest["instance_count"] == len(expected)
    environment = dict(line.split("=", 1) for line in (output / "control-mode.env").read_text().splitlines())
    assert environment["ALGOOS_PLACEMENT_PLAN"] == ""
    assert environment["ALGOOS_SCHEDULING_STRATEGY"] == "cache_aware"
    settings = replace(
        Settings(),
        planning_mode="roles",
        default_strategy="cache_aware",
        placement_plan_path=None,
        role_manifest_path=output / "role_roster.json",
        control_node_id=environment["ALGOOS_CONTROL_NODE_ID"],
    )
    mode = DeploymentMode.load(settings)
    assert mode.roster.sha256 == roster.sha256 and not mode.placement and mode.placement_id is None


def test_package_order_does_not_change_roster_or_environment(control_sources, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert generate(control_sources, a) == generate(control_sources, b, packages=list(reversed(control_sources[1])))
    assert {p.name: p.read_bytes() for p in a.iterdir()} == {p.name: p.read_bytes() for p in b.iterdir()}


@pytest.mark.parametrize("case", ["missing", "duplicate", "no_packages"])
def test_incomplete_or_duplicate_packages_rejected_before_output(control_sources, tmp_path, case):
    packages = control_sources[1]
    selected = {"missing": packages[:-1], "duplicate": [*packages, packages[0]], "no_packages": []}[case]
    with pytest.raises(ValueError):
        generate(control_sources, tmp_path / "rejected", packages=selected)
    assert not (tmp_path / "rejected").exists()


@pytest.mark.parametrize("case", ["old_registration", "other_plan", "payload"])
def test_stale_foreign_or_corrupt_package_cannot_enter_roster(control_sources, tmp_path, case):
    package = tmp_path / "changed"
    shutil.copytree(control_sources[1][0], package)
    path = package / "manifest.json"
    metadata = json.loads(path.read_bytes())
    if case == "payload":
        next((package / "root/etc/algoos/instances").glob("*.env")).write_text("ALGOOS_WORKERS=999\n")
    elif case == "old_registration":
        metadata.pop("registration_api")
    else:
        metadata["plan_sha256"] = "sha256:" + "f" * 64
    path.write_text(json.dumps(metadata))
    with pytest.raises(ValueError):
        generate(control_sources, tmp_path / "rejected", packages=[package, *control_sources[1][1:]])
    assert not (tmp_path / "rejected").exists()


@pytest.mark.parametrize("symlink", [False, True])
def test_existing_control_output_is_preserved(control_sources, tmp_path, symlink):
    directory = tmp_path / "existing"
    directory.mkdir()
    keep = directory / "notes.txt"
    keep.write_text("operator notes")
    target = directory
    if symlink:
        target = tmp_path / "alias"
        target.symlink_to(directory)
    with pytest.raises(ValueError):
        generate(control_sources, target)
    assert keep.read_text() == "operator notes" and list(directory.iterdir()) == [keep]


def test_control_identity_collision_has_no_partial_output(control_sources, tmp_path):
    metadata, _ = load_package(control_sources[1][0])
    with pytest.raises(ValueError, match="identity"):
        generate(control_sources, tmp_path / "rejected", control_id=metadata["instances"][0]["node_id"])
    assert not (tmp_path / "rejected").exists()


def test_zero_demand_plan_remains_preview_without_control_roster(control_sources, tmp_path):
    original = json.loads((ROOT / "planning/examples/role_input_evaluation.json").read_bytes())
    for problem in original["problems"]:
        problem["expected_submissions"] = 0
    source = tmp_path / "idle.json"
    source.write_text(json.dumps(original))
    plan = tmp_path / "plan.json"
    planner = control_sources[2]
    plan.write_bytes(subprocess.check_output([str(planner), "roles-greedy", "--input", str(source)]))
    preview = tmp_path / "preview"
    rendered = render_bundle(source, plan, ROOT / "deploy/inventory/role_machines.example.json", planner, preview)
    assert rendered["instance_count"] == 0
    with pytest.raises(ValueError):
        prepare_control(preview, [], planner, "control-01", tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()
