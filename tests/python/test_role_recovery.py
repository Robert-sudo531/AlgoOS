"""Stopped-only task recovery, process-owned locks and operator-file preservation."""

from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from algoos_config import NodeConfig
from algoos_nodes.resource_runtime import ResourceError, recover_stopped, slice_name


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    node = "eval-recovery"
    work, cache = tmp_path / "work", tmp_path / "cache"
    profile = tmp_path / "profile.json"
    profile.write_text(
        json.dumps(
            {
                "node_id": node,
                "role": "eval",
                "slice": slice_name(node),
                "worker_service": f"algoos-eval-worker@{node}.service",
                "agent_service": f"algoos-eval-agent@{node}.service",
            }
        )
    )
    config = NodeConfig(
        node_id=node,
        role="eval",
        native_socket=str(tmp_path / "sock"),
        work_root=str(work),
        cache_root=str(cache),
        machine_id="test-machine",
        resource_profile=str(profile),
    )
    work.mkdir()
    (work / "case-123-456").mkdir()
    (work / "case-123-456/stdout.out").write_text("3\n")
    (work / "cache_staging/algoos-job-abcdefgh").mkdir(parents=True)
    (work / "cache_staging/algoos-job-abcdefgh/input.in").write_text("1 2\n")
    (work / "case-notes").mkdir()
    (work / "case-notes/keep.txt").write_text("operator notes")
    (cache / "input").mkdir(parents=True)
    (cache / "input/verified.in").write_text("persistent cache")
    (cache / "input/.part-abcdefgh").write_text("unfinished write")
    calls = []

    def stopped(command, **_kwargs):
        calls.append(command)
        return SimpleNamespace(stdout="ActiveState=inactive\nControlGroup=\n")

    monkeypatch.setattr("algoos_nodes.resource_runtime.subprocess.run", stopped)
    return config, work, cache, profile, calls


def test_explicit_recovery_preserves_verified_cache_and_operator_notes(recovery):
    config, work, cache, _profile, calls = recovery
    result = recover_stopped(config, user_manager=True)
    assert len(result["removed"]) == 3 and not result["services_started"]
    assert not (work / "case-123-456").exists()
    assert not list((work / "cache_staging").iterdir())
    assert not (cache / "input/.part-abcdefgh").exists()
    assert (cache / "input/verified.in").read_text() == "persistent cache"
    assert (work / "case-notes/keep.txt").read_text() == "operator notes"
    assert len(calls) == 2 and all("--user" in call for call in calls)
    assert recover_stopped(config, user_manager=True)["removed"] == []


@pytest.mark.parametrize("state", ["active", "activating", "deactivating"])
def test_recovery_refuses_live_or_transitioning_services(recovery, monkeypatch, state):
    config, work, _cache, _profile, _calls = recovery
    monkeypatch.setattr(
        "algoos_nodes.resource_runtime.subprocess.run",
        lambda *_a, **_k: SimpleNamespace(stdout=f"ActiveState={state}\nControlGroup=\n"),
    )
    with pytest.raises(ResourceError, match="stopped"):
        recover_stopped(config)
    assert (work / "case-123-456/stdout.out").exists()


def test_recovery_validates_whole_set_before_deleting_any_directory(recovery):
    config, work, _cache, _profile, _calls = recovery
    (work / "cache_staging/algoos-job-abcdefgh/outside").symlink_to(work / "case-notes")
    with pytest.raises(ResourceError, match="symlinks"):
        recover_stopped(config)
    assert (work / "case-123-456/stdout.out").exists()
    assert (work / "case-notes/keep.txt").exists()


def test_other_service_identity_is_never_used_for_cleanup(recovery):
    config, work, _cache, profile, calls = recovery
    data = json.loads(profile.read_text())
    data["worker_service"] = "unrelated.service"
    profile.write_text(json.dumps(data))
    with pytest.raises(ResourceError, match="identity"):
        recover_stopped(config)
    assert not calls and (work / "case-123-456/stdout.out").exists()


def test_worker_process_lock_blocks_recovery_even_with_inactive_snapshot(recovery, monkeypatch):
    config, work, _cache, _profile, _calls = recovery
    # subprocess.run is patched only for systemctl, so launch a real second process with Popen.
    code = (
        'import fcntl,sys; f=open(sys.argv[1],"a+"); fcntl.lockf(f,fcntl.LOCK_SH); '
        'print("locked",flush=True); sys.stdin.read()'
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(work / ".runtime.lock")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(ResourceError, match="in use"):
            recover_stopped(config)
        assert (work / "case-123-456/stdout.out").exists()
    finally:
        child.communicate("", timeout=5)


def test_no_profile_means_no_recovery(recovery):
    from dataclasses import replace

    config, work, _cache, _profile, _calls = recovery
    with pytest.raises(ResourceError, match="profile"):
        recover_stopped(replace(config, resource_profile=None))
    assert (work / "case-123-456/stdout.out").exists()
