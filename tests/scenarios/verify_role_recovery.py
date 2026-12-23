"""P5.2 local roles-mode verdict/recovery checks; only disposable resources."""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def source_hashes():
    return {
        str(p.relative_to(ROOT)): "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()
        for directory in ("nodes", "deploy", "planning", "protocol", "tests")
        for p in sorted((ROOT / directory).rglob("*"))
        if p.is_file()
        and not {"__pycache__", ".ruff_cache", ".pytest_cache", "build", "work"}.intersection(p.parts)
        and p.suffix != ".pyc"
    }


class Verification:
    def __init__(self, cluster, output, proof):
        from algoos_config import Settings, load_policy
        from algoos_nodes.native_client import NativeClient

        self.c, self.output, self.proof = cluster, output, proof
        self.policy = load_policy(Settings(planning_mode="dynamic", default_strategy="cache_aware"))
        self.clients = {n: NativeClient(self.config(n)["native_socket"], timeout=2) for n in cluster.eval_node_ids}

    def config(self, node):
        return json.loads(self.c.node_configs[node].read_bytes())

    def save(self):
        write_json(self.output / "manifest.json", self.proof)

    def record(self, name, detail):
        write_json(self.output / (name + ".json"), detail)
        self.proof["cases"].append({"case": name, "status": "PASSED", "details": name + ".json"})
        self.save()
        print(f"[通过] {name}", flush=True)

    def wait(self, predicate, label, timeout=45):
        from algoos_testing.local_cluster import _wait_until

        _wait_until(predicate, timeout, label)

    def raw(self, file_id):
        return [
            r[0] for r in self.c.query("SELECT result FROM eval_results WHERE file_id=%s ORDER BY sequence", (file_id,))
        ]

    def submit(self, name, problem="a_plus_b", mode="all_cases"):
        source = (ROOT / "tests/fixtures/submissions" / name).read_text()
        return self.c.submit(problem, source, evaluation_mode=mode, strategy="cache_aware")

    def final(self, file_id, verdict, timeout=90):
        view = self.c.wait_cases_terminal(file_id, timeout=timeout)
        write_json(self.output / "last_view.json", view)
        require(view["verdict"] == verdict, f"{file_id}: expected {verdict}, got {view}")
        require(
            not self.c.query(
                "SELECT judge_id FROM eval_results WHERE file_id=%s GROUP BY judge_id HAVING count(*)>1", (file_id,)
            ),
            "duplicate result rows",
        )
        for result in self.raw(file_id):
            if result["source"] != "fallback":
                require(result["runtime_identity"]["node_id"] == result["node_id"], "result identity changed")
            require(
                not any(k in result for k in ("plan_id", "planned_node", "plan_fallback_reason")),
                "legacy task plan leaked into roles mode",
            )
        return view

    def active_node(self):
        selected = []

        def probe():
            for node, client in self.clients.items():
                if client.ping().get("active", 0) > 0:
                    selected.append(node)
                    return True
            return False

        self.wait(probe, "real running native evaluation", timeout=25)
        return selected[0]

    def work(self, node):
        root = Path(self.config(node)["work_root"])
        return [
            {"path": str(p.relative_to(root)), "bytes": p.stat().st_size}
            for p in sorted(root.rglob("*"))
            if p.is_file() and p.name != ".runtime.lock"
        ]

    def kill(self, node, *, worker=False):
        item = self.c.records[node]
        units = [item["agent_service"], *([item["worker_service"]] if worker else [])]
        self.c.ctl("kill", "--kill-whom=all", "--signal=SIGKILL", *units)
        # Explicit stop cancels Restart=on-failure; it does not rely on a timing race with reaper.
        self.c.ctl("stop", *units)

    def start_node(self, node):
        item = self.c.records[node]
        self.c.ctl("start", item["worker_service"])
        self.c._wait_socket(Path(self.config(node)["native_socket"]), node)
        self.c.ctl("start", item["agent_service"])
        self.wait(lambda: any(r["node_id"] == node and r["admitted"] for r in self.c.list_nodes()), "node readmission")

    def recover(self, node, *, expect_rejected=False):
        record = self.c.records[node]
        command = [
            sys.executable,
            str(ROOT / "deploy/scripts/run_role_worker.py"),
            "--role",
            record["role"],
            "--node-id",
            node,
            "--config",
            str(self.c.node_configs[node]),
            "--recover-stopped",
            "--user-manager",
        ]
        environment = self.c.env | {
            key: os.environ[key] for key in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if key in os.environ
        }
        environment.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        run = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=20)
        if expect_rejected:
            require(
                run.returncode == 1 and ("in use" in run.stdout or "stopped" in run.stdout),
                f"live recovery was not refused: {run.stdout} {run.stderr}",
            )
            return {"status": "rejected_while_running", "output": run.stdout.strip()}
        require(run.returncode == 0, f"stopped recovery failed: {run.stdout} {run.stderr}")
        return json.loads(run.stdout)

    def verdicts(self):
        rows = []
        for problem, filename, expected in [
            ("a_plus_b", "a_plus_b.cpp", "AC"),
            ("a_plus_b", "wrong_answer.cpp", "WA"),
            ("a_plus_b", "compile_error.cpp", "CE"),
            ("a_plus_b", "runtime_error.cpp", "RE"),
            ("a_plus_b", "return_125.cpp", "RE"),
            ("a_plus_b", "crash_signal.cpp", "RE"),
            ("a_plus_b", "time_limit.cpp", "TLE"),
            ("a_plus_b", "output_limit.cpp", "WA"),
            ("special_pair", "special_correct.cpp", "AC"),
            ("special_pair", "special_wrong.cpp", "WA"),
        ]:
            started = time.monotonic()
            file_id = self.submit(filename, problem)
            view = self.final(file_id, expected)
            if expected == "CE":
                require(not view["per_test"] and not self.raw(file_id), "CE dispatched test points")
            if problem == "special_pair":
                require(
                    all(
                        r["source"] == "special" and r["special_runtime_identity"]["role"] == "special"
                        for r in self.raw(file_id)
                    ),
                    "special producer identity missing",
                )
            rows.append(
                {
                    "fixture": filename,
                    "elapsed_seconds": round(time.monotonic() - started, 4),
                    "view": view,
                    "raw": self.raw(file_id),
                }
            )
            print(f"[通过] 判定 {filename}: {expected}", flush=True)
        self.record("verdict_regression", rows)
        self.c.ctl("stop", *(self.c.records[n]["agent_service"] for n in self.c.compile_node_ids))
        source = (ROOT / "tests/fixtures/submissions/a_plus_b.cpp").read_text() + "\n// P5.2 isolated bad source hash\n"
        file_id = self.c.submit("a_plus_b", source, evaluation_mode="all_cases")
        digest = self.c.query("SELECT source_hash FROM submissions WHERE file_id=%s", (file_id,))[0][0]
        key = "source/" + digest.removeprefix("sha256:") + ".cpp"
        try:
            self.c.put_object(key, b"wrong hash")
            self.c.ctl("start", *(self.c.records[n]["agent_service"] for n in self.c.compile_node_ids))
            view = self.final(file_id, "SE")
            require(not view["per_test"], "source hash error dispatched eval")
            self.record("bad_source_hash", view)
        finally:
            self.c.put_object(key, source.encode())
            self.c.ctl("start", *(self.c.records[n]["agent_service"] for n in self.c.compile_node_ids))
        file_id = self.submit("wrong_answer.cpp", mode="ordered_short_circuit")
        self.record("ordered_short_circuit", self.final(file_id, "WA"))
        file_id = self.submit("sleepy.cpp")
        self.active_node()
        self.c.cancel(file_id)
        self.record("user_cancel", self.final(file_id, "CANCELLED"))

    def admission(self):
        import nats

        node = self.c.eval_node_ids[0]
        valid = json.loads(self.c.redis_client.get("algoos:heartbeat:" + node))
        invalid = copy.deepcopy(valid)
        invalid["slots_total"] += 1

        async def send(value):
            client = await nats.connect(self.c.env["ALGOOS_NATS_URL"])
            try:
                await client.publish(self.policy["transport"]["heartbeat_subject"], json.dumps(value).encode())
                await client.flush()
            finally:
                await client.close()

        asyncio.run(send(invalid))
        rejected = []

        def revoked():
            row = next(r for r in self.c.list_nodes() if r["node_id"] == node)
            if row["status"] == "DEAD" and row["admission_error"]:
                rejected.append(row)
                return True
            return False

        self.wait(revoked, "bad advertised capacity revokes admission", timeout=8)
        asyncio.run(send(valid))
        self.wait(
            lambda: next(r for r in self.c.list_nodes() if r["node_id"] == node)["admitted"],
            "valid heartbeat restores admission",
        )
        self.record("capacity_revocation_readmission", {"invalid_heartbeat": invalid, "rejected": rejected[0]})

    def control_restart_and_order(self):
        import nats

        self.wait(
            lambda: (
                all(
                    json.loads(self.c.redis_client.get("algoos:heartbeat:" + n) or "{}").get("slots_used") == 0
                    for n in self.c.node_ids
                )
                and all(r["slots_used"] == 0 for r in self.c.list_nodes())
                and all(client.ping().get("active", 0) == 0 for client in self.clients.values())
            ),
            "idle registered capacities before control outage",
        )
        file_id = self.submit("recovery_sleep.cpp")
        self.wait(
            lambda: (
                self.c.query(
                    "SELECT count(*) FROM outbox WHERE file_id=%s "
                    "AND payload->>'type'='eval_task' AND published_at IS NOT NULL",
                    (file_id,),
                )[0][0]
                == 2
            ),
            "both real evaluation tasks published before stopping control",
            timeout=25,
        )
        self.active_node()
        self.c.stop_process("control", force=True)
        before = self.c.view(file_id)

        async def capture():
            client = await nats.connect(self.c.env["ALGOOS_NATS_URL"])
            try:
                js = client.jetstream()
                control = self.c.env["ALGOOS_CONTROL_NODE_ID"]
                subscription = await js.pull_subscribe_bind(
                    consumer="control-eval-" + control, stream=self.policy["transport"]["stream_name"]
                )
                result = []
                deadline = time.monotonic() + 20
                while len(result) < 2 and time.monotonic() < deadline:
                    try:
                        messages = await subscription.fetch(1, timeout=2)
                    except TimeoutError:
                        continue
                    for message in messages:
                        value = json.loads(message.data)
                        require(value["file_id"] == file_id, "unexpected pending result during isolated capture")
                        result.append(value)
                        await message.ack_sync()
                write_json(self.output / "transport_capture.json", {"captured": result, "view": self.c.view(file_id)})
                require(len(result) == 2, "did not capture two real Worker results while control was down")
                return result
            finally:
                await client.close()

        captured = asyncio.run(capture())
        require(not self.raw(file_id), "results persisted while control was stopped")
        # A test-only transport proxy reorders actual Worker messages; no fabricated verdicts.
        ordered = sorted(captured, key=lambda r: r["sequence"], reverse=True)
        for item in ordered:
            item["msg_id"] += ":p52-reordered"
            self.c.publish(self.policy["transport"]["eval_result_subject"], item)
        self.c.start_process("control", [sys.executable, "-m", "algoos_cli.main", "control"])
        view = self.final(file_id, "AC")
        order = self.c.query("SELECT sequence FROM eval_results WHERE file_id=%s ORDER BY created_at", (file_id,))
        require([r[0] for r in order] == [2, 1], f"real result arrival order not reversed: {order}")
        original = self.raw(file_id)
        for conflict in (False, True):
            duplicate = copy.deepcopy(original[0])
            duplicate["msg_id"] += ":conflict" if conflict else ":duplicate"
            if conflict:
                duplicate.update(verdict="WA", reason="ANSWER_MISMATCH")
            self.c.publish(self.policy["transport"]["eval_result_subject"], duplicate)
            self.wait(
                lambda msg_id=duplicate["msg_id"]: bool(
                    self.c.query("SELECT 1 FROM processed_messages WHERE msg_id=%s", (msg_id,))
                ),
                "duplicate acknowledgement",
            )
        require(
            self.raw(file_id) == original and self.c.view(file_id)["verdict"] == "AC",
            "duplicate/conflict changed committed results",
        )
        self.record(
            "control_restart_out_of_order_dedup",
            {"before_restart": before, "captured_real_results": captured, "persisted_order": order, "after": view},
        )

    def agent_and_node_recovery(self):
        file_id = self.submit("recovery_sleep.cpp")
        node = self.active_node()
        before = self.c.ctl(
            "show", self.c.records[node]["worker_service"], "--property=NRestarts", "--value"
        ).stdout.strip()
        self.kill(node)
        self.c.ctl("start", self.c.records[node]["agent_service"])
        view = self.final(file_id, "AC")
        after = self.c.ctl(
            "show", self.c.records[node]["worker_service"], "--property=NRestarts", "--value"
        ).stdout.strip()
        self.record(
            "agent_kill_redelivery",
            {
                "node": node,
                "worker_restarts_before": before,
                "worker_restarts_after": after,
                "view": view,
                "remaining_work": self.work(node),
            },
        )
        require(before == after, "Agent interruption unexpectedly restarted its Worker")
        rejected = self.recover(node, expect_rejected=True)
        self.c.ctl("stop", self.c.records[node]["agent_service"], self.c.records[node]["worker_service"])
        cleaned = self.recover(node)
        require(not self.work(node), "Agent crash snapshots were not recovered")
        self.start_node(node)
        self.record("agent_crash_stopped_cleanup", {"live_recovery": rejected, "stopped_recovery": cleaned})
        file_id = self.submit("recovery_sleep.cpp")
        node = self.active_node()
        case = next(r for r in self.c.view(file_id)["per_test"] if r["node_id"] == node and r["state"] == "DISPATCHED")
        original_judge = self.c.query(
            "SELECT judge_id FROM submission_cases WHERE file_id=%s AND test_id=%s", (file_id, case["test_id"])
        )[0][0]
        self.kill(node, worker=True)
        view = self.final(file_id, "AC")
        row = self.c.query(
            "SELECT target_node_id,dispatch_generation,judge_id,state FROM submission_cases "
            "WHERE file_id=%s AND test_id=%s",
            (file_id, case["test_id"]),
        )[0]
        require(
            row[0] != node and row[1] >= 2 and row[2] == original_judge and row[3] == "DONE",
            "dead-node reaper did not preserve judge identity and move task",
        )
        residue = self.work(node)
        write_json(self.output / "stopped_node_residue.json", {"node": node, "files": residue})
        cleaned = self.recover(node)
        require(not self.work(node), "strong-kill files remain after stopped recovery")
        self.start_node(node)
        fresh = self.final(self.submit("a_plus_b.cpp"), "AC")
        self.record(
            "dead_node_reaper_and_restart",
            {
                "dead_node": node,
                "case_row": row,
                "view": view,
                "residue_before": residue,
                "recovery": cleaned,
                "fresh_AC": fresh,
            },
        )

    def special_fallback(self):
        from uuid import uuid4

        from psycopg.types.json import Jsonb

        node = self.c.eval_node_ids[0]
        self.c.ctl("stop", self.c.records[node]["agent_service"], self.c.records[node]["worker_service"])
        self.c.redis_client.delete("algoos:heartbeat:" + node)
        try:
            config, checker = self.c.query("SELECT config,checker_hash FROM problems WHERE problem_id='special_pair'")[
                0
            ]
            input_hash, answer_hash = config["case_hashes"]["01"]
            output = b"0 5\n"
            output_hash = self.c.put_object("outobj/" + hashlib.sha256(output).hexdigest() + ".out", output)
            file_id = str(uuid4())
            judge_id = file_id + ":01:1"
            limits = dict(self.policy["special"]["checker_limits"])
            limits.update(input_hash=input_hash, answer_hash=answer_hash, checker_hash=checker, out_bytes=65536)
            self.c.execute(
                "INSERT INTO submissions(file_id,problem_id,source_hash,status,evaluation_mode) "
                "VALUES (%s,'special_pair',%s,'PENDING_SPECIAL','all_cases')",
                (file_id, "sha256:" + "a" * 64),
            )
            self.c.execute(
                "INSERT INTO submission_cases(file_id,test_id,sequence,attempt,judge_id,target_node_id,"
                "judge_mode,state,limits) VALUES (%s,'01',1,1,%s,%s,'special','PENDING_SPECIAL',%s)",
                (file_id, judge_id, node, Jsonb(limits)),
            )
            task = {
                "ver": 1,
                "type": "special_task",
                "msg_id": judge_id + ":p52-fallback",
                "file_id": file_id,
                "correlation_id": file_id,
                "problem_id": "special_pair",
                "test_id": "01",
                "sequence": 1,
                "attempt": 1,
                "judge_id": judge_id,
                "out_hash": output_hash,
                "ans_hash": answer_hash,
                "input_hash": input_hash,
                "checker_hash": checker,
                "test_bundle_hash": config.get("bundle_hash"),
                "limits": limits,
                "enqueue_seq": 1,
                "reply_to": {
                    "eval_node_id": node,
                    "session_id": "p52-expired-session",
                    "reply_topic": self.policy["transport"]["special_result_subject_template"].format(
                        target_eval_node=node
                    ),
                    "deadline_ms": int(time.time() * 1000) + 30000,
                },
                "fallback_topic": self.policy["transport"]["fallback_subject"],
                "emitted_at": "2026-12-06T00:00:00Z",
            }
            self.c.publish(self.policy["transport"]["special_task_subject"], task)
            view = self.final(file_id, "AC")
            raw = self.raw(file_id)
            require(
                raw[0]["source"] == "fallback" and raw[0]["special_runtime_identity"]["role"] == "special",
                "fallback lost actual special producer identity",
            )
            self.record(
                "special_fallback_stopped_eval",
                {
                    "orchestration": "test-seeded special task; real checker, broker and database",
                    "task": task,
                    "view": view,
                    "raw": raw,
                },
            )
        finally:
            self.start_node(node)

    def final_idle(self):
        stable = [None]

        def quiet():
            idle = all(
                json.loads(self.c.redis_client.get("algoos:heartbeat:" + n) or "{}").get("slots_used") == 0
                for n in self.c.node_ids
            ) and all(client.ping().get("active", 0) == 0 for client in self.clients.values())
            if not idle:
                stable[0] = None
                return False
            if stable[0] is None:
                stable[0] = time.monotonic()
            return time.monotonic() - stable[0] >= 3

        self.wait(quiet, "stable idle slots after redelivery")
        self.wait(
            lambda: all(
                json.loads(self.c.redis_client.get("algoos:heartbeat:" + n) or "{}").get("slots_used") == 0
                for n in self.c.node_ids
            ),
            "all Agent slots released",
        )
        files = {n: self.work(n) for n in self.c.node_ids}
        require(not any(files.values()), "task files remain at end of batch")
        self.record("final_slots_and_work_cleanup", {"work_files": files, "nodes": self.c.list_nodes()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path[:0] = [
        str(ROOT),
        *[
            str(ROOT / p)
            for p in ("tests/support", "nodes/control/python", "nodes/data/python", "nodes/workers/public/python")
        ],
    ]
    from algoos_testing.role_cluster import RoleCluster

    args.output.mkdir(parents=True)
    proof = {
        "scope": "P5.2 local roles-mode verdict and recovery",
        "status": "FAILED",
        "executed_by": args.actor,
        "data_source": "cluster",
        "cluster_type": "local_isolated_user_systemd",
        "policy": "cache_aware",
        "namespaces": False,
        "seccomp": False,
        "shared_and_per_job_cgroups": True,
        "source_sha256": source_hashes(),
        "cases": [],
        "not_run": [
            "six-VM migration",
            "cross-machine performance/network calibration",
            "production isolation",
            "Git commit/push/merge",
        ],
    }
    write_json(args.output / "manifest.json", proof)
    cluster = RoleCluster(
        planner=args.planner,
        log_dir=args.output / "logs",
        startup_timeout=60,
        extra_env={
            "ALGOOS_STALE_SECONDS": "4",
            "ALGOOS_REAPER_INTERVAL": "0.5",
            "ALGOOS_EVAL_ACK_WAIT": "3",
            "ALGOOS_CONTROL_ACK_WAIT": "3",
        },
    )
    started = time.monotonic()
    try:
        with cluster:
            proof["owned_containers"] = list(cluster.container_names)
            proof["owned_units"] = list(cluster.units) + list(cluster.slices)
            proof["services"] = {
                "postgres": cluster.query("SHOW server_version")[0][0],
                "object_store": cluster.s3_mode,
                "minio_image": cluster.s3_image,
            }
            for name in ("role_input.json", "deployment_plan.json", "runtime_policy.json"):
                (args.output / name).write_bytes((cluster.root / name).read_bytes())
            (args.output / "role_roster.json").write_bytes(cluster.roster_file.read_bytes())
            verifier = Verification(cluster, args.output, proof)
            verifier.verdicts()
            verifier.admission()
            verifier.control_restart_and_order()
            verifier.agent_and_node_recovery()
            verifier.special_fallback()
            verifier.final_idle()
        proof["status"] = "PASSED"
    except Exception as error:
        proof["error"] = str(error)
        print(f"P5.2 验收失败: {error}", file=sys.stderr, flush=True)
    finally:
        proof["elapsed_seconds"] = round(time.monotonic() - started, 4)
        write_json(args.output / "manifest.json", proof)
    if proof["status"] != "PASSED":
        return 1
    print(f"P5.2 本机链路与恢复验收通过; 证据: {args.output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
