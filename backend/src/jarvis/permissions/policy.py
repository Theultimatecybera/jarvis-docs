"""Ordered Policy Decision Engine implementing LLD section 6 and TOOL_REGISTRY rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from jarvis.database.models import Device, ToolPermission
from jarvis.errors import ErrorCode
from jarvis.tools.registry import PermissionLevel, ToolSpec

PolicyAction = Literal["ALLOW", "REQUIRE_APPROVAL", "DENY"]


@dataclass(frozen=True)
class PolicyDecision:
    action: PolicyAction
    requires_step_up: bool
    reason_code: ErrorCode | None
    reason_message: str


def evaluate_policy(
    *,
    emergency_stop_at: datetime | None,
    tool: ToolSpec,
    tool_enabled_in_db: bool,
    target_device: Device | None,
    permission: ToolPermission | None,
    step_args: dict[str, Any],
    task_tainted: bool,
    budget_ok: bool,
) -> PolicyDecision:
    """Evaluate rules 1-8 in exact LLD section 6 order."""
    # 1. Emergency stop active -> deny immediately
    if emergency_stop_at is not None:
        return PolicyDecision(
            action="DENY",
            requires_step_up=False,
            reason_code=ErrorCode.EMERGENCY_STOP_ACTIVE,
            reason_message="Emergency stop is active; all tool executions are halted.",
        )

    # 2. Tool disabled / missing
    if not tool_enabled_in_db:
        return PolicyDecision(
            action="DENY",
            requires_step_up=False,
            reason_code=ErrorCode.PERMISSION_DENIED,
            reason_message=f"Tool '{tool.tool_id}' is disabled by server configuration.",
        )

    # 3. Device target check for desktop tools
    if tool.target_surface == "desktop":
        if target_device is None:
            return PolicyDecision(
                action="DENY",
                requires_step_up=False,
                reason_code=ErrorCode.DEVICE_OFFLINE,
                reason_message="No paired active desktop device is registered for this user.",
            )
        if target_device.revoked_at is not None:
            return PolicyDecision(
                action="DENY",
                requires_step_up=False,
                reason_code=ErrorCode.DEVICE_REVOKED,
                reason_message="Target desktop device has been revoked.",
            )

    # 4. Explicit DISABLED permission or constraint denial
    if permission is not None:
        if not permission.enabled or permission.permission_level == "DISABLED":
            return PolicyDecision(
                action="DENY",
                requires_step_up=False,
                reason_code=ErrorCode.PERMISSION_DENIED,
                reason_message=f"Tool '{tool.tool_id}' is disabled in user permissions.",
            )
        allowed_apps = permission.constraints.get("allowed_apps")
        if (
            isinstance(allowed_apps, list)
            and tool.tool_id == "app.launch"
            and step_args.get("app_id") not in allowed_apps
        ):
            return PolicyDecision(
                action="DENY",
                requires_step_up=False,
                reason_code=ErrorCode.PERMISSION_DENIED,
                reason_message=(
                    f"Application '{step_args.get('app_id')}' is not in user's allowed_apps."
                ),
            )

    # 5. Risk floor + taint escalation + explicit user permission level
    effective_level: PermissionLevel = tool.default_permission
    if permission is not None and permission.permission_level in {
        "DISABLED",
        "AUTO",
        "PRE_APPROVED",
        "ASK_EACH_TIME",
    }:
        effective_level = permission.permission_level  # type: ignore[assignment]

    # Budget check before granting execution/approval
    if not budget_ok:
        return PolicyDecision(
            action="DENY",
            requires_step_up=False,
            reason_code=ErrorCode.QUOTA_EXCEEDED,
            reason_message="Monthly or per-task budget limit exceeded.",
        )

    # L3 always requires approval + step-up (and cannot be pre-approved)
    if tool.risk_level == "L3":
        return PolicyDecision(
            action="REQUIRE_APPROVAL",
            requires_step_up=True,
            reason_code=ErrorCode.APPROVAL_REQUIRED,
            reason_message=f"High-risk tool '{tool.tool_id}' requires approval and step-up auth.",
        )

    # L0 read-only defaults to AUTO unless user explicitly forced ASK_EACH_TIME
    if tool.risk_level == "L0":
        if effective_level == "ASK_EACH_TIME":
            return PolicyDecision(
                action="REQUIRE_APPROVAL",
                requires_step_up=False,
                reason_code=ErrorCode.APPROVAL_REQUIRED,
                reason_message=f"User policy requires approval for '{tool.tool_id}'.",
            )
        return PolicyDecision(
            action="ALLOW",
            requires_step_up=False,
            reason_code=None,
            reason_message="Read-only L0 tool allowed.",
        )

    # L1 / L2 side-effecting tools: taint prevents auto/pre-approved execution
    if task_tainted:
        return PolicyDecision(
            action="REQUIRE_APPROVAL",
            requires_step_up=False,
            reason_code=ErrorCode.APPROVAL_REQUIRED,
            reason_message=(f"Tainted task context forces explicit approval for '{tool.tool_id}'."),
        )

    if effective_level in {"AUTO", "PRE_APPROVED"}:
        return PolicyDecision(
            action="ALLOW",
            requires_step_up=False,
            reason_code=None,
            reason_message=f"Tool '{tool.tool_id}' allowed by {effective_level} rule.",
        )

    return PolicyDecision(
        action="REQUIRE_APPROVAL",
        requires_step_up=False,
        reason_code=ErrorCode.APPROVAL_REQUIRED,
        reason_message=f"Side-effecting {tool.risk_level} tool '{tool.tool_id}' requires approval.",
    )
