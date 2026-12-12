"""Runtime package integrity, joint systemd budgets and bounded cache leases."""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from algoos_config import load_node_config
from algoos_nodes.agent_base import NodeAgentBase
from algoos_nodes.cache import CacheError, LocalCache, digest_bytes
from algoos_nodes.native_client import NativeClient, NodeHealth
from algoos_nodes.resource_runtime import ResourceError, cpu_quota, service_units, slice_name, worker_capabilities

from deploy.offline.prepare_role_runtime import write_runtime
from deploy.offline.render_role_config import render_bundle
from deploy.scripts.install_role_runtime import apply_package, load_package, stage_package

ROOT = Path(__file__).resolve().parents[2]


class Store:
    def __init__(self, *values: bytes):
        self.values = {digest_bytes(v): v for v in values}
        self.calls = 0

    def fetch_verified(self, _category, digest, *, suffix, cap):
        del suffix
        self.calls += 1
        data = self.values[digest]
        assert len(data) <= cap
        return data


@pytest.mark.parametrize("capacity", [0, 3, 7, 100])
def test_live_job_files_survive_eviction_or_no_retention(tmp_path, capacity):
    store = Store(b"first", b"second!")
    cache = LocalCache(tmp_path / "cache", capacity, staging_max_bytes_per_job=32)
    with cache.job():
        first = cache.fetch(store, "input", digest_bytes(b"first"), 32)
        if cache.has("input", digest_bytes(b"first")):
            os.utime(cache.path_for("input", digest_bytes(b"first")), ns=(1, 1))
        second = cache.fetch(store, "answer", digest_bytes(b"second!"), 32)
        assert first.read_bytes() == b"first" and second.read_bytes() == b"second!"
        assert cache.stats()["bytes"] <= capacity
        assert not first.is_relative_to(cache.root)
    assert not first.exists() and not second.exists()
    assert not list(cache.staging_root.iterdir())


def test_snapshot_is_not_a_mutable_link_to_persistent_object(tmp_path):
    data = b"content"
    cache = LocalCache(tmp_path / "cache", 100)
    with cache.job():
        path = cache.fetch(Store(data), "bin", digest_bytes(data), 100)
        assert path.stat().st_mode & 0o100
        path.chmod(0o600)
        path.write_bytes(b"changed")
        assert cache.path_for("bin", digest_bytes(data)).read_bytes() == data


def test_job_caps_and_context_required(tmp_path):
    cache = LocalCache(tmp_path / "cache", 0, staging_max_bytes_per_job=5, max_jobs=1)
    store = Store(b"1234", b"ab")
    with pytest.raises(CacheError, match="context"):
        cache.fetch(store, "input", digest_bytes(b"1234"), 10)
    with cache.job():
        path = cache.fetch(store, "input", digest_bytes(b"1234"), 10)
        with pytest.raises(CacheError, match="staging"):
            cache.fetch(store, "answer", digest_bytes(b"ab"), 10)
        with pytest.raises(CacheError, match="concurrent"), cache.job():
            pass
    assert not path.exists()
    with pytest.raises(CacheError):
        cache.put("input", digest_bytes(b"1234"), b"1234")


def test_repeated_job_object_is_counted_once_and_hash_is_checked(tmp_path):
    data = b"1234"
    cache = LocalCache(tmp_path / "cache", 0, staging_max_bytes_per_job=4)
    with cache.job():
        first = cache.fetch(Store(data), "input", digest_bytes(data), 4)
        assert cache.fetch(Store(data), "input", digest_bytes(data), 4) == first
        with pytest.raises(CacheError, match="hash"):
            cache.fetch(SimpleNamespace(fetch_verified=lambda *_a, **_k: b"WRONG"), "answer", digest_bytes(data), 10)


