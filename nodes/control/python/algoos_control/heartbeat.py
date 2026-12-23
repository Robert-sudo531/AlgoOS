"""Heartbeat registration with optional role/deployed-capacity admission."""

from __future__ import annotations

from algoos_data.database import Database
from algoos_protocol.models import Heartbeat
from psycopg.types.json import Jsonb

from .role_binding import RoleRoster, identity_values


def record_heartbeat(database: Database, payload: dict, roster: RoleRoster | None = None) -> None:
    try:
        identity = (
            roster.validate_heartbeat(payload)
            if roster
            else (identity_values(payload["runtime_identity"]) if payload.get("runtime_identity") is not None else None)
        )
        heartbeat = Heartbeat(**payload)
    except ValueError as error:
        if roster and payload.get("node_id") in roster.nodes:
            with database.transaction() as connection:
                connection.execute(
                    "UPDATE eval_nodes SET status='DEAD', resource_profile_sha256=NULL, "
                    "admission_error=%s WHERE node_id=%s",
                    (str(error)[:512], payload["node_id"]),
                )
        raise
    identity = identity or {}
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO eval_nodes(node_id,role,version,slots_total,slots_used,load_score,"
            "cached_hashes,status,last_heartbeat,machine_id,resource_profile_sha256,runtime_api,"
            "runtime_cpu_quota_us,runtime_cpu_period_us,runtime_memory_max_bytes,admission_error) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,'ALIVE',now(),%s,%s,%s,%s,%s,%s,NULL) "
            "ON CONFLICT (node_id) DO UPDATE SET role=EXCLUDED.role,version=EXCLUDED.version,"
            "slots_total=EXCLUDED.slots_total,slots_used=EXCLUDED.slots_used,load_score=EXCLUDED.load_score,"
            "cached_hashes=EXCLUDED.cached_hashes,status='ALIVE',last_heartbeat=now(),"
            "machine_id=EXCLUDED.machine_id,resource_profile_sha256=EXCLUDED.resource_profile_sha256,"
            "runtime_api=EXCLUDED.runtime_api,runtime_cpu_quota_us=EXCLUDED.runtime_cpu_quota_us,"
            "runtime_cpu_period_us=EXCLUDED.runtime_cpu_period_us,"
            "runtime_memory_max_bytes=EXCLUDED.runtime_memory_max_bytes,admission_error=NULL",
            (
                heartbeat.node_id,
                heartbeat.role,
                heartbeat.version,
                heartbeat.slots_total,
                heartbeat.slots_used,
                heartbeat.load_score,
                Jsonb(heartbeat.cached_hashes),
                identity.get("machine_id"),
                identity.get("profile_sha256"),
                identity.get("runtime_api"),
                identity.get("cpu_quota_us"),
                identity.get("cpu_period_us"),
                identity.get("memory_max_bytes"),
            ),
        )


def mark_stale(database: Database, stale_seconds: float = 15.0) -> int:
    with database.transaction() as connection:
        rows = connection.execute(
            "UPDATE eval_nodes SET status='DEAD' WHERE status='ALIVE' "
            "AND last_heartbeat < now() - make_interval(secs => %s) RETURNING node_id",
            (stale_seconds,),
        ).fetchall()
    return len(rows)
