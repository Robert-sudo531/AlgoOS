"""Report consistency, submission gating and transaction recovery across multiple targets."""

from __future__ import annotations

import copy
import grp
import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from algoos_api.app import create_app
from algoos_config import Settings
from fastapi.testclient import TestClient

from deploy.offline.automatic_deployment import Coordinator, load_config
from deploy.offline.planning_report import cell
from deploy.offline.run_planning import run_planning
from deploy.scripts.role_deployment import Target


@pytest.fixture
def planner():
    path = Path(os.environ.get("ALGOOS_PLANNER_BINARY", "build/planning/algoos-plan"))
    if not path.is_file():
        pytest.skip("build planner or set ALGOOS_PLANNER_BINARY")
    return path.resolve()


@pytest.fixture
def config(tmp_path):
    from deploy.offline.planning_defaults import ROOT

    value = {
        "kind": "role_automatic_deployment",
        "version": 1,
        "example_only": False,
        "cluster_id": "test",
        "control_machine_id": "host",
        "node_suffix": "test",
        "targets": [
            {
                "machine_id": "host",
                "host": "localhost",
                "transport": "local",
                "mode": "isolated_user",
                "trusted_fixtures": True,
                "root": str(tmp_path / "root"),
                "app_root": str(ROOT),
                "python": "/usr/bin/python3",
            }
        ],
    }
    path = tmp_path / "deployment.json"
    path.write_text(json.dumps(value))
    return path, value


def test_target_config_is_one_time_and_explicit(config):
    path, _ = config
    cfg = load_config(path)
    assert cfg["targets"]["host"]["control"] and cfg["targets"]["host"]["namespace"] == "test"