@pytest.mark.parametrize("fails", [False, True])
def test_native_call_pins_snapshots_and_job_slot_after_owner_closes(tmp_path, fails):
    cache = LocalCache(tmp_path / "cache", 0, max_jobs=1)
    entered, release = threading.Event(), threading.Event()
    client = NativeClient("unused")
    errors = []

    def blocking_call(_payload):
        entered.set()
        assert release.wait(3)
        assert path.read_bytes() == b"in-use"
        if fails:
            raise RuntimeError("intentional native failure")
        return {"ok": True}

    client._call = blocking_call

    def call():
        try:
            client.call({"cmd": "run"})
        except RuntimeError as error:
            errors.append(str(error))

    with cache.job():
        path = cache.fetch(Store(b"in-use"), "input", digest_bytes(b"in-use"), 20)
        context = contextvars.copy_context()
        thread = threading.Thread(target=lambda: context.run(call))
        thread.start()
        assert entered.wait(2)
    assert path.exists()
    with pytest.raises(CacheError, match="concurrent"), cache.job():
        pass
    release.set()
    thread.join(3)
    assert not thread.is_alive() and not path.exists()
    assert bool(errors) is fails


@pytest.mark.parametrize(
    "field,value",
    [
        ("cache_max_bytes", True),
        ("cache_max_bytes", -1),
        ("staging_max_bytes_per_job", 0),
        ("staging_max_bytes_per_job", "64"),
        ("max_parallel", 1025),
    ],
)
def test_runtime_node_config_resource_types_are_strict(tmp_path, field, value):
    config = {
        "node_id": "eval-test",
        "role": "eval",
        "native_socket": "/tmp/sock",
        "work_root": "/tmp/work",
        "cache_root": "/tmp/cache",
        field: value,
    }
    path = tmp_path / "node.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        load_node_config(path)


@pytest.mark.asyncio
async def test_job_context_propagates_to_threads_and_isolated_concurrent_tasks(tmp_path):
    cache = LocalCache(tmp_path / "cache", 3, max_jobs=2)
    store = Store(b"alpha", b"beta")
    paths = []

    async def job(data):
        with cache.job():
            path = await asyncio.to_thread(cache.fetch, store, "input", digest_bytes(data), 20)
            paths.append(path)
            await asyncio.sleep(0.01)
            assert path.read_bytes() == data

    await asyncio.gather(job(b"alpha"), job(b"beta"))
    assert len({p.parent for p in paths}) == 2
    assert all(not p.exists() for p in paths)
    assert cache.stats()["bytes"] <= 3


@pytest.mark.asyncio
async def test_agent_handler_cleans_failed_job_and_releases_health(tmp_path):
    agent = object.__new__(NodeAgentBase)
    agent.config = SimpleNamespace(node_id="eval-runtime-test")
    agent.cache = LocalCache(tmp_path / "cache", 0, max_jobs=1)
    agent.semaphore = asyncio.Semaphore(1)
    agent.health = NodeHealth(1)
    message = SimpleNamespace(naks=0)

    async def nak():
        message.naks += 1

    message.nak = nak
    paths = []

    async def handler(_message):
        paths.append(await asyncio.to_thread(agent.cache.fetch, Store(b"data"), "input", digest_bytes(b"data"), 20))
        raise RuntimeError("intentional handler failure")

    await agent._run_handler(message, handler)
    assert message.naks == 1 and agent.health.running == 0
    assert not paths[0].exists()


@pytest.mark.asyncio
async def test_agent_cancellation_drains_native_use_before_snapshot_release(tmp_path):
    agent = object.__new__(NodeAgentBase)
    agent.config = SimpleNamespace(node_id="eval-runtime-test")
    agent.cache = LocalCache(tmp_path / "cache", 0)
    agent.semaphore = asyncio.Semaphore(1)
    agent.health = NodeHealth(1)
    entered, release = asyncio.Event(), asyncio.Event()
    paths = []

    async def handler(_message):
        path = await asyncio.to_thread(agent.cache.fetch, Store(b"native"), "input", digest_bytes(b"native"), 20)
        paths.append(path)
        entered.set()
        await release.wait()
        assert path.read_bytes() == b"native"

    task = asyncio.create_task(agent._run_handler(SimpleNamespace(), handler))
    await asyncio.wait_for(entered.wait(), 2)
    task.cancel()
    await asyncio.sleep(0.01)
    assert not task.done() and paths[0].exists() and agent.health.running == 1
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not paths[0].exists() and agent.health.running == 0


