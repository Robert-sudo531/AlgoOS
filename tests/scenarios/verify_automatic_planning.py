"""Real R2 local rollout: first apply, no-op, drain/cutover, rollback and final verdicts."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    build = args.build_dir.resolve()
    os.environ["ALGOOS_TEST_NATIVE_BUILD"] = str(build / "cpp")
    sys.dont_write_bytecode = True
    sys.path[:0] = [
        str(ROOT),
        *[
            str(ROOT / p)
            for p in ("tests/support", "nodes/control/python", "nodes/data/python", "nodes/workers/public/python")
        ],
    ]
    from algoos_testing.automatic_cluster import AutomaticCluster

    from deploy.offline.automatic_deployment import Transport, load_config
    from deploy.offline.run_planning import run_planning

    proof = {
        "scope": "R2 real local automatic rollout and rollback",
        "status": "FAILED",
        "executed_by": args.actor,
        "data_source": "cluster",
        "cluster_type": "local_isolated_user_systemd",
        "namespaces": False,
        "seccomp": False,
        "shared_and_per_job_cgroups": True,
        "cases": [],
        "not_run": [
            "six-VM migration",
            "real remote SSH rollout",
            "cross-machine performance",
            "production isolation",
            "Git commit/push/merge",
        ],
    }
    save(args.output / "manifest.json", proof)
    cluster = AutomaticCluster(planner=build / "planning/algoos-plan", log_dir=args.output / "logs", startup_timeout=60)
    try:
        with cluster:
            proof["owned_containers"] = list(cluster.container_names)
            proof["minio_image"] = cluster.s3_image
            options = {"budget": 4, "iterations": 12}

            def execute(name, *, fault=None):
                result = run_planning(
                    cluster.input_path,
                    args.output / "runs",
                    planner=build / "planning/algoos-plan",
                    deployment_config=cluster.deployment_config,
                    options=options,
                    fault=fault,
                )
                save(args.output / (name + ".json"), result)
                print(f"[结果] {name}: {result['status']}/{result['deployment']}", flush=True)
                return result

            first = execute("initial_apply")
            assert first["status"] == "ready" and first["deployment"] == "applied", first
            state = cluster.refresh_nodes()
            proof["cases"].append(
                {"case": "initial_apply", "status": "PASSED", "nodes": [n["node_id"] for n in state["nodes"]]}
            )
            cfg = load_config(cluster.deployment_config)
            target = Transport(cfg["targets"]["local-host"])
            pids = {
                u: cluster.ctl("show", u, "--property=MainPID", "--value").stdout.strip()
                for u in state["units"]
                if u.endswith(".service")
            }
            no_change = execute("unchanged")
            assert no_change["status"] == "ready" and no_change["deployment"] == "unchanged", no_change
            assert pids == {u: cluster.ctl("show", u, "--property=MainPID", "--value").stdout.strip() for u in pids}
            proof["cases"].append({"case": "unchanged_no_restart", "status": "PASSED"})
            ac = cluster.submit(
                "a_plus_b", (ROOT / "tests/fixtures/submissions/a_plus_b.cpp").read_text(), evaluation_mode="all_cases"
            )
            assert cluster.wait_cases_terminal(ac, timeout=90)["verdict"] == "AC"
            input_doc = json.loads(cluster.input_path.read_text())
            input_doc["machines"][0]["cpu_cores"] = 3
            cluster.input_path.write_text(json.dumps(input_doc))
            injection = {}

            def drain_hook(phase, machine):
                if phase == "prepared" and "file_id" not in injection:
                    injection["file_id"] = cluster.submit(
                        "a_plus_b",
                        (ROOT / "tests/fixtures/submissions/recovery_sleep.cpp").read_text(),
                        evaluation_mode="all_cases",
                    )
                if phase == "drained":
                    response = cluster.client.post(
                        "/api/v1/submissions", json={"problem_id": "a_plus_b", "source": "int main(){return 0;}"}
                    )
                    assert response.status_code == 503
                    assert cluster.view(ac)["verdict"] == "AC"
                    injection["gate_and_query"] = True

            changed = execute("drain_and_cutover", fault=drain_hook)
            assert changed["status"] == "ready" and changed["deployment"] == "applied", changed
            report = json.loads((Path(changed["output"]) / "planning_report.json").read_text())
            assert report["deployment"]["drain"]["elapsed_seconds"] > 0.2
            assert injection["gate_and_query"] and cluster.wait_cases_terminal(injection["file_id"])["verdict"] == "AC"
            prior = cluster.refresh_nodes()
            assert prior["signature"] != state["signature"]
            proof["cases"].append(
                {
                    "case": "drain_gate_query_and_cutover",
                    "status": "PASSED",
                    "accepted_file_id": injection["file_id"],
                    "old_signature": state["signature"],
                    "new_signature": prior["signature"],
                }
            )
            before_files = {
                name: target.call("status")["current"]["file_sha256"][name] for name in prior["file_sha256"]
            }
            input_doc["machines"][0]["cpu_cores"] = 4
            cluster.input_path.write_text(json.dumps(input_doc))

            def fail_apply(phase, machine):
                if phase == "files_applied":
                    raise RuntimeError("test-injected failure after writing new files")

            failed = execute("automatic_rollback", fault=fail_apply)
            assert failed["status"] == "failed" and failed["deployment"] == "rolled_back", failed
            restored = target.call("status")
            assert restored["current"]["signature"] == prior["signature"] and not restored["transaction"]
            assert restored["current"]["file_sha256"] == before_files
            assert not restored["ingress_paused"]
            assert cluster.view(ac)["verdict"] == "AC"
            proof["cases"].append(
                {"case": "automatic_rollback", "status": "PASSED", "restored_signature": prior["signature"]}
            )
            post = execute("successful_retry")
            assert post["status"] == "ready" and post["deployment"] == "applied", post
            verdicts = []
            for problem, name, expected in [
                ("a_plus_b", "a_plus_b.cpp", "AC"),
                ("a_plus_b", "compile_error.cpp", "CE"),
                ("a_plus_b", "wrong_answer.cpp", "WA"),
                ("special_pair", "special_correct.cpp", "AC"),
                ("special_pair", "special_wrong.cpp", "WA"),
            ]:
                file_id = cluster.submit(
                    problem, (ROOT / "tests/fixtures/submissions" / name).read_text(), evaluation_mode="all_cases"
                )
                view = cluster.wait_cases_terminal(file_id, timeout=90)
                assert view["verdict"] == expected, view
                verdicts.append(view)
                print(f"[通过] 最终提交 {name}: {expected}", flush=True)
            save(args.output / "final_verdicts.json", verdicts)
            proof["cases"].append({"case": "post_rollout_verdicts", "status": "PASSED", "submissions": 5})
            proof["final_health"] = target.call("health")
            proof["owned_units"] = sorted(cluster.owned_units())
        proof["status"] = "PASSED"
    except Exception as error:
        proof["error"] = str(error)
        print(f"R2 本机验收失败: {error}", file=sys.stderr, flush=True)
    save(args.output / "manifest.json", proof)
    if proof["status"] != "PASSED":
        return 1
    print(f"R2 本机自动部署与回退通过; 证据: {args.output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
