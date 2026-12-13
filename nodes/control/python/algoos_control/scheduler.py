"""Eval-task dispatcher: windowed ordered short circuit + affinity routing."""

from __future__ import annotations

import time

from algoos_algorithms import NodeState, ReadyCase, assign
from algoos_data.database import Database
from algoos_protocol import normalize, utc_now

from .outbox import add_event
from .placement_plan import Plan
from .role_binding import RoleRoster

DISPATCH_BATCH = 64


def _alive_nodes(connection, alive_seconds: float = 15.0, roster: RoleRoster | None = None) -> list[NodeState]:
    if roster is not None:
        columns = [
            "node_id",
            "slots_total",
            "slots_used",
            "load_score",
            "cached_hashes",
            "role",
            "machine_id",
            "resource_profile_sha256",
            "runtime_api",
            "runtime_cpu_quota_us",
            "runtime_cpu_period_us",
            "runtime_memory_max_bytes",
        ]
        rows = connection.execute(
            "SELECT " + ",".join(columns) + " FROM eval_nodes WHERE role='eval' AND status='ALIVE' "
            "AND last_heartbeat > now() - make_interval(secs => %s) ORDER BY node_id "
            "FOR UPDATE SKIP LOCKED",
            (alive_seconds,),
        ).fetchall()
        accepted = [dict(zip(columns, row, strict=True)) for row in rows]
        nodes = [
            NodeState(
                node_id=r["node_id"],
                slots=r["slots_total"],
                running=r["slots_used"],
                load_score=float(r["load_score"]),
                cached_hashes=tuple(r["cached_hashes"] or []),
            )
            for r in accepted
            if roster.matches_row(r)
        ]
        return _reserved_nodes(connection, nodes)
    rows = connection.execute(
        "SELECT node_id, slots_total, slots_used, load_score, cached_hashes "
        "FROM eval_nodes WHERE role='eval' AND status='ALIVE' "
        "AND last_heartbeat > now() - make_interval(secs => %s) ORDER BY node_id "
        "FOR UPDATE SKIP LOCKED",
        (alive_seconds,),
    ).fetchall()
    nodes = []
    for node_id, total, used, load, cached in rows:
        hashes = cached if isinstance(cached, list) else []
        nodes.append(
            NodeState(
                node_id=node_id,
                slots=max(1, total),
                running=min(total, used),
                load_score=float(load or 0.0),
                cached_hashes=tuple(str(item) for item in hashes),
            )
        )
    return _reserved_nodes(connection, nodes)


def _reserved_nodes(connection, nodes: list[NodeState]) -> list[NodeState]:
    """Account committed assignments, not the last sampled heartbeat load.

    Node row locks serialize reservations across dispatchers. Results release
    a reservation after persistence; cancelled deliveries keep theirs until a
    result arrives. The Agent semaphore remains the local execution bound.
    """
    if not nodes:
        return []
    counts = dict(connection.execute(
        "SELECT sc.target_node_id, count(*) FROM submission_cases sc "
        "WHERE sc.target_node_id = ANY(%s) AND "
        "(sc.state IN ('DISPATCHED','PENDING_SPECIAL') OR "
        "(sc.state='CANCELLED' AND NOT EXISTS "
        "(SELECT 1 FROM eval_results er WHERE er.judge_id=sc.judge_id))) "
        "GROUP BY sc.target_node_id", ([node.node_id for node in nodes],),
    ).fetchall())
    return [NodeState(node_id=n.node_id, slots=n.slots, running=int(counts.get(n.node_id, 0)),
                      load_score=n.load_score, cached_hashes=n.cached_hashes) for n in nodes]


def _estimate_ms(case: dict) -> float:
    limits = case["limits"]
    # Compilation is already done; one case costs its CPU budget plus checker
    # and transfer overhead.  It is an estimate, never the observed time.
    return max(500.0, float(limits["cpu_ms"]) + 500.0)