@pytest.mark.asyncio
async def test_cancelled_job_does_not_wait_on_network_or_recreate_files(tmp_path):
    cache = LocalCache(tmp_path / "cache", 0)
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    errors = []

    def fetch_verified(*_a, **_k):
        started.set()
        release.wait(5)
        return b"late"

    def fetch():
        try:
            return cache.fetch(SimpleNamespace(fetch_verified=fetch_verified), "input", digest_bytes(b"late"), 20)
        except CacheError as error:
            errors.append(str(error))
        finally:
            finished.set()

    async def job():
        with cache.job():
            await asyncio.to_thread(fetch)

    task = asyncio.create_task(job())
    assert await asyncio.to_thread(started.wait, 2)
    try:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 0.5)
    finally:
        release.set()
    assert await asyncio.to_thread(finished.wait, 2)
    assert errors and not list(cache.staging_root.iterdir())


@pytest.mark.parametrize("value", [True, -1, "10"])
def test_cache_capacity_types_are_strict(tmp_path, value):
    with pytest.raises(CacheError):
        LocalCache(tmp_path / "cache", value)


@pytest.mark.parametrize(
    "cores,quota,percentage",
    [
        (1.5, 1500000, "150%"),
        (0.125, 125000, "12.5%"),
        (0.001, 1000, "0.1%"),
        (1.65625, 1656200, "165.62%"),
        (0.054687, 54600, "5.46%"),
    ],
)
def test_representable_cpu_quota(cores: float, quota: int, percentage: str) -> None:
    q, period, text = cpu_quota(cores)
    assert q == quota and period == 1000000 and text == percentage
    assert q / period <= cores


@pytest.mark.parametrize("cores", [0, 0.0005, float("nan"), True])
def test_unrepresentable_cpu_is_rejected_not_silently_increased(cores):
    with pytest.raises(ResourceError):
        cpu_quota(cores)


def test_generated_units_share_one_slice_and_independent_slots():
    assert slice_name("eval-a_b") != slice_name("eval-a-b")
    units = service_units("eval", "eval-m3")
    for text in units.values():
        assert "Slice=" + slice_name("eval-m3") in text
        assert "EnvironmentFile=/etc/algoos/instances/eval-m3.env" in text
        assert "node-slots.env" not in text and "RuntimeDirectory=" not in text
    assert "Delegate=cpu memory pids" in units["algoos-eval-worker@eval-m3.service"]


@pytest.fixture(scope="module")
def runtime_source(tmp_path_factory):
    planner = Path(os.environ.get("ALGOOS_PLANNER_BINARY", ROOT / "build/plan/algoos-plan"))
    if not planner.is_file():
        pytest.skip("build planner or set ALGOOS_PLANNER_BINARY")
    root = tmp_path_factory.mktemp("runtime-package")
    original = ROOT / "planning/examples/role_input_evaluation.json"
    plan = root / "plan.json"
    plan.write_bytes(
        subprocess.run([str(planner), "roles-greedy", "--input", str(original)], capture_output=True, check=True).stdout
    )
    preview = root / "preview"
    render_bundle(original, plan, ROOT / "deploy/inventory/role_machines.example.json", planner, preview)
    policy = root / "policy.json"
    shutil.copyfile(ROOT / "deploy/inventory/role_runtime_policy.example.json", policy)
    package = root / "runtime"
    write_runtime(preview, policy, planner, "worker-a", package)
    return preview, policy, planner, package


