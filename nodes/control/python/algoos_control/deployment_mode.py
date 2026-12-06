"""Choose online/role scheduling or explicitly opted-in legacy task placement."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from algoos_config import Settings

from .placement_plan import Plan, read_plan
from .role_binding import RoleRoster


@dataclass(frozen=True)
class DeploymentMode:
    mode: str
    roster: RoleRoster | None
    placement: Plan
    placement_id: str | None

    @classmethod
    def load(cls, settings: Settings) -> DeploymentMode:
        mode = settings.planning_mode
        if mode not in {"dynamic", "roles", "legacy"}:
            raise ValueError("ALGOOS_PLANNING_MODE must be dynamic, roles or legacy")
        if mode != "legacy" and settings.placement_plan_path:
            raise ValueError("ALGOOS_PLACEMENT_PLAN requires explicit legacy mode")
        if mode != "roles" and settings.role_manifest_path:
            raise ValueError("ALGOOS_ROLE_MANIFEST requires roles mode")
        if mode != "legacy" and settings.default_strategy != "cache_aware":
            raise ValueError("new online/role modes use cache_aware; other strategies require legacy mode")
        roster = None
        placement: Plan = {}
        placement_id = None
        if mode == "roles":
            if settings.role_manifest_path is None:
                raise ValueError("roles mode requires ALGOOS_ROLE_MANIFEST")
            roster = RoleRoster.read(settings.role_manifest_path)
            if roster.control_node_id != settings.control_node_id:
                raise ValueError("control identity differs from role roster")
        if mode == "legacy" and settings.placement_plan_path:
            placement = read_plan(settings.placement_plan_path)
            placement_id = hashlib.sha256(settings.placement_plan_path.read_bytes()).hexdigest()
        return cls(mode, roster, placement, placement_id)