def test_begin_accepts_control_target_without_worker_package(
    config: tuple[Path, dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, _ = config
    target = Target(load_config(path)["targets"]["host"])
    monkeypatch.setattr(target, "render", lambda payload, _folder: payload)
    monkeypatch.setattr(target, "probe", lambda: {"release_sha256": "release"})
    monkeypatch.setattr(
        target,
        "api",
        lambda _path: (
            200,
            {
                "deployment_pause_supported": True,
                "submission_inflight": 0,
            },
        ),
    )
    monkeypatch.setattr(target, "snapshot", lambda _desired: {})

    result = target.begin(
        {
            "transaction_id": "a" * 32,
            "signature": "new",
            "release_sha256": "release",
            "files": {},
            "units": [],
            "package": None,
        }
    )

    assert result["phase"] == "prepared"


def test_system_control_state_allows_api_to_check_pause(
    config: tuple[Path, dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, _ = config
    target = Target(load_config(path)["targets"]["host"])
    target.user = False
    ownership: list[tuple[Path, int, int]] = []

    def record_owner(directory: Path, uid: int, gid: int) -> None:
        ownership.append((directory, uid, gid))

    monkeypatch.setattr(os, "chown", record_owner)
    monkeypatch.setattr(grp, "getgrnam", lambda name: SimpleNamespace(gr_gid=123) if name == "algoos" else None)

    with target.mutex():
        assert target.state.stat().st_mode & 0o777 == 0o710
        assert ownership == [(target.state, 0, 123)]
        assert (target.state / ".manager.lock").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("case", ["example", "duplicate", "namespace", "wrong_control", "port", "relative"])
def test_bad_target_config_fails_before_rpc(config, case):
    path, value = config
    if case == "example":
        value["example_only"] = True
    if case == "duplicate":
        value["targets"].append(value["targets"][0])
    if case == "namespace":
        value["node_suffix"] = "../bad"
    if case == "wrong_control":
        value["control_machine_id"] = "other"
    if case == "port":
        value["targets"][0].update(mode="system", transport="ssh", root="/", ssh_port=0)
    if case == "relative":
        value["targets"][0]["root"] = "relative"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        load_config(path)


def test_gate_pauses_only_new_submissions(tmp_path):
    pause = tmp_path / "pause.json"
    settings = replace(
        Settings(),
        planning_mode="dynamic",
        default_strategy="cache_aware",
        placement_plan_path=None,
        role_manifest_path=None,
        deployment_pause_file=pause,
    )
    app = create_app(settings)
    client = TestClient(app)
    pause.write_text("{}")
    response = client.post("/api/v1/submissions", json={})
    assert response.status_code == 503 and response.headers["retry-after"] == "5"
    assert client.get("/").status_code != 503
    assert client.post("/not-a-route", json={}).status_code == 404
    pause.unlink()
    assert client.post("/api/v1/submissions", json={}).status_code != 503
    client.close()


def test_report_only_uses_no_deployment_rpc(tmp_path, planner):
    from deploy.offline.planning_defaults import ROOT

    def forbidden(_cfg):
        raise AssertionError("report-only must not connect to targets")

    receipt = run_planning(
        ROOT / "planning/examples/role_input_partial.json",
        tmp_path,
        planner=planner,
        report_only=True,
        deployment_config=tmp_path / "absent.json",
        transport_factory=forbidden,
        options={"budget": 4, "iterations": 4},
    )
    assert receipt["status"] == "ready" and receipt["deployment"] == "report_only", receipt
    output = Path(receipt["output"])
    data = json.loads((output / "planning_report.json").read_text())
    plan = json.loads((output / "deployment_plan.json").read_text())
    assert data["plan"] == plan and data["plan"]["input_sha256"]
    text = (output / "planning_report.md").read_text()
    for machine in plan["machines"]:
        for node in machine["allocations"]:
            assert node["node_id"] in text
    assert str(plan["estimated_metrics"]["estimated_download_bytes"]) in text
    assert "| 预测指标 | 值 |\n| --- | --- |\n| " in text
    assert "离线规划 / 未执行目标探测" in text
    assert "| 执行过部署流程 | false |" in text
    assert data["adjustments"] and not data["deployment"]["deployment_executed"]
    assert data["comparisons"] and all(
        candidate["estimated_metrics"] for candidate in data["comparisons"] if candidate["status"] == "ready"
    )


def test_no_config_still_delivers_report(tmp_path, planner):
    from deploy.offline.planning_defaults import ROOT

    receipt = run_planning(
        ROOT / "planning/examples/role_input_evaluation.json",
        tmp_path,
        planner=planner,
        options={"algorithm": "greedy", "budget": 4},
    )
    assert receipt["status"] == "ready" and receipt["deployment"] == "not_configured"
    assert Path(receipt["report"]).is_file() and not receipt["deployment_executed"]


def test_failed_input_also_has_final_report(tmp_path, planner):
    file = tmp_path / "input.json"
    file.write_text("{broken")
    receipt = run_planning(file, tmp_path / "runs", planner=planner)
    assert receipt["status"] == "failed" and Path(receipt["report"]).is_file()
    data = json.loads((Path(receipt["output"]) / "planning_report.json").read_text())
    assert data["error"] and data["planning_status"] == "failed"


def test_report_cell_escapes_untrusted_text():
    value = cell("<x|y>\n" + chr(96))
    assert "<x" not in value and "\n" not in value and "\\|" in value
    assert cell({"absent": True}) == "缺失"
    assert cell(False) == "false"


class Fake:
    """Transport fault model only; actual services are exercised in the standalone scenario."""

    def __init__(self, name, control=False):
        self.name = name
        self.control = control
        self.current = {"signature": "old"}
        self.tx = None
        self.before = None
        self.decision = None
        self.paused = False
        self.calls = []
        self.commit_failure = False
        self.lost_decision_reply = False

    def call(self, action, payload=None, **_kwargs):
        payload = payload or {}
        self.calls.append(action)
        if action == "status":
            return copy.deepcopy({"current": self.current, "transaction": self.tx, "decision": self.decision})
        if action == "begin":
            self.before = copy.deepcopy(self.current)
            self.tx = {
                "transaction_id": payload["transaction_id"],
                "phase": "prepared",
                "signature": payload["signature"],
            }
        elif action == "quiesce":
            self.paused = True
            return {"elapsed_seconds": 1, "samples": [{"jobs": 1}, {"jobs": 0}]}
        elif action in {"stop", "apply", "start"}:
            self.tx["phase"] = {"stop": "stopped", "apply": "files_applied", "start": "started"}[action]
        elif action in {"ready", "health", "restored_health"}:
            return {"ok": True}
        elif action == "decide":
            self.decision = {
                "transaction_id": self.tx["transaction_id"],
                "decision": "commit",
                "signature": self.tx["signature"],
            }
            if self.lost_decision_reply:
                self.lost_decision_reply = False
                raise RuntimeError("response lost after durable decision")
        elif action == "commit":
            if self.commit_failure:
                raise RuntimeError("metadata disk failure")
            self.current = {"signature": self.tx["signature"]}
            self.tx["phase"] = "committed"
        elif action == "resume":
            self.paused = False
        elif action == "finish" or action == "release_rollback":
            self.tx = None
        elif action == "rollback":
            self.current = copy.deepcopy(self.before)
            self.tx["phase"] = "rolled_back"
        else:
            raise AssertionError(action)
        return {}


def harness(tmp_path, **kwargs):
    targets = {"control": Fake("control", control=True), "worker": Fake("worker")}
    config = {
        "control_machine_id": "control",
        "targets": {n: {"machine_id": n} for n in targets},
        "readiness_timeout_s": 1,
        "drain_timeout_s": 1,
    }
    payloads = {n: {"signature": "new"} for n in targets}
    manager = Coordinator(config, tmp_path, transport_factory=lambda cfg: targets[cfg["machine_id"]], **kwargs)
    return manager, targets, payloads


def test_automatic_rollout_order_and_finalization(tmp_path):
    manager, targets, payload = harness(tmp_path)
    result = manager.deploy(payload, "new")
    assert result["status"] == "applied"
    assert all(t.current["signature"] == "new" and t.tx is None for t in targets.values())
    assert not targets["control"].paused
    phases = [e["phase"] for e in manager.events]
    assert (
        phases.index("drained") < phases.index("files_applied") < phases.index("ready") < phases.index("commit_decided")
    )


def test_inflight_counter_covers_requests_before_database_write(tmp_path, monkeypatch):
    import threading
    from contextlib import contextmanager

    entered, release = threading.Event(), threading.Event()

    class Database:
        @contextmanager
        def transaction(self):
            yield self

        def execute(self, *_args):
            return None

    monkeypatch.setattr("algoos_api.app.Database", lambda _settings, **_kwargs: Database())

    def pending_submit(*_args, **_kwargs):
        entered.set()
        assert release.wait(5)
        return {"file_id": "00000000-0000-0000-0000-000000000001", "status": "QUEUED"}

    monkeypatch.setattr("algoos_api.app.submit", pending_submit)
    monkeypatch.setattr("algoos_api.app.lookup", lambda *_a: {"status": "QUEUED", "submitted_at": "2026-12-08"})
    pause = tmp_path / "pause.json"
    settings = replace(
        Settings(),
        planning_mode="dynamic",
        default_strategy="cache_aware",
        placement_plan_path=None,
        role_manifest_path=None,
        api_token="",
        deployment_pause_file=pause,
    )
    client = TestClient(create_app(settings))
    responses = []
    thread = threading.Thread(
        target=lambda: responses.append(
            client.post("/api/v1/submissions", json={"problem_id": "sum", "source": "int main(){return 0;}"})
        )
    )
    thread.start()
    try:
        assert entered.wait(5)
        assert client.get("/healthz").json()["submission_inflight"] == 1
        pause.write_text("{}")
        assert client.post("/api/v1/submissions", json={}).status_code == 503
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive() and responses[0].status_code == 202
    assert client.get("/healthz").json()["submission_inflight"] == 0
    client.close()


def test_drain_waits_for_http_inflight_even_with_empty_database(tmp_path, monkeypatch):
    from deploy.scripts.role_deployment import Target

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, *_args):
            return self

        def fetchone(self):
            return (0,)

    monkeypatch.setattr("psycopg.connect", lambda *_a, **_k: Connection())
    shared = tmp_path / "base.env"
    shared.write_text("ALGOOS_DB_DSN=postgresql://unused\n")
    target = Target(
        {
            "mode": "isolated_user",
            "root": str(tmp_path / "root"),
            "control": True,
            "cluster_id": "test",
            "shared_env_file": str(shared),
        }
    )
    record = {"transaction_id": "a" * 32}
    monkeypatch.setattr(target, "transaction", lambda _tx: (record, None, None, None))
    counters = iter([1, 0])
    monkeypatch.setattr(
        target,
        "api",
        lambda path, **_kwargs: (503, {}) if path != "/healthz" else (200, {"submission_inflight": next(counters)}),
    )
    result = target.quiesce({"transaction_id": "a" * 32, "timeout_s": 2})
    assert result["samples"][0]["jobs"] == 0 and result["samples"][0]["inflight_submissions"] == 1
    assert result["samples"][-1]["inflight_submissions"] == 0
    assert result["elapsed_seconds"] >= 0.15 and target.pause.exists()


def test_no_change_does_not_stop_services(tmp_path):
    manager, targets, payload = harness(tmp_path)
    for target in targets.values():
        target.current["signature"] = "new"
    assert manager.deploy(payload, "new")["status"] == "unchanged"
    assert all("begin" not in t.calls and "stop" not in t.calls for t in targets.values())


def test_worker_apply_failure_restores_all_targets(tmp_path):
    def fault(phase, machine):
        if phase == "files_applied" and machine == "worker":
            raise RuntimeError("injected worker failure")

    manager, targets, payload = harness(tmp_path, fault=fault)
    result = manager.deploy(payload, "new")
    assert result["status"] == "rolled_back"
    assert all(t.current["signature"] == "old" and t.tx is None for t in targets.values())
    assert not targets["control"].paused


def test_lost_commit_decision_response_never_rolls_back(tmp_path):
    manager, targets, payload = harness(tmp_path)
    targets["control"].lost_decision_reply = True
    assert manager.deploy(payload, "new")["status"] == "applied"
    assert all("rollback" not in t.calls for t in targets.values())


def test_pending_committed_metadata_recovers_on_next_run(tmp_path):
    manager, targets, payload = harness(tmp_path)
    targets["worker"].commit_failure = True
    first = manager.deploy(payload, "new")
    assert first["status"] == "committed_pending_recovery" and targets["control"].paused
    assert all("rollback" not in t.calls for t in targets.values())
    targets["worker"].commit_failure = False
    second = manager.deploy(payload, "new")
    assert second["status"] == "unchanged"
    assert all(t.current["signature"] == "new" and t.tx is None for t in targets.values())
    assert not targets["control"].paused