def test_runtime_package_accounting_and_staging(runtime_source, tmp_path):
    package = runtime_source[3]
    manifest, files = load_package(package)
    assert manifest["activation_ready"] is False
    assert len(manifest["instances"]) == 2
    assert manifest["reservation"]["remaining_outside_instances_bytes"] >= manifest["outside_memory_floor_bytes"]
    target = tmp_path / "image"
    receipt = stage_package(package, target)
    assert receipt["deployment_executed"] is False
    before = {name: (target / name).stat().st_mtime_ns for name in files}
    assert stage_package(package, target) == receipt
    assert before == {name: (target / name).stat().st_mtime_ns for name in files}
    for item in manifest["instances"]:
        assert item["memory_max_bytes"] == item["workload_memory_bytes"] + item["overhead_memory_bytes"]
        config = load_node_config(target / "etc/algoos/nodes" / (item["node_id"] + ".json"))
        assert config.max_parallel == item["slots"]
    assert not (target / "etc/algoos/node-slots.env").exists()


def test_policy_insufficient_reserve_has_no_output(runtime_source, tmp_path):
    preview, source, planner, _package = runtime_source
    data = json.loads(source.read_bytes())
    for p in data["machines"]:
        p["instance_overhead_memory_bytes"] = 512 << 20
    policy = tmp_path / "bad-policy.json"
    policy.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="overhead"):
        write_runtime(preview, policy, planner, "worker-a", tmp_path / "rejected")
    assert not (tmp_path / "rejected").exists()


def test_conflicting_files_never_overwritten(runtime_source, tmp_path):
    package = runtime_source[3]
    manifest, files = load_package(package)
    target = tmp_path / "image"
    name = next(iter(files))
    path = target / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b"operator edits")
    with pytest.raises(ResourceError, match="differs"):
        stage_package(package, target)
    assert path.read_bytes() == b"operator edits"
    assert not (target / "var/lib/algoos/role-runtime").exists()
    assert manifest["example_only"] is True


def test_receipt_path_symlinks_and_live_root_alias_rejected(runtime_source, tmp_path):
    package = runtime_source[3]
    target = tmp_path / "image"
    (target / "var/lib/algoos").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (target / "var/lib/algoos/role-runtime").symlink_to(outside)
    with pytest.raises(ResourceError, match="symlink"):
        stage_package(package, target)
    assert not (target / "etc").exists() and not list(outside.iterdir())
    with pytest.raises(ResourceError, match="explicit"):
        stage_package(package, Path("/tmp/.."))


def test_example_package_cannot_apply_to_live_host(runtime_source, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    with pytest.raises(ResourceError, match="example"):
        apply_package(runtime_source[3], activate=True)


def test_changed_runtime_payload_is_rejected(runtime_source, tmp_path):
    package = tmp_path / "package"
    shutil.copytree(runtime_source[3], package)
    path = next((package / "root/etc/algoos/instances").glob("*.env"))
    path.write_text("ALGOOS_WORKERS=100\n")
    with pytest.raises(ResourceError):
        load_package(package)


@pytest.mark.parametrize(
    "field,value", [("disk_reserve_bytes", -1), ("outside_cpu_cores", -1), ("staging_bytes", True)]
)
def test_runtime_reservation_metadata_cannot_bypass_live_checks(runtime_source, tmp_path, field, value):
    package = tmp_path / "package"
    shutil.copytree(runtime_source[3], package)
    path = package / "manifest.json"
    data = json.loads(path.read_text())
    data[field] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ResourceError):
        load_package(package)


@pytest.mark.parametrize("role", ["compile", "eval", "special"])
def test_real_native_worker_capabilities(role):
    directory = os.environ.get("ALGOOS_WORKER_BIN_DIR")
    if not directory:
        pytest.skip("set ALGOOS_WORKER_BIN_DIR for native capability checks")
    data = worker_capabilities(Path(directory) / ("algoos-" + role), role)
    assert data["resource_api"] == 1
