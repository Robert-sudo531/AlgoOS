"""Runtime configuration for the control plane and node agents."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import algoos_data
from algoos_protocol.codec import DEFAULT_POLICY

ROOT = next(
    (p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file() and (p / "nodes").is_dir()),
    Path.cwd(),
)
DEFAULT_MIGRATIONS = ROOT / "nodes" / "data" / "migrations"
if not DEFAULT_MIGRATIONS.is_dir():
    DEFAULT_MIGRATIONS = Path(algoos_data.__file__).with_name("migrations")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    db_dsn: str = field(
        default_factory=lambda: _env("ALGOOS_DB_DSN", "postgresql://algoos:algoos@127.0.0.1:5432/algoos")
    )
    nats_url: str = field(default_factory=lambda: _env("ALGOOS_NATS_URL", "nats://127.0.0.1:4222"))
    nats_token: str = field(default_factory=lambda: _env("ALGOOS_NATS_TOKEN", ""))
    s3_endpoint: str = field(default_factory=lambda: _env("ALGOOS_S3_ENDPOINT", "http://127.0.0.1:9000"))
    s3_access_key: str = field(default_factory=lambda: _env("ALGOOS_S3_ACCESS_KEY", "algoos"))
    s3_secret_key: str = field(default_factory=lambda: _env("ALGOOS_S3_SECRET_KEY", "algoos-secret"))
    s3_bucket: str = field(default_factory=lambda: _env("ALGOOS_S3_BUCKET", "algoos"))
    s3_region: str = field(default_factory=lambda: _env("ALGOOS_S3_REGION", "us-east-1"))
    redis_url: str = field(default_factory=lambda: _env("ALGOOS_REDIS_URL", "redis://127.0.0.1:6379/0"))
    policy_path: Path = field(default_factory=lambda: Path(_env("ALGOOS_POLICY", str(DEFAULT_POLICY))))
    problems_dir: Path = field(
        default_factory=lambda: Path(_env("ALGOOS_PROBLEMS_DIR", str(ROOT / "tests" / "fixtures" / "problems")))
    )
    migrations_dir: Path = field(default_factory=lambda: Path(_env("ALGOOS_MIGRATIONS_DIR", str(DEFAULT_MIGRATIONS))))
    submit_rate_limit: int = field(default_factory=lambda: int(_env("ALGOOS_SUBMIT_RATE_LIMIT", "30")))
    api_token: str = field(default_factory=lambda: _env("ALGOOS_API_TOKEN", ""))
    api_host: str = field(default_factory=lambda: _env("ALGOOS_API_HOST", "127.0.0.1"))
    api_port: int = field(default_factory=lambda: int(_env("ALGOOS_API_PORT", "8080")))
    deployment_pause_file: Path = field(
        default_factory=lambda: Path(_env("ALGOOS_DEPLOYMENT_PAUSE_FILE", "/var/lib/algoos/auto-deployment/pause.json"))
    )
    default_strategy: str = field(default_factory=lambda: _env("ALGOOS_SCHEDULING_STRATEGY", "cache_aware"))
    control_node_id: str = field(default_factory=lambda: _env("ALGOOS_CONTROL_NODE_ID", "control-01"))
    ensure_stream: bool = field(default_factory=lambda: _env("ALGOOS_ENSURE_STREAM", "1") == "1")
    stale_seconds: float = field(default_factory=lambda: float(_env("ALGOOS_STALE_SECONDS", "15")))
    reaper_interval: float = field(default_factory=lambda: float(_env("ALGOOS_REAPER_INTERVAL", "2")))
    eval_ack_wait: int = field(default_factory=lambda: int(_env("ALGOOS_EVAL_ACK_WAIT", "60")))
    control_ack_wait: int = field(default_factory=lambda: int(_env("ALGOOS_CONTROL_ACK_WAIT", "60")))
    db_pool_size: int = field(default_factory=lambda: int(_env("ALGOOS_DB_POOL_SIZE", "8")))
    control_poll_seconds: float = field(default_factory=lambda: float(_env("ALGOOS_CONTROL_POLL_SECONDS", "1")))
    outbox_parallel: int = field(default_factory=lambda: int(_env("ALGOOS_OUTBOX_PARALLEL", "8")))
    result_batch_size: int = field(default_factory=lambda: int(_env("ALGOOS_RESULT_BATCH_SIZE", "16")))
    result_workers: int = field(default_factory=lambda: int(_env("ALGOOS_RESULT_WORKERS", "1")))
    eval_adaptive: int = field(default_factory=lambda: int(_env("ALGOOS_EVAL_ADAPTIVE", "1")))
    eval_prefetch: int = field(default_factory=lambda: int(_env("ALGOOS_EVAL_PREFETCH", "1")))
    eval_async_results: int = field(default_factory=lambda: int(_env("ALGOOS_EVAL_ASYNC_RESULTS", "1")))
    planning_mode: str = field(default_factory=lambda: _env("ALGOOS_PLANNING_MODE", "dynamic"))
    role_manifest_path: Path | None = field(
        default_factory=lambda: Path(v) if (v := _env("ALGOOS_ROLE_MANIFEST", "")) else None
    )
    placement_plan_path: Path | None = field(
        default_factory=lambda: Path(v) if (v := _env("ALGOOS_PLACEMENT_PLAN", "")) else None
    )


@dataclass(frozen=True)
class NodeConfig:
    """Per-node agent configuration loaded from a JSON file."""

    node_id: str
    role: str  # compile | eval | special
    native_socket: str
    work_root: str
    cache_root: str
    cache_max_bytes: int = 4 << 30
    max_parallel: int = 4
    special: bool = False
    staging_max_bytes_per_job: int = 64 << 20
    machine_id: str | None = None
    resource_profile: str | None = None


def load_node_config(path: Path | str) -> NodeConfig:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    required = {"node_id", "role", "native_socket", "work_root", "cache_root"}
    missing = required - set(data)
    if missing:
        raise ValueError(f"node config missing fields: {sorted(missing)}")
    role = data["role"]
    if role not in {"compile", "eval", "special"}:
        raise ValueError(f"unsupported role: {role}")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", data["node_id"]):
        raise ValueError("invalid node_id")
    if type(data.get("max_parallel", 4)) is not int or not 1 <= data.get("max_parallel", 4) <= 1024:
        raise ValueError("max_parallel must be an integer in 1..1024")
    for key, default, minimum in (("cache_max_bytes", 4 << 30, 0), ("staging_max_bytes_per_job", 64 << 20, 1)):
        value = data.get(key, default)
        if type(value) is not int or not minimum <= value <= 2**63 - 1:
            raise ValueError(f"{key} must be an integer >= {minimum} within int64")
    if (data.get("machine_id") is None) != (data.get("resource_profile") is None):
        raise ValueError("machine_id and resource_profile must be configured together")
    if data.get("machine_id") is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", data["machine_id"]):
            raise ValueError("invalid machine_id")
        if not isinstance(data["resource_profile"], str) or not Path(data["resource_profile"]).is_absolute():
            raise ValueError("resource_profile must be an absolute path")
    return NodeConfig(
        node_id=data["node_id"],
        role=role,
        native_socket=data["native_socket"],
        work_root=data["work_root"],
        cache_root=data["cache_root"],
        cache_max_bytes=int(data.get("cache_max_bytes", 4 << 30)),
        max_parallel=int(data.get("max_parallel", 4)),
        special=bool(data.get("special", False)),
        staging_max_bytes_per_job=data.get("staging_max_bytes_per_job", 64 << 20),
        machine_id=data.get("machine_id"),
        resource_profile=data.get("resource_profile"),
    )


def load_policy(settings: Settings) -> dict:
    from algoos_protocol import load_policy as load

    policy = load(settings.policy_path)
    if settings.planning_mode not in {"dynamic", "roles", "legacy"}:
        raise ValueError("invalid planning mode")
    if settings.planning_mode != "legacy":
        if settings.default_strategy != "cache_aware":
            raise ValueError("other runtime strategies require explicit legacy mode")
        policy["scheduling"]["strategies"] = ["cache_aware"]
        policy["scheduling"]["default_strategy"] = "cache_aware"
    else:
        if settings.default_strategy not in policy["scheduling"]["strategies"]:
            raise ValueError("unsupported legacy strategy")
        policy["scheduling"]["default_strategy"] = settings.default_strategy
    return policy
