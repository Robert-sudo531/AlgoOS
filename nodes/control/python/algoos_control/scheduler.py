"""Eval-task dispatcher: windowed ordered short circuit + affinity routing."""

from __future__ import annotations

import time
from dataclasses import replace
from uuid import UUID

import psycopg
from algoos_algorithms import NodeState, ReadyCase, assign
from algoos_data.database import Database
from algoos_protocol import normalize, utc_now
from psycopg.types.json import Jsonb

from .adaptive import MAX_EXTRA, AdaptiveWindow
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
            )
            for r in accepted
            if roster.matches_row(r)
        ]
        return _reserved_nodes(connection, nodes)
    rows = connection.execute(
        "SELECT node_id, slots_total, slots_used, load_score "
        "FROM eval_nodes WHERE role='eval' AND status='ALIVE' "
        "AND last_heartbeat > now() - make_interval(secs => %s) ORDER BY node_id "
        "FOR UPDATE SKIP LOCKED",
        (alive_seconds,),
    ).fetchall()
    nodes = []
    for node_id, total, used, load in rows:
        nodes.append(
            NodeState(
                node_id=node_id,
                slots=max(1, total),
                running=min(total, used),
                load_score=float(load or 0.0),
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
    counts = dict(
        connection.execute(
            "SELECT sc.target_node_id, count(*) FROM submission_cases sc "
            "WHERE sc.target_node_id = ANY(%s) AND "
            "(sc.state IN ('DISPATCHED','PENDING_SPECIAL') OR "
            "(sc.state='CANCELLED' AND NOT EXISTS "
            "(SELECT 1 FROM eval_results er WHERE er.judge_id=sc.judge_id))) "
            "GROUP BY sc.target_node_id",
            ([node.node_id for node in nodes],),
        ).fetchall()
    )
    return [
        NodeState(
            node_id=n.node_id,
            slots=n.slots,
            running=int(counts.get(n.node_id, 0)),
            load_score=n.load_score,
            cached_hashes=n.cached_hashes,
        )
        for n in nodes
    ]


def _estimate_ms(case: dict) -> float:
    limits = case["limits"]
    # Compilation is already done; one case costs its CPU budget plus checker
    # and transfer overhead.  It is an estimate, never the observed time.
    return max(500.0, float(limits["cpu_ms"]) + 500.0)


def _reserve_batch(connection: psycopg.Connection, file_id: UUID, pending: list[tuple[str, dict]]) -> None:
    """Reserve a file's points and enqueue normalized messages in the same transaction."""
    if not pending:
        return
    # A single message is common when slots finish at different times. Avoid
    # JSON array expansion for it. Both paths preserve one outbox ID per point.
    with connection.pipeline():
        if len(pending) == 1:
            subject, message = pending[0]
            connection.execute(
                "INSERT INTO outbox(msg_id,file_id,subject,payload) VALUES (%s,%s,%s,%s)",
                (message["msg_id"], file_id, subject, Jsonb(message)),
            )
            updated = connection.execute(
                "UPDATE submission_cases SET state='DISPATCHED', target_node_id=%s, "
                "dispatch_generation=%s, dispatched_at=now() WHERE file_id=%s AND test_id=%s AND state='READY'",
                (message["target_node_id"], message["dispatch_generation"], file_id, message["test_id"]),
            )
        else:
            connection.execute(
                "INSERT INTO outbox(msg_id,file_id,subject,payload) "
                "SELECT item->1->>'msg_id',%s,item->>0,item->1 "
                "FROM jsonb_array_elements(%s) WITH ORDINALITY AS batch(item,seq) ORDER BY seq",
                (file_id, Jsonb(pending)),
            )
            updated = connection.execute(
                "UPDATE submission_cases AS sc SET state='DISPATCHED', target_node_id=b.node, "
                "dispatch_generation=b.generation, dispatched_at=now() "
                "FROM unnest(%s::text[],%s::text[],%s::int[]) AS b(test_id,node,generation) "
                "WHERE sc.file_id=%s AND sc.test_id=b.test_id AND sc.state='READY'",
                (
                    [m["test_id"] for _, m in pending],
                    [m["target_node_id"] for _, m in pending],
                    [m["dispatch_generation"] for _, m in pending],
                    file_id,
                ),
            )
        if any(message["judge_mode"] == "special" for _, message in pending):
            connection.execute(
                "UPDATE submissions SET status='PENDING_SPECIAL' WHERE file_id=%s AND status='EVALUATING'",
                (file_id,),
            )
    if updated.rowcount != len(pending):
        raise RuntimeError("dispatch reservation changed, rolling back the outbox batch")


def dispatch_once(
    database: Database,
    policy: dict,
    *,
    origin: str = "control",
    alive_seconds: float = 15.0,
    plan: Plan | None = None,
    plan_id: str | None = None,
    roster: RoleRoster | None = None,
    prefetch: int = 0,
    adaptive: AdaptiveWindow | None = None,
) -> int:
    """Reserve up to DISPATCH_BATCH tasks. Only normal all_cases can queue ahead."""
    dispatched = 0
    if prefetch not in (0, 1):
        raise ValueError("prefetch must be 0 or 1")
    if roster is not None and (plan or plan_id):
        raise ValueError("roles mode cannot dispatch by legacy task placement")
    with database.transaction() as connection:
        nodes = _alive_nodes(connection, alive_seconds, roster)
        # Running here counts durable reservations, including deliveries still
        # waiting for a result. Keep physical slots separate from queue depth.
        max_extra = MAX_EXTRA if prefetch and adaptive is not None else prefetch
        if not any(n.running < n.slots * (1 + max_extra) for n in nodes):
            return 0
        # Find candidates without locking the full backlog. Lock only the
        # submission currently considered, with the same order as aggregation.
        candidates = connection.execute(
            "SELECT s.file_id FROM submissions s "
            "WHERE s.status IN ('EVALUATING','PENDING_SPECIAL') "
            "AND EXISTS (SELECT 1 FROM submission_cases sc "
            "WHERE sc.file_id=s.file_id AND sc.state='READY' "
            "AND (%s OR (s.evaluation_mode='all_cases' AND sc.judge_mode='normal'))) "
            "ORDER BY s.submitted_at LIMIT %s",
            (any(n.free_slots for n in nodes), DISPATCH_BATCH),
        ).fetchall()
        for (candidate_id,) in candidates:
            if dispatched >= DISPATCH_BATCH or not any(n.running < n.slots * (1 + max_extra) for n in nodes):
                break
            extras = adaptive.extras(str(candidate_id)) if adaptive is not None and prefetch else {}
            limits = {n.node_id: n.slots * (1 + extras.get(n.node_id, prefetch)) for n in nodes}
            available = [n.node_id for n in nodes if n.running < limits[n.node_id]]
            if not available:
                continue
            # All points of this submission use the same binary and bundle.
            # Ask PostgreSQL for the matching nodes only. A full heartbeat
            # inventory can contain thousands of digests per node.
            row = connection.execute(
                "SELECT s.file_id,s.problem_id,s.scheduling_strategy,s.evaluation_mode,"
                "s.short_circuit_window,s.submitted_at,c.result,c.task,p.bundle_hash,p.config->>'compare_mode', "
                "ARRAY(SELECT n.node_id FROM eval_nodes n WHERE n.node_id=ANY(%s) "
                "AND n.cached_hashes ?| ARRAY[c.result->>'bin_hash',p.bundle_hash]) "
                "FROM submissions s JOIN compile_jobs c ON c.file_id=s.file_id "
                "JOIN problems p ON p.problem_id=s.problem_id WHERE s.file_id=%s "
                "AND s.status IN ('EVALUATING','PENDING_SPECIAL') FOR UPDATE OF s SKIP LOCKED",
                (available, candidate_id),
            ).fetchone()
            if row is None:
                continue
            (
                file_id,
                problem_id,
                strategy,
                mode,
                window,
                submitted_at,
                compile_result,
                compile_task,
                bundle_hash,
                compare_mode,
                cached_on,
            ) = row
            if not compile_result or compile_result.get("status") != "COMPILED":
                continue
            effective_strategy = "cache_aware" if roster else strategy or "cache_aware"
            case_sql = (
                "SELECT test_id, sequence, judge_id, state, judge_mode, limits, "
                "dispatch_generation FROM submission_cases WHERE file_id=%s "
            )
            presorted = mode == "all_cases" and effective_strategy in ("cache_aware", "fcfs")
            if presorted:
                # Affinity and arrival are identical within a file. For every
                # free node the same cheapest (or FIFO) prefix wins, including
                # ties. A planned node override happens after selecting a case.
                capacity = min(DISPATCH_BATCH - dispatched, sum(max(0, limits[n.node_id] - n.running) for n in nodes))
                order = "(limits->>'cpu_ms')::bigint, sequence" if effective_strategy == "cache_aware" else "sequence"
                ready = connection.execute(
                    case_sql + "AND state='READY' ORDER BY " + order + " LIMIT %s",
                    (file_id, capacity),
                ).fetchall()
            else:
                cases = connection.execute(
                    case_sql + "AND state NOT IN ('DONE','CANCELLED') ORDER BY sequence",
                    (file_id,),
                ).fetchall()
                if not cases:
                    continue
                ready = [case for case in cases if case[3] == "READY"]
                if mode == "ordered_short_circuit":
                    boundary = cases[0][1] + max(1, window) - 1
                    ready = [case for case in ready if case[1] <= boundary]
                elif mode != "all_cases":
                    continue
            if not ready:
                continue
            # Use one absolute epoch clock for aging.  SQL timestamps are timezone
            # aware, so this stays comparable across processes and restarts.
            now_ms = time.time() * 1000
            arrival_ms = submitted_at.timestamp() * 1000
            ready_models = [
                ReadyCase(
                    file_id=str(file_id),
                    test_id=case[0],
                    sequence=case[1],
                    enqueue_seq=int(compile_task["enqueue_seq"]),
                    estimate_ms=_estimate_ms({"limits": case[5]}),
                    arrival_ms=arrival_ms,
                    cached_on=tuple(cached_on),
                    bin_hash=compile_result["bin_hash"],
                    bundle_hash=bundle_hash,
                )
                for case in ready
            ]
            pending = []
            # Case mode is frozen by compile_flow for the whole submission.
            # Always use actual free slots across the cluster before queuing
            # on a busy node, even if its heartbeat reports a cache hit.
            can_queue = prefetch and mode == "all_cases" and all(case[4] == "normal" for case in ready)
            while ready_models:
                working_nodes = nodes
                if not any(n.free_slots for n in nodes):
                    if not can_queue:
                        break
                    working_nodes = [replace(n, slots=limits[n.node_id]) for n in nodes]
                    if not any(n.free_slots for n in working_nodes):
                        break
                # Changing node load never changes the order of a sorted
                # single-file prefix. Only rescore its head against the nodes.
                choices = ready_models[:1] if presorted else ready_models
                assignment = assign(choices, working_nodes, effective_strategy, now_ms=now_ms)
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
                case = next(case for case in ready if case[0] == assignment.case.test_id)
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
                        "compare_mode": compare_mode,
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
                pending.append((subject, message))
                ready_models.remove(assignment.case)
                for index, node in enumerate(nodes):
                    if node.node_id == assignment.node_id:
                        nodes[index] = replace(
                            node,
                            running=node.running + 1,
                            load_score=node.load_score + assignment.estimate_ms,
                        )
                        break
                dispatched += 1
                if dispatched >= DISPATCH_BATCH:
                    break
            _reserve_batch(connection, file_id, pending)
    return dispatched
