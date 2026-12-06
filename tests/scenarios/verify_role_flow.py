"""P4.3 real isolated role-control flow; existing KVMs and data remain untouched."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path[:0] = [
        str(ROOT),
        str(ROOT / "tests/support"),
        str(ROOT / "nodes/control/python"),
        str(ROOT / "nodes/data/python"),
        str(ROOT / "nodes/workers/public/python"),
    ]
    import nats
    from algoos_testing.local_cluster import _wait_until
    from algoos_testing.role_cluster import RoleCluster

    args.output.mkdir(parents=True)
    evidence = []
    admission = {}
    limits = []
    containers = []
    with RoleCluster(planner=args.planner, log_dir=args.output / "logs", startup_timeout=60) as cluster:
        containers = list(cluster.container_names)
        health = cluster.client.get("/healthz").json()
        assert health["planning_mode"] == "roles"
        roster = json.loads(cluster.roster_file.read_bytes())
        (args.output / "role_roster.json").write_bytes(cluster.roster_file.read_bytes())
        for source in ["role_input.json", "deployment_plan.json", "runtime_policy.json"]:
            shutil.copyfile(cluster.root / source, args.output / source)
        nodes = cluster.list_nodes()
        for node in cluster.node_ids:
            row = next(r for r in nodes if r["node_id"] == node)
            expected = next(r for r in roster["nodes"] if r["node_id"] == node)
            assert row["admitted"] and row["slots_total"] == expected["slots_total"]
            assert row["resource_profile_sha256"] == expected["profile_sha256"]
            record = cluster.records[node]
            path = cluster.ctl("show", record["slice"], "--property=ControlGroup", "--value").stdout.strip()
            group = Path("/sys/fs/cgroup") / path.lstrip("/")
            cpu = tuple(map(int, (group / "cpu.max").read_text().split()))
            memory = int((group / "memory.max").read_text())
            assert cpu == (record["cpu_quota_us"], record["cpu_period_us"]) and memory == record["memory_max_bytes"]
            limits.append({"node_id": node, "machine_id": expected["machine_id"], "cpu_max": cpu, "memory_max": memory})
        print("[通过] 四个真实Agent按规划ID注册, 槽位、配置指纹与内核限额一致", flush=True)
        selected = cluster.eval_node_ids[0]
        valid = json.loads(cluster.redis_client.get("algoos:heartbeat:" + selected))
        bad = dict(valid)
        bad["slots_total"] += 1

        # Use the policy's heartbeat subject rather than a task-placement route.
        from algoos_config import Settings, load_policy

        policy = load_policy(Settings(planning_mode="dynamic", default_strategy="cache_aware"))

        async def send(payload):
            client = await nats.connect(cluster.env["ALGOOS_NATS_URL"])
            await client.publish(policy["transport"]["heartbeat_subject"], json.dumps(payload).encode())
            await client.flush()
            await client.close()

        asyncio.run(send(bad))

        def revoked():
            row = next(r for r in cluster.list_nodes() if r["node_id"] == selected)
            if row["status"] == "DEAD" and row["admission_error"]:
                admission["rejected"] = row
                return True
            return False

        _wait_until(revoked, 8, "mismatched heartbeat admission revocation")
        asyncio.run(send(valid))
        _wait_until(
            lambda: next(r for r in cluster.list_nodes() if r["node_id"] == selected)["admitted"],
            8,
            "valid profile readmission",
        )
        response = cluster.client.post(
            "/api/v1/submissions",
            json={"problem_id": "a_plus_b", "language": "cpp17", "source": "int main(){return 0;}", "strategy": "fcfs"},
        )
        assert response.status_code == 400
        print("[通过] 错误容量撤销准入后可恢复; 新模式拒绝fcfs, 不使用旧位置计划", flush=True)
        cases = [
            ("a_plus_b", "a_plus_b.cpp", "AC"),
            ("a_plus_b", "compile_error.cpp", "CE"),
            ("special_pair", "special_correct.cpp", "AC"),
            ("special_pair", "special_wrong.cpp", "WA"),
        ]
        for problem, filename, expected in cases:
            source = (ROOT / "tests/fixtures/submissions" / filename).read_text()
            file_id = cluster.submit(problem, source, evaluation_mode="all_cases", strategy="cache_aware")
            view = cluster.wait_cases_terminal(file_id, timeout=90)
            raw = [
                r[0]
                for r in cluster.query("SELECT result FROM eval_results WHERE file_id=%s ORDER BY sequence", (file_id,))
            ]
            if view["verdict"] != expected:
                (args.output / "failed_case.json").write_text(json.dumps({"view": view, "raw": raw}, indent=2))
            assert view["verdict"] == expected, {"view": view, "raw": raw}
            if expected == "CE":
                assert not raw and not view["per_test"]
                assert (
                    cluster.query(
                        "SELECT count(*) FROM outbox WHERE file_id=%s AND payload->>'type'='eval_task'", (file_id,)
                    )[0][0]
                    == 0
                )
            else:
                assert raw
                for result in raw:
                    assert result["runtime_identity"]["node_id"] == result["node_id"]
                    assert result["node_id"] in cluster.eval_node_ids
                    assert not any(k in result for k in ["plan_id", "planned_node", "plan_fallback_reason"])
                    if problem == "special_pair":
                        assert result["source"] == "special"
                        assert result["special_runtime_identity"]["node_id"] in cluster.special_node_ids
                dispatch = [
                    r[0]
                    for r in cluster.query(
                        "SELECT payload FROM outbox WHERE file_id=%s AND payload->>'type'='eval_task'", (file_id,)
                    )
                ]
                assert dispatch and all(
                    d["role_roster_sha256"] == health["role_roster_sha256"] and d["effective_strategy"] == "cache_aware"
                    for d in dispatch
                )
            evidence.append({"case": filename, "expected": expected, "view": view, "raw_eval_results": raw})
            print(f"[通过] {filename}: {view['verdict']}, 真实编译/运行/判定及持久化查询完成", flush=True)
        final_nodes = cluster.list_nodes()
        s3 = {"mode": cluster.s3_mode, "image": cluster.s3_image}
    (args.output / "cases.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    (args.output / "nodes.json").write_text(json.dumps(final_nodes, ensure_ascii=False, indent=2) + "\n")
    (args.output / "admission.json").write_text(json.dumps(admission, ensure_ascii=False, indent=2) + "\n")
    (args.output / "limits.json").write_text(json.dumps(limits, ensure_ascii=False, indent=2) + "\n")
    proof = {
        "scope": "P4.3 real isolated local role deployment and online dispatch",
        "status": "PASSED",
        "executed_by": args.actor,
        "data_source": "cluster",
        "cluster_type": "local_isolated_user_systemd",
        "object_store": s3,
        "policy": "cache_aware",
        "cases": 4,
        "registered_execution_instances": len(limits),
        "real_CXX_workers": True,
        "shared_and_per_job_cgroups": True,
        "namespaces": False,
        "seccomp": False,
        "admission_revocation_and_readmission": True,
        "legacy_preferred_task_positions_used": False,
        "containers_owned_and_cleaned": containers,
        "existing_KVM_migration": "NOT_RUN per user scope decision",
        "not_run": ["real six-VM rollout", "P5 performance/recovery matrix", "Git commit/push/merge"],
    }
    (args.output / "manifest.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
    print("P4.3本机隔离接入验证通过; 真实六机迁移仍保留待办", flush=True)


if __name__ == "__main__":
    main()
