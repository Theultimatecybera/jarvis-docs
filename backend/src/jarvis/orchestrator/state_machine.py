"""Task, Step, and Approval explicit state machines with CAS transitions (LLD section 5)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.database.models import Approval, Task, TaskStep
from jarvis.errors import ErrorCode, JarvisError

TASK_TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"PLANNING", "CANCELLED", "FAILED"},
    "PLANNING": {"CLARIFICATION_NEEDED", "POLICY_CHECK", "FAILED", "CANCELLED"},
    "CLARIFICATION_NEEDED": {"PLANNING", "EXPIRED", "CANCELLED"},
    "POLICY_CHECK": {"WAITING_APPROVAL", "QUEUED", "DENIED", "FAILED", "CANCELLED"},
    "WAITING_APPROVAL": {"QUEUED", "REJECTED", "EXPIRED", "CANCELLED", "FAILED"},
    "QUEUED": {"RUNNING", "CANCELLED", "FAILED"},
    "RUNNING": {"POLICY_CHECK", "SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT"},
}

TERMINAL_TASK_STATES: frozenset[str] = frozenset(
    {"SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT", "REJECTED", "EXPIRED", "DENIED"}
)

STEP_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"WAITING_APPROVAL", "QUEUED", "FAILED", "SKIPPED", "CANCELLED"},
    "WAITING_APPROVAL": {"QUEUED", "FAILED", "SKIPPED", "CANCELLED", "TIMED_OUT"},
    "QUEUED": {"RUNNING", "CANCELLED", "FAILED"},
    "RUNNING": {"SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT"},
}

APPROVAL_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"APPROVED", "REJECTED", "EXPIRED", "INVALIDATED"},
    "APPROVED": {"CONSUMED", "EXPIRED", "INVALIDATED"},
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def validate_task_transition(current: str, target: str) -> None:
    if target not in TASK_TRANSITIONS.get(current, set()):
        raise JarvisError(
            ErrorCode.CONFLICT,
            f"Invalid task state transition: {current} -> {target}",
        )


def validate_step_transition(current: str, target: str) -> None:
    if target not in STEP_TRANSITIONS.get(current, set()):
        raise JarvisError(
            ErrorCode.CONFLICT,
            f"Invalid step state transition: {current} -> {target}",
        )


def validate_approval_transition(current: str, target: str) -> None:
    if target not in APPROVAL_TRANSITIONS.get(current, set()):
        raise JarvisError(
            ErrorCode.CONFLICT,
            f"Invalid approval state transition: {current} -> {target}",
        )


async def cas_transition_task(
    session: AsyncSession,
    *,
    user_id: UUID,
    task_id: UUID,
    from_status: str,
    to_status: str,
    error_code: str | None = None,
    result: dict[str, Any] | None = None,
    plan: dict[str, Any] | None = None,
) -> None:
    """Compare-and-set task status transition inside the caller's transaction."""
    validate_task_transition(from_status, to_status)
    values: dict[str, Any] = {"status": to_status}
    now = _utcnow()
    if to_status == "RUNNING":
        values["started_at"] = now
    if to_status in TERMINAL_TASK_STATES:
        values["completed_at"] = now
    if error_code is not None:
        values["error_code"] = error_code
    if result is not None:
        values["result"] = result
    if plan is not None:
        values["plan"] = plan

    stmt = (
        update(Task)
        .where(Task.id == task_id, Task.user_id == user_id, Task.status == from_status)
        .values(**values)
    )
    res = await session.execute(stmt)
    if (res.rowcount or 0) != 1:
        raise JarvisError(
            ErrorCode.CONFLICT,
            f"Task state changed concurrently (expected {from_status}).",
        )


async def cas_transition_step(
    session: AsyncSession,
    *,
    user_id: UUID,
    step_id: UUID,
    from_status: str,
    to_status: str,
    error_code: str | None = None,
    output: dict[str, Any] | None = None,
) -> None:
    """Compare-and-set step status transition inside the caller's transaction."""
    validate_step_transition(from_status, to_status)
    values: dict[str, Any] = {"status": to_status}
    now = _utcnow()
    if to_status == "RUNNING":
        values["started_at"] = now
    if to_status in {"SUCCEEDED", "FAILED", "SKIPPED", "CANCELLED", "TIMED_OUT"}:
        values["completed_at"] = now
    if error_code is not None:
        values["error_code"] = error_code
    if output is not None:
        values["output"] = output

    stmt = (
        update(TaskStep)
        .where(
            TaskStep.id == step_id,
            TaskStep.user_id == user_id,
            TaskStep.status == from_status,
        )
        .values(**values)
    )
    res = await session.execute(stmt)
    if (res.rowcount or 0) != 1:
        raise JarvisError(
            ErrorCode.CONFLICT,
            f"Step state changed concurrently (expected {from_status}).",
        )


async def cas_transition_approval(
    session: AsyncSession,
    *,
    user_id: UUID,
    approval_id: UUID,
    from_status: str,
    to_status: str,
    decided_by_device_id: UUID | None = None,
    decision_reason: str | None = None,
) -> None:
    """Compare-and-set approval status transition inside the caller's transaction."""
    validate_approval_transition(from_status, to_status)
    values: dict[str, Any] = {"status": to_status}
    if to_status in {"APPROVED", "REJECTED", "EXPIRED", "INVALIDATED"}:
        values["decided_at"] = _utcnow()
    if decided_by_device_id is not None:
        values["decided_by_device_id"] = decided_by_device_id
    if decision_reason is not None:
        values["decision_reason"] = decision_reason

    stmt = (
        update(Approval)
        .where(
            Approval.id == approval_id,
            Approval.user_id == user_id,
            Approval.status == from_status,
        )
        .values(**values)
    )
    res = await session.execute(stmt)
    if (res.rowcount or 0) != 1:
        raise JarvisError(
            ErrorCode.CONFLICT,
            f"Approval state changed concurrently (expected {from_status}).",
        )