def dispatch_once(
    database: Database,
    policy: dict,
    *,
    origin: str = "control",
    alive_seconds: float = 15.0,
    plan: Plan | None = None,
    plan_id: str | None = None,
    roster: RoleRoster | None = None,
) -> int:
    """Publish at most ``DISPATCH_BATCH`` eval tasks; return the number sent."""
    dispatched = 0
    if roster is not None and (plan or plan_id):
        raise ValueError("roles mode cannot dispatch by legacy task placement")
    with database.transaction() as connection:
        nodes = _alive_nodes(connection, alive_seconds, roster)
        if not any(node.free_slots for node in nodes):
            return 0
        # Find candidates without locking the full backlog. Lock only the
        # submission currently considered, with the same order as aggregation.
        candidates = connection.execute(
            "SELECT s.file_id FROM submissions s "
            "WHERE s.status IN ('EVALUATING','PENDING_SPECIAL') "
            "AND EXISTS (SELECT 1 FROM submission_cases sc "
            "WHERE sc.file_id=s.file_id AND sc.state='READY') "
            "ORDER BY s.submitted_at LIMIT %s", (DISPATCH_BATCH,),
        ).fetchall()
        for (candidate_id,) in candidates:
            if dispatched >= DISPATCH_BATCH or not any(node.free_slots for node in nodes):
                break
            row = connection.execute(
                "SELECT s.file_id,s.problem_id,s.scheduling_strategy,s.evaluation_mode,"
                "s.short_circuit_window,s.submitted_at,c.result,c.task,p.bundle_hash,p.config "
                "FROM submissions s JOIN compile_jobs c ON c.file_id=s.file_id "
                "JOIN problems p ON p.problem_id=s.problem_id WHERE s.file_id=%s "
                "AND s.status IN ('EVALUATING','PENDING_SPECIAL') FOR UPDATE OF s SKIP LOCKED",
                (candidate_id,),
            ).fetchone()
            if row is None:
                continue
            (file_id, problem_id, strategy, mode, window, submitted_at,
             compile_result, compile_task, bundle_hash, config) = row
            if not compile_result or compile_result.get("status") != "COMPILED":
                continue
            cases = connection.execute(
                "SELECT test_id, sequence, judge_id, state, judge_mode, limits, "
                "dispatch_generation FROM submission_cases WHERE file_id=%s "
                "AND state NOT IN ('DONE','CANCELLED') ORDER BY sequence",
                (file_id,),
            ).fetchall()
            if not cases:
                continue
            non_terminal = [case for case in cases if case[3] not in ("DONE", "CANCELLED")]
            if not non_terminal:
                continue
            lowest = min(case[1] for case in non_terminal)
            ready = [case for case in cases if case[3] == "READY"]
            if mode == "ordered_short_circuit":
                ready = [case for case in ready if case[1] <= lowest + max(1, window) - 1]
            elif mode == "all_cases":
                pass
            else:
                continue
            if not ready:
                continue
            remaining = ready
            # Use one absolute epoch clock for aging.  SQL timestamps are timezone
            # aware, so this stays comparable across processes and restarts.
            now_ms = time.time() * 1000
            arrival_ms = submitted_at.timestamp() * 1000
            working_nodes = [
                NodeState(
                    node_id=node.node_id,
                    slots=node.slots,
                    running=node.running,
                    load_score=node.load_score,
                    cached_hashes=node.cached_hashes,
                )
                for node in nodes
            ]
            while remaining and any(node.free_slots for node in working_nodes):
                ready_models = [
                    ReadyCase(
                        file_id=str(file_id),
                        test_id=case[0],
                        sequence=case[1],
                        enqueue_seq=int(compile_task["enqueue_seq"]),
                        attempt=1,
                        estimate_ms=_estimate_ms({"limits": case[5]}),
                        arrival_ms=arrival_ms,
                        bin_hash=compile_result.get("bin_hash", ""),
                        bundle_hash=bundle_hash,
                    )
                    for case in remaining
                ]
                effective_strategy = "cache_aware" if roster else strategy or "cache_aware"
                assignment = assign(ready_models, working_nodes, effective_strategy, now_ms=now_ms)
                key = (problem_id, assignment.case.test_id)
                preferred = (plan or {}).get((*key, compile_task["source_hash"]), (plan or {}).get(key))
                fallback_reason = None
                if preferred:
                    eligible = [node for node in working_nodes if node.node_id == preferred and node.free_slots]
                    if eligible:
                        assignment = assign([assignment.case], eligible, strategy or "cache_aware", now_ms=now_ms)
                    else:
                        fallback_reason = (
                            "no_free_slot"
                            if any(node.node_id == preferred for node in working_nodes)
                            else "node_unavailable"
                        )
                case = next(case for case in remaining if case[0] == assignment.case.test_id)
                case_limits = case[5]
                generation = case[6] + 1
                judge_id = f"{file_id}:{case[0]}:1"
                message = normalize(
                    {
                        "ver": 1,
                        "type": "eval_task",
                        "msg_id": f"{judge_id}:d{generation}:eval",
                        "file_id": str(file_id),
                        "correlation_id": str(file_id),
                        "problem_id": problem_id,
                        "test_id": case[0],
                        "sequence": case[1],
                        "judge_id": judge_id,
                        "attempt": 1,
                        "enqueue_seq": int(compile_task["enqueue_seq"]),
                        "bin_hash": compile_result["bin_hash"],
                        "test_bundle_hash": bundle_hash,
                        "judge_mode": case[4],
                        "compare_mode": config["compare_mode"],
                        "evaluation_mode": mode,
                        "target_node_id": assignment.node_id,
                        **(
                            {"role_roster_sha256": roster.sha256, "effective_strategy": effective_strategy}
                            if roster
                            else {}
                        ),
                        **(
                            {"plan_id": plan_id, "planned_node": preferred, "plan_fallback_reason": fallback_reason}
                            if preferred
                            else {}
                        ),
                        "dispatch_generation": generation,
                        "limits": {
                            "cpu_ms": case_limits["cpu_ms"],
                            "wall_ms": case_limits["wall_ms"],
                            "mem_bytes": case_limits["mem_bytes"],
                            "out_bytes": case_limits["out_bytes"],
                        },
                        "input_hash": case_limits.get("input_hash"),
                        "answer_hash": case_limits.get("answer_hash"),
                        "checker_hash": case_limits.get("checker_hash"),
                        "emitted_at": utc_now(),
                    },
                    policy,
                )
                subject = policy["transport"]["eval_task_subject_template"].format(target_node_id=assignment.node_id)
                add_event(connection, str(file_id), subject, message, policy)
                connection.execute(
                    "UPDATE submission_cases SET state='DISPATCHED', target_node_id=%s, "
                    "dispatch_generation=%s, dispatched_at=now() "
                    "WHERE file_id=%s AND test_id=%s",
                    (assignment.node_id, generation, file_id, case[0]),
                )
                remaining = [item for item in remaining if item[0] != case[0]]
                for index, node in enumerate(working_nodes):
                    if node.node_id == assignment.node_id:
                        working_nodes[index] = NodeState(
                            node_id=node.node_id,
                            slots=node.slots,
                            running=node.running + 1,
                            load_score=node.load_score + assignment.estimate_ms,
                            cached_hashes=node.cached_hashes,
                        )
                dispatched += 1
                if dispatched >= DISPATCH_BATCH:
                    break
            nodes = working_nodes
            if any(case[4] == "special" for case in cases):
                connection.execute(
                    "UPDATE submissions SET status='PENDING_SPECIAL' WHERE file_id=%s AND status <> 'CANCELLED'",
                    (file_id,),
                )
    return dispatched
