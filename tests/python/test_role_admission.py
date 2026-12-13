"""Mode boundaries, roster capacity admission and scheduler exclusion."""

from __future__ import annotations

import copy
import json

import pytest
from algoos_config import Settings, load_policy
from algoos_control.deployment_mode import DeploymentMode
from algoos_control.role_binding import RoleBindingError, RoleRoster, identity_values
from algoos_control.scheduler import _alive_nodes, dispatch_once


def roster_data():
    def node(role, index):
        return {
            "node_id": role + "-m" + str(index),
            "role": role,
            "machine_id": "worker-a",
            "profile_sha256": "sha256:" + str(index) * 64,
            "runtime_api": 1,
            "cpu_quota_us": 500000,
            "cpu_period_us": 1000000,
            "memory_max_bytes": 256 << 20,
            "slots_total": 2,
        }

    return {
        "kind": "control_role_roster",
        "version": 1,
        "runtime_policy": "cache_aware",
        "control_node_id": "control-01",
        "nodes": [node("compile", 1), node("eval", 2), node("special", 3)],
    }


@pytest.fixture
def roster(tmp_path):
    p = tmp_path / "roster.json"
    p.write_text(json.dumps(roster_data()))
    return RoleRoster.read(p)


def settings(**kwargs):
    return Settings(
        planning_mode="dynamic",
        default_strategy="cache_aware",
        role_manifest_path=None,
        placement_plan_path=None,
        **kwargs,
    )


def test_modes_require_explicit_legacy_and_fixed_new_policy(tmp_path):
    base = settings()
    assert DeploymentMode.load(base).placement == {}
    from dataclasses import replace

    p = tmp_path / "plan.tsv"
    p.write_text("problem_id\ttest_id\tnode_id\nA\t01\teval-01\n")
    with pytest.raises(ValueError, match="legacy"):
        DeploymentMode.load(replace(base, placement_plan_path=p))
    old = replace(base, planning_mode="legacy", placement_plan_path=p, default_strategy="fcfs")
    assert DeploymentMode.load(old).placement == {("A", "01"): "eval-01"}
    assert load_policy(old)["scheduling"]["default_strategy"] == "fcfs"
    assert load_policy(base)["scheduling"]["strategies"] == ["cache_aware"]
    with pytest.raises(ValueError):
        load_policy(replace(base, default_strategy="fcfs"))


def test_roles_roster_and_task_plan_cannot_be_mixed(roster, tmp_path):
    from dataclasses import replace

    p = tmp_path / "roster.json"
    p.write_text(json.dumps(roster_data()))
    base = replace(settings(), planning_mode="roles", role_manifest_path=p)
    assert DeploymentMode.load(base).roster.sha256 == roster.sha256
    with pytest.raises(ValueError):
        DeploymentMode.load(replace(base, placement_plan_path=p))
    with pytest.raises(ValueError):
        DeploymentMode.load(replace(base, control_node_id="other"))
    with pytest.raises(ValueError):
        DeploymentMode.load(replace(base, role_manifest_path=None))
    with pytest.raises(ValueError):
        DeploymentMode.load(replace(base, planning_mode="dynamic"))
    with pytest.raises(ValueError):
        dispatch_once(None, {}, plan={("A", "01"): "eval-m2"}, roster=roster)


def heartbeat(roster):
    expected = roster.nodes["eval-m2"]
    identity = {k: v for k, v in expected.items() if k != "slots_total"}
    return {
        "node_id": "eval-m2",
        "role": "eval",
        "slots_total": 2,
        "slots_used": 1,
        "load_score": 100.0,
        "runtime_identity": identity,
    }


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.update(slots_total=3),
        lambda p: p.update(slots_total=True),
        lambda p: p.update(slots_used=3),
        lambda p: p.update(load_score=float("nan")),
        lambda p: p.update(role="compile"),
        lambda p: p.update(node_id="eval-old"),
        lambda p: p["runtime_identity"].update(profile_sha256="sha256:" + "f" * 64),
        lambda p: p["runtime_identity"].update(cpu_quota_us=600000),
        lambda p: p["runtime_identity"].update(memory_max_bytes=1),
        lambda p: p["runtime_identity"].update(runtime_api=True),
        lambda p: p.update(runtime_identity=None),
    ],
)
def test_role_heartbeat_must_match_identity_and_actual_capacity(roster, change):
    p = heartbeat(roster)
    change(p)
    with pytest.raises(RoleBindingError):
        roster.validate_heartbeat(p)


def test_valid_heartbeat_and_producer_proof(roster):
    p = heartbeat(roster)
    assert roster.validate_heartbeat(p) == p["runtime_identity"]
    with pytest.raises(RoleBindingError):
        roster.validate_identity(p["runtime_identity"], role="special")
    with pytest.raises(RoleBindingError):
        roster.validate_identity(p["runtime_identity"], node_id="eval-old")


def test_scheduler_uses_only_admitted_eval_rows(roster):
    n = roster.nodes["eval-m2"]
    good = ("eval-m2", 2, 0, 0.0, [], "eval", "worker-a", n["profile_sha256"], 1, 500000, 1000000, 256 << 20)
    bad = list(good)
    bad[0] = "eval-old"
    altered = list(good)
    altered[1] = 3

    class Connection:
        def execute(self, sql, *_args):
            self.reservations = sql.startswith("SELECT sc.target_node_id,")
            return self

        def fetchall(self):
            if self.reservations:
                return [("eval-m2", 1)]
            return [good, tuple(bad), tuple(altered)]

    nodes = _alive_nodes(Connection(), roster=roster)
    assert [n.node_id for n in nodes] == ["eval-m2"]
    assert nodes[0].running == 1


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(version=True),
        lambda d: d.update(runtime_policy="fcfs"),
        lambda d: d.update(assignments=[]),
        lambda d: d["nodes"].append(copy.deepcopy(d["nodes"][0])),
        lambda d: d["nodes"][0].update(profile_sha256="wrong"),
    ],
)
def test_roster_not_a_legacy_plan_or_duplicate_identity(tmp_path, change):
    d = roster_data()
    change(d)
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(d))
    with pytest.raises(ValueError):
        RoleRoster.read(p)


def test_runtime_identity_rejects_bool_capacity():
    value = {k: v for k, v in roster_data()["nodes"][0].items() if k != "slots_total"}
    value["memory_max_bytes"] = True
    with pytest.raises(ValueError):
        identity_values(value)
