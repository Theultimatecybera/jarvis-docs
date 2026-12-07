"""Task orchestration, approval lifecycle, emergency stop, and signed bridge dispatch."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jarvis.bridge_gateway.hub import BridgeHub
from jarvis.config import Settings
from jarvis.database.models import (
    Approval,
    Device,
    Task,
    TaskStep,
    ToolDefinition,
    ToolPermission,
    User,
)
from jarvis.database.repositories import (
    AuditLogRepository,
    IdempotencyRepository,
    UsageRepository,
)
from jarvis.database.session import set_rls_user
from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.chat_service import WsEventBuffer
from jarvis.orchestrator.planner import TaskPlanner
from jarvis.orchestrator.state_machine import (
    TERMINAL_TASK_STATES,
    cas_transition_approval,
    cas_transition_step,
    cas_transition_task,
)
from jarvis.permissions.budget import BudgetService
from jarvis.permissions.policy import evaluate_policy
from jarvis.schemas import (
    ApprovalData,
    ApprovalDecisionRequest,
    EmergencyStopData,
    TaskCreateRequest,
    TaskData,
    TaskStepData,
    ToolDefinitionData,
    ToolPermissionData,
    ToolPermissionUpdateRequest,
    WsServerEvent,
)
from jarvis.security.envelopes import ServerKeyset, verify_canonical_signature
from jarvis.security.rfc8785 import compute_args_hash
from jarvis.tools.registry import PermissionLevel, ToolRegistry


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _hash_payload(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _to_approval_data(row: Approval, args: dict[str, Any] | None = None) -> ApprovalData:
    risk: Literal["L1", "L2", "L3"] = (
        row.risk_level if row.risk_level in {"L1", "L2", "L3"} else "L1"  # type: ignore[assignment]
    )
    return ApprovalData(
        id=row.id,
        task_id=row.task_id,
        step_id=row.step_id,
        device_id=row.device_id,
        tool_id=row.tool_id,
        tool_version=row.tool_version,
        args_hash=row.args_hash,
        args=args or {},
        target_resource=row.target_resource,
        action_summary=row.action_summary,
        risk_level=risk,
        status=row.status,
        requires_step_up=row.requires_step_up,
        expires_at=row.expires_at,
        decided_at=row.decided_at,
        decision_reason=row.decision_reason,
    )


def _to_step_data(row: TaskStep) -> TaskStepData:
    return TaskStepData(
        id=row.id,
        task_id=row.task_id,
        step_index=row.step_index,
        agent=row.agent,
        tool_id=row.tool_id,
        tool_version=row.tool_version,
        args_hash=row.args_hash,
        input=row.input,
        status=row.status,
        output=row.output,
        error_code=row.error_code,
        started_at=row.started_at,
        completed_at=row.completed_at,
    )


def _to_task_data(row: Task, pending_approval: ApprovalData | None = None) -> TaskData:
    return TaskData(
        id=row.id,
        conversation_id=row.conversation_id,
        status=row.status,
        priority=row.priority,
        tainted=row.tainted,
        plan=row.plan,
        result=row.result,
        error_code=row.error_code,
        created_at=row.created_at,
        started_at=row.started_at,
        completed_at=row.completed_at,
        pending_approval=pending_approval,
    )


class TaskService:
    """Coordinates planning, policy, approvals, signed envelope delivery, and audit logs."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        planner: TaskPlanner,
        registry: ToolRegistry,
        server_keyset: ServerKeyset,
        bridge_hub: BridgeHub,
        event_buffer: WsEventBuffer,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.planner = planner
        self.registry = registry
        self.server_keyset = server_keyset
        self.bridge_hub = bridge_hub
        self.event_buffer = event_buffer
        self.audit = AuditLogRepository()
        self.usage_repo = UsageRepository()
        self.budget_service = BudgetService(self.usage_repo)
        self.idempotency = IdempotencyRepository()

    async def _publish_event(
        self,
        user_id: UUID,
        *,
        ev_type: Literal[
            "task.updated",
            "approval.required",
            "approval.decided",
            "emergency_stop.changed",
            "device.status",
            "error",
        ],
        payload: dict[str, Any],
        task_id: UUID | None = None,
        conversation_id: UUID | None = None,
    ) -> None:
        ev = WsServerEvent(
            type=ev_type,
            event_id=f"evt_{uuid4().hex}",
            seq=0,
            timestamp=_utcnow(),
            conversation_id=conversation_id,
            task_id=task_id,
            payload=payload,
        )
        await self.event_buffer.publish(user_id, ev)

    async def _resolve_target_device(
        self,
        db: AsyncSession,
        *,
        user_id: UUID,
        requested_device_id: UUID | None,
    ) -> Device | None:
        if requested_device_id is not None:
            return (
                await db.execute(
                    select(Device).where(
                        Device.user_id == user_id,
                        Device.id == requested_device_id,
                    )
                )
            ).scalar_one_or_none()

        devices = list(
            (
                await db.execute(
                    select(Device)
                    .where(
                        Device.user_id == user_id,
                        Device.platform == "windows",
                        Device.revoked_at.is_(None),
                    )
                    .order_by(desc(Device.last_seen_at), desc(Device.created_at))
                )
            )
            .scalars()
            .all()
        )
        for dev in devices:
            if self.bridge_hub.is_online(dev.id):
                return dev
        return devices[0] if devices else None

    async def _lookup_permission(
        self,
        db: AsyncSession,
        *,
        user_id: UUID,
        device_id: UUID | None,
        tool_id: str,
    ) -> ToolPermission | None:
        if device_id is not None:
            dev_perm = (
                await db.execute(
                    select(ToolPermission).where(
                        ToolPermission.user_id == user_id,
                        ToolPermission.device_id == device_id,
                        ToolPermission.tool_id == tool_id,
                    )
                )
            ).scalar_one_or_none()
            if dev_perm is not None:
                return dev_perm
        return (
            await db.execute(
                select(ToolPermission).where(
                    ToolPermission.user_id == user_id,
                    ToolPermission.device_id.is_(None),
                    ToolPermission.tool_id == tool_id,
                )
            )
        ).scalar_one_or_none()

    def _build_signed_envelope(
        self,
        *,
        task: Task,
        step: TaskStep,
        approval_id: UUID | None,
        nonce: str,
        device_id: UUID,
    ) -> dict[str, Any]:
        now = _utcnow()
        expires = now + timedelta(seconds=self.settings.envelope_ttl_seconds)
        payload: dict[str, Any] = {
            "v": 1,
            "type": "tool.invoke",
            "task_id": str(task.id),
            "step_id": str(step.id),
            "approval_id": str(approval_id) if approval_id else None,
            "tool": step.tool_id,
            "tool_version": step.tool_version,
            "args": step.input,
            "args_hash": step.args_hash,
            "device_id": str(device_id),
            "nonce": nonce,
            "issued_at": now.isoformat(),
            "expires_at": expires.isoformat(),
        }
        return self.server_keyset.sign_envelope(payload)

    async def create_task(
        self,
        user_id: UUID,
        req: TaskCreateRequest,
        *,
        idempotency_key: str | None = None,
    ) -> TaskData:
        req_hash = _hash_payload(req.model_dump(mode="json"))
        if idempotency_key:
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                existing_idem = await self.idempotency.get(db, user_id, idempotency_key)
                if existing_idem is not None:
                    if existing_idem.request_hash != req_hash:
                        raise JarvisError(
                            ErrorCode.IDEMPOTENCY_CONFLICT,
                            "Idempotency-Key reused with different request payload.",
                        )
                    return TaskData.model_validate(existing_idem.response_ref)

        # Call AI planner before mutating task rows or run planning inside lifecycle
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            await self.registry.sync_to_db(db)
            task = Task(
                id=uuid4(),
                user_id=user_id,
                conversation_id=req.conversation_id,
                status="CREATED",
                priority=req.priority,
                idempotency_key=idempotency_key,
                tainted=req.tainted,
                created_at=_utcnow(),
            )
            db.add(task)
            await db.flush()
            await self.audit.append(
                db,
                user_id=user_id,
                task_id=task.id,
                action="task.created",
                outcome="STARTED",
                metadata={"goal": req.goal, "tainted": req.tainted},
            )
            await cas_transition_task(
                db, user_id=user_id, task_id=task.id, from_status="CREATED", to_status="PLANNING"
            )
            task.status = "PLANNING"

        try:
            plan = await self.planner.plan(goal=req.goal)
        except JarvisError as exc:
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="PLANNING",
                    to_status="FAILED",
                    error_code=exc.code.value,
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    action="task.plan",
                    outcome="FAILED",
                    metadata={"error_code": exc.code.value, "reason": exc.message},
                )
            await self._publish_event(
                user_id,
                ev_type="task.updated",
                task_id=task.id,
                conversation_id=req.conversation_id,
                payload={"task_id": str(task.id), "status": "FAILED", "error_code": exc.code.value},
            )
            raise

        plan_dict = plan.model_dump(mode="json")
        if plan.kind == "clarify":
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="PLANNING",
                    to_status="CLARIFICATION_NEEDED",
                    plan=plan_dict,
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    action="task.clarify",
                    outcome="SUCCEEDED",
                    metadata={"question": plan.clarification_question},
                )
                row = (await db.execute(select(Task).where(Task.id == task.id))).scalar_one()
                data = _to_task_data(row)
                if idempotency_key:
                    await self.idempotency.save(
                        db,
                        user_id=user_id,
                        key=idempotency_key,
                        request_hash=req_hash,
                        response_ref=data.model_dump(mode="json"),
                    )
            await self._publish_event(
                user_id,
                ev_type="task.updated",
                task_id=task.id,
                conversation_id=req.conversation_id,
                payload={"task_id": str(task.id), "status": "CLARIFICATION_NEEDED"},
            )
            return data

        if plan.kind == "direct_answer":
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="PLANNING",
                    to_status="POLICY_CHECK",
                    plan=plan_dict,
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="POLICY_CHECK",
                    to_status="QUEUED",
                )
                await cas_transition_task(
                    db, user_id=user_id, task_id=task.id, from_status="QUEUED", to_status="RUNNING"
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="RUNNING",
                    to_status="SUCCEEDED",
                    result={"answer": plan.answer},
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    action="task.direct_answer",
                    outcome="SUCCEEDED",
                )
                row = (await db.execute(select(Task).where(Task.id == task.id))).scalar_one()
                data = _to_task_data(row)
                if idempotency_key:
                    await self.idempotency.save(
                        db,
                        user_id=user_id,
                        key=idempotency_key,
                        request_hash=req_hash,
                        response_ref=data.model_dump(mode="json"),
                    )
            await self._publish_event(
                user_id,
                ev_type="task.updated",
                task_id=task.id,
                conversation_id=req.conversation_id,
                payload={"task_id": str(task.id), "status": "SUCCEEDED"},
            )
            return data

        # Plan with tool steps -> persist steps, run Policy Engine, request approval or dispatch
        outbound_envelope: dict[str, Any] | None = None
        outbound_device_id: UUID | None = None
        pending_approval_data: ApprovalData | None = None
        deny_error: JarvisError | None = None
        final_status = "POLICY_CHECK"

        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            target_device = await self._resolve_target_device(
                db, user_id=user_id, requested_device_id=req.device_id
            )
            step_rows: list[TaskStep] = []
            for idx, pstep in enumerate(plan.steps):
                spec = self.registry.get(pstep.tool_id)
                args_hash = compute_args_hash(pstep.args)
                srow = TaskStep(
                    id=uuid4(),
                    user_id=user_id,
                    task_id=task.id,
                    step_index=idx,
                    agent=spec.agent,
                    tool_id=spec.tool_id,
                    tool_version=spec.version,
                    args_hash=args_hash,
                    input=pstep.args,
                    status="PENDING",
                )
                db.add(srow)
                step_rows.append(srow)
            await db.flush()
            await cas_transition_task(
                db,
                user_id=user_id,
                task_id=task.id,
                from_status="PLANNING",
                to_status="POLICY_CHECK",
                plan=plan_dict,
            )

            first_step = step_rows[0]
            spec = self.registry.get(first_step.tool_id)
            user_row = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            tool_def = (
                await db.execute(
                    select(ToolDefinition).where(
                        ToolDefinition.tool_id == spec.tool_id,
                        ToolDefinition.version == spec.version,
                    )
                )
            ).scalar_one_or_none()
            perm_row = await self._lookup_permission(
                db,
                user_id=user_id,
                device_id=target_device.id if target_device else None,
                tool_id=spec.tool_id,
            )
            try:
                await self.budget_service.check_within_monthly_budget(
                    db,
                    user_id,
                    default_monthly_limit=self.settings.parsed_monthly_budget,
                )
                budget_ok = True
            except JarvisError as exc:
                if exc.code == ErrorCode.QUOTA_EXCEEDED:
                    budget_ok = False
                else:
                    raise
            decision = evaluate_policy(
                emergency_stop_at=user_row.emergency_stop_at,
                tool=spec,
                tool_enabled_in_db=bool(tool_def.enabled) if tool_def else True,
                target_device=target_device,
                permission=perm_row,
                step_args=first_step.input,
                task_tainted=req.tainted,
                budget_ok=budget_ok,
            )

            if decision.action == "DENY":
                code = decision.reason_code or ErrorCode.PERMISSION_DENIED
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=first_step.id,
                    from_status="PENDING",
                    to_status="SKIPPED",
                    error_code=code.value,
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="POLICY_CHECK",
                    to_status="DENIED",
                    error_code=code.value,
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    step_id=first_step.id,
                    device_id=target_device.id if target_device else None,
                    tool_id=first_step.tool_id,
                    action="policy.evaluate",
                    outcome="DENIED",
                    metadata={"code": code.value, "reason": decision.reason_message},
                )
                final_status = "DENIED"
                deny_error = JarvisError(code, decision.reason_message)
            elif decision.action == "REQUIRE_APPROVAL":
                assert target_device is not None
                target_res, action_sum = spec.summarize_action(first_step.input)
                now = _utcnow()
                approval = Approval(
                    id=uuid4(),
                    task_id=task.id,
                    step_id=first_step.id,
                    user_id=user_id,
                    device_id=target_device.id,
                    tool_id=first_step.tool_id,
                    tool_version=first_step.tool_version,
                    args_hash=first_step.args_hash,
                    target_resource=target_res,
                    action_summary=action_sum,
                    risk_level=spec.risk_level,
                    nonce=secrets.token_hex(16),
                    status="PENDING",
                    requires_step_up=decision.requires_step_up,
                    expires_at=now + timedelta(seconds=self.settings.approval_ttl_seconds),
                )
                db.add(approval)
                await db.flush()
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=first_step.id,
                    from_status="PENDING",
                    to_status="WAITING_APPROVAL",
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="POLICY_CHECK",
                    to_status="WAITING_APPROVAL",
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    step_id=first_step.id,
                    device_id=target_device.id,
                    tool_id=first_step.tool_id,
                    action="approval.requested",
                    outcome="STARTED",
                    metadata={
                        "approval_id": str(approval.id),
                        "args_hash": first_step.args_hash,
                        "risk_level": spec.risk_level,
                    },
                )
                pending_approval_data = _to_approval_data(approval, first_step.input)
                final_status = "WAITING_APPROVAL"
            else:
                # ALLOW -> verify bridge online, else fail cleanly with DEVICE_OFFLINE
                assert target_device is not None
                if not self.bridge_hub.is_online(target_device.id):
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=first_step.id,
                        from_status="PENDING",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_OFFLINE.value,
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="POLICY_CHECK",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_OFFLINE.value,
                    )
                    await self.audit.append(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        step_id=first_step.id,
                        device_id=target_device.id,
                        tool_id=first_step.tool_id,
                        action="tool.dispatch",
                        outcome="FAILED",
                        metadata={"error_code": ErrorCode.DEVICE_OFFLINE.value},
                    )
                    final_status = "FAILED"
                    deny_error = JarvisError(
                        ErrorCode.DEVICE_OFFLINE,
                        "Target desktop bridge is offline.",
                    )
                else:
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=first_step.id,
                        from_status="PENDING",
                        to_status="QUEUED",
                    )
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=first_step.id,
                        from_status="QUEUED",
                        to_status="RUNNING",
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="POLICY_CHECK",
                        to_status="QUEUED",
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="QUEUED",
                        to_status="RUNNING",
                    )
                    outbound_device_id = target_device.id
                    outbound_envelope = self._build_signed_envelope(
                        task=task,
                        step=first_step,
                        approval_id=None,
                        nonce=secrets.token_hex(16),
                        device_id=target_device.id,
                    )
                    await self.audit.append(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        step_id=first_step.id,
                        device_id=target_device.id,
                        tool_id=first_step.tool_id,
                        action="tool.dispatched",
                        outcome="STARTED",
                        metadata={"args_hash": first_step.args_hash},
                    )
                    final_status = "RUNNING"

            refreshed_task = (await db.execute(select(Task).where(Task.id == task.id))).scalar_one()
            result_data = _to_task_data(refreshed_task, pending_approval=pending_approval_data)
            if idempotency_key and deny_error is None:
                await self.idempotency.save(
                    db,
                    user_id=user_id,
                    key=idempotency_key,
                    request_hash=req_hash,
                    response_ref=result_data.model_dump(mode="json"),
                )

        if outbound_envelope is not None and outbound_device_id is not None:
            sent = await self.bridge_hub.send_frame(outbound_device_id, outbound_envelope)
            if not sent:
                async with self.session_factory() as db, db.begin():
                    await set_rls_user(db, user_id)
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=first_step.id,
                        from_status="RUNNING",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_OFFLINE.value,
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="RUNNING",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_OFFLINE.value,
                    )
                raise JarvisError(ErrorCode.DEVICE_OFFLINE, "Failed to deliver envelope to bridge.")

        await self._publish_event(
            user_id,
            ev_type="task.updated",
            task_id=task.id,
            conversation_id=req.conversation_id,
            payload={"task_id": str(task.id), "status": final_status},
        )
        if pending_approval_data is not None:
            await self._publish_event(
                user_id,
                ev_type="approval.required",
                task_id=task.id,
                conversation_id=req.conversation_id,
                payload=pending_approval_data.model_dump(mode="json"),
            )
        if deny_error is not None:
            raise deny_error
        return result_data

    async def list_tasks(self, user_id: UUID, *, limit: int = 50) -> list[TaskData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            rows = list(
                (
                    await db.execute(
                        select(Task)
                        .where(Task.user_id == user_id)
                        .order_by(desc(Task.created_at))
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            return [_to_task_data(r) for r in rows]

    async def get_task(self, user_id: UUID, task_id: UUID) -> TaskData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = (
                await db.execute(select(Task).where(Task.user_id == user_id, Task.id == task_id))
            ).scalar_one_or_none()
            if row is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Task not found.")
            pending_row = (
                await db.execute(
                    select(Approval).where(
                        Approval.user_id == user_id,
                        Approval.task_id == task_id,
                        Approval.status == "PENDING",
                    )
                )
            ).scalar_one_or_none()
            pending_data: ApprovalData | None = None
            if pending_row is not None:
                step_row = (
                    await db.execute(select(TaskStep).where(TaskStep.id == pending_row.step_id))
                ).scalar_one_or_none()
                pending_data = _to_approval_data(pending_row, step_row.input if step_row else None)
            return _to_task_data(row, pending_approval=pending_data)

    async def list_task_steps(self, user_id: UUID, task_id: UUID) -> list[TaskStepData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            task = (
                await db.execute(select(Task).where(Task.user_id == user_id, Task.id == task_id))
            ).scalar_one_or_none()
            if task is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Task not found.")
            rows = list(
                (
                    await db.execute(
                        select(TaskStep)
                        .where(TaskStep.user_id == user_id, TaskStep.task_id == task_id)
                        .order_by(TaskStep.step_index)
                    )
                )
                .scalars()
                .all()
            )
            return [_to_step_data(r) for r in rows]

    async def list_approvals(
        self,
        user_id: UUID,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[ApprovalData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            stmt = select(Approval).where(Approval.user_id == user_id)
            if status:
                stmt = stmt.where(Approval.status == status)
            stmt = stmt.order_by(desc(Approval.expires_at)).limit(limit)
            rows = list((await db.execute(stmt)).scalars().all())
            step_ids = [r.step_id for r in rows]
            step_inputs: dict[UUID, dict[str, Any]] = {}
            if step_ids:
                steps = (
                    (await db.execute(select(TaskStep).where(TaskStep.id.in_(step_ids))))
                    .scalars()
                    .all()
                )
                step_inputs = {s.id: s.input for s in steps}
            return [_to_approval_data(r, step_inputs.get(r.step_id)) for r in rows]

    async def get_approval(self, user_id: UUID, approval_id: UUID) -> ApprovalData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = (
                await db.execute(
                    select(Approval).where(
                        Approval.user_id == user_id,
                        Approval.id == approval_id,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Approval not found.")
            step = (
                await db.execute(select(TaskStep).where(TaskStep.id == row.step_id))
            ).scalar_one_or_none()
            return _to_approval_data(row, step.input if step else None)

    async def approve_task(
        self,
        user_id: UUID,
        task_id: UUID,
        req: ApprovalDecisionRequest,
        *,
        has_step_up: bool = False,
        idempotency_key: str | None = None,
    ) -> TaskData:
        req_hash = _hash_payload({"task_id": str(task_id), **req.model_dump(mode="json")})
        if idempotency_key:
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                existing_idem = await self.idempotency.get(db, user_id, idempotency_key)
                if existing_idem is not None:
                    if existing_idem.request_hash != req_hash:
                        raise JarvisError(
                            ErrorCode.IDEMPOTENCY_CONFLICT, "Idempotency-Key payload mismatch."
                        )
                    return TaskData.model_validate(existing_idem.response_ref)

        outbound_envelope: dict[str, Any] | None = None
        outbound_device_id: UUID | None = None
        late_error: JarvisError | None = None

        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            user_row = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            if user_row.emergency_stop_at is not None:
                raise JarvisError(
                    ErrorCode.EMERGENCY_STOP_ACTIVE,
                    "Emergency stop is active; cannot approve task execution.",
                )

            task = (
                await db.execute(select(Task).where(Task.user_id == user_id, Task.id == task_id))
            ).scalar_one_or_none()
            approval = (
                await db.execute(
                    select(Approval).where(
                        Approval.user_id == user_id,
                        Approval.task_id == task_id,
                        Approval.id == req.approval_id,
                    )
                )
            ).scalar_one_or_none()
            if task is None or approval is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Task or approval not found.")

            step = (
                await db.execute(
                    select(TaskStep).where(
                        TaskStep.user_id == user_id,
                        TaskStep.id == approval.step_id,
                    )
                )
            ).scalar_one()

            if approval.args_hash != req.args_hash:
                raise JarvisError(
                    ErrorCode.APPROVAL_MISMATCH,
                    "Approval arguments hash mismatch; this request changed.",
                )

            if approval.status != "PENDING":
                if approval.status == "EXPIRED":
                    raise JarvisError(ErrorCode.APPROVAL_EXPIRED, "Approval has already expired.")
                raise JarvisError(
                    ErrorCode.CONFLICT,
                    f"Approval already {approval.status.lower()} and cannot be reused.",
                )

            now = _utcnow()
            if _ensure_utc(approval.expires_at) <= now:
                await cas_transition_approval(
                    db,
                    user_id=user_id,
                    approval_id=approval.id,
                    from_status="PENDING",
                    to_status="EXPIRED",
                    decision_reason="Approval TTL exceeded",
                )
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=step.id,
                    from_status="WAITING_APPROVAL",
                    to_status="TIMED_OUT",
                    error_code=ErrorCode.APPROVAL_EXPIRED.value,
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status="WAITING_APPROVAL",
                    to_status="EXPIRED",
                    error_code=ErrorCode.APPROVAL_EXPIRED.value,
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    step_id=step.id,
                    device_id=approval.device_id,
                    tool_id=step.tool_id,
                    action="approval.expired",
                    outcome="TIMED_OUT",
                    metadata={"approval_id": str(approval.id)},
                )
                late_error = JarvisError(ErrorCode.APPROVAL_EXPIRED, "Approval has expired.")
            else:
                if approval.requires_step_up and not has_step_up:
                    raise JarvisError(
                        ErrorCode.PERMISSION_DENIED,
                        "Step-up authentication is required for this high-risk approval.",
                    )

                device = None
                if approval.device_id is not None:
                    device = (
                        await db.execute(
                            select(Device).where(
                                Device.user_id == user_id,
                                Device.id == approval.device_id,
                            )
                        )
                    ).scalar_one_or_none()
                if device is None or device.revoked_at is not None:
                    await cas_transition_approval(
                        db,
                        user_id=user_id,
                        approval_id=approval.id,
                        from_status="PENDING",
                        to_status="INVALIDATED",
                        decision_reason="Target device missing or revoked",
                    )
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=step.id,
                        from_status="WAITING_APPROVAL",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_REVOKED.value,
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="WAITING_APPROVAL",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_REVOKED.value,
                    )
                    late_error = JarvisError(
                        ErrorCode.DEVICE_REVOKED,
                        "Target device has been revoked.",
                    )
                elif not self.bridge_hub.is_online(device.id):
                    await cas_transition_approval(
                        db,
                        user_id=user_id,
                        approval_id=approval.id,
                        from_status="PENDING",
                        to_status="INVALIDATED",
                        decision_reason="Bridge offline at dispatch time",
                    )
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=step.id,
                        from_status="WAITING_APPROVAL",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_OFFLINE.value,
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="WAITING_APPROVAL",
                        to_status="FAILED",
                        error_code=ErrorCode.DEVICE_OFFLINE.value,
                    )
                    await self.audit.append(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        step_id=step.id,
                        device_id=device.id,
                        tool_id=step.tool_id,
                        action="tool.dispatch",
                        outcome="FAILED",
                        metadata={"error_code": ErrorCode.DEVICE_OFFLINE.value},
                    )
                    late_error = JarvisError(
                        ErrorCode.DEVICE_OFFLINE,
                        "Desktop bridge is offline.",
                    )
                else:
                    await cas_transition_approval(
                        db,
                        user_id=user_id,
                        approval_id=approval.id,
                        from_status="PENDING",
                        to_status="APPROVED",
                        decided_by_device_id=req.decision_device_id,
                        decision_reason=req.reason,
                    )
                    await cas_transition_approval(
                        db,
                        user_id=user_id,
                        approval_id=approval.id,
                        from_status="APPROVED",
                        to_status="CONSUMED",
                    )
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=step.id,
                        from_status="WAITING_APPROVAL",
                        to_status="QUEUED",
                    )
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=step.id,
                        from_status="QUEUED",
                        to_status="RUNNING",
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="WAITING_APPROVAL",
                        to_status="QUEUED",
                    )
                    await cas_transition_task(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        from_status="QUEUED",
                        to_status="RUNNING",
                    )
                    outbound_device_id = device.id
                    outbound_envelope = self._build_signed_envelope(
                        task=task,
                        step=step,
                        approval_id=approval.id,
                        nonce=approval.nonce,
                        device_id=device.id,
                    )
                    await self.audit.append(
                        db,
                        user_id=user_id,
                        task_id=task.id,
                        step_id=step.id,
                        device_id=device.id,
                        tool_id=step.tool_id,
                        action="approval.consumed",
                        outcome="SUCCEEDED",
                        metadata={"approval_id": str(approval.id), "args_hash": step.args_hash},
                    )

            refreshed = (await db.execute(select(Task).where(Task.id == task.id))).scalar_one()
            task_data = _to_task_data(refreshed)
            if idempotency_key and late_error is None:
                await self.idempotency.save(
                    db,
                    user_id=user_id,
                    key=idempotency_key,
                    request_hash=req_hash,
                    response_ref=task_data.model_dump(mode="json"),
                )

        if late_error is not None:
            await self._publish_event(
                user_id,
                ev_type="task.updated",
                task_id=task_id,
                payload={
                    "task_id": str(task_id),
                    "status": task_data.status,
                    "error_code": late_error.code.value,
                },
            )
            raise late_error

        assert outbound_device_id is not None and outbound_envelope is not None
        sent = await self.bridge_hub.send_frame(outbound_device_id, outbound_envelope)
        if not sent:
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=step.id,
                    from_status="RUNNING",
                    to_status="FAILED",
                    error_code=ErrorCode.DEVICE_OFFLINE.value,
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task_id,
                    from_status="RUNNING",
                    to_status="FAILED",
                    error_code=ErrorCode.DEVICE_OFFLINE.value,
                )
            raise JarvisError(
                ErrorCode.DEVICE_OFFLINE, "Desktop bridge disconnected during dispatch."
            )

        await self._publish_event(
            user_id,
            ev_type="approval.decided",
            task_id=task_id,
            payload={"approval_id": str(req.approval_id), "status": "CONSUMED"},
        )
        await self._publish_event(
            user_id,
            ev_type="task.updated",
            task_id=task_id,
            payload={"task_id": str(task_id), "status": "RUNNING"},
        )
        return task_data

    async def reject_task(
        self,
        user_id: UUID,
        task_id: UUID,
        req: ApprovalDecisionRequest,
    ) -> TaskData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            task = (
                await db.execute(select(Task).where(Task.user_id == user_id, Task.id == task_id))
            ).scalar_one_or_none()
            approval = (
                await db.execute(
                    select(Approval).where(
                        Approval.user_id == user_id,
                        Approval.task_id == task_id,
                        Approval.id == req.approval_id,
                    )
                )
            ).scalar_one_or_none()
            if task is None or approval is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Task or approval not found.")
            if approval.args_hash != req.args_hash:
                raise JarvisError(ErrorCode.APPROVAL_MISMATCH, "Approval arguments hash mismatch.")

            await cas_transition_approval(
                db,
                user_id=user_id,
                approval_id=approval.id,
                from_status="PENDING",
                to_status="REJECTED",
                decided_by_device_id=req.decision_device_id,
                decision_reason=req.reason,
            )
            await cas_transition_step(
                db,
                user_id=user_id,
                step_id=approval.step_id,
                from_status="WAITING_APPROVAL",
                to_status="CANCELLED",
                error_code=ErrorCode.APPROVAL_REJECTED.value,
            )
            await cas_transition_task(
                db,
                user_id=user_id,
                task_id=task.id,
                from_status="WAITING_APPROVAL",
                to_status="REJECTED",
                error_code=ErrorCode.APPROVAL_REJECTED.value,
            )
            await self.audit.append(
                db,
                user_id=user_id,
                task_id=task.id,
                step_id=approval.step_id,
                device_id=approval.device_id,
                tool_id=approval.tool_id,
                action="approval.rejected",
                outcome="DENIED",
                metadata={"approval_id": str(approval.id), "reason": req.reason or ""},
            )
            refreshed = (await db.execute(select(Task).where(Task.id == task.id))).scalar_one()
            data = _to_task_data(refreshed)

        await self._publish_event(
            user_id,
            ev_type="approval.decided",
            task_id=task_id,
            payload={"approval_id": str(req.approval_id), "status": "REJECTED"},
        )
        await self._publish_event(
            user_id,
            ev_type="task.updated",
            task_id=task_id,
            payload={"task_id": str(task_id), "status": "REJECTED"},
        )
        return data

    async def cancel_task(self, user_id: UUID, task_id: UUID) -> TaskData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            task = (
                await db.execute(select(Task).where(Task.user_id == user_id, Task.id == task_id))
            ).scalar_one_or_none()
            if task is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Task not found.")
            if task.status in TERMINAL_TASK_STATES:
                raise JarvisError(
                    ErrorCode.CONFLICT,
                    f"Cannot cancel task in terminal state {task.status}.",
                )

            pending_approvals = list(
                (
                    await db.execute(
                        select(Approval).where(
                            Approval.user_id == user_id,
                            Approval.task_id == task.id,
                            Approval.status == "PENDING",
                        )
                    )
                )
                .scalars()
                .all()
            )
            for app_row in pending_approvals:
                await cas_transition_approval(
                    db,
                    user_id=user_id,
                    approval_id=app_row.id,
                    from_status="PENDING",
                    to_status="INVALIDATED",
                    decision_reason="Task cancelled",
                )

            steps = list(
                (
                    await db.execute(
                        select(TaskStep).where(
                            TaskStep.user_id == user_id,
                            TaskStep.task_id == task.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for srow in steps:
                if srow.status in {"PENDING", "WAITING_APPROVAL", "QUEUED", "RUNNING"}:
                    await cas_transition_step(
                        db,
                        user_id=user_id,
                        step_id=srow.id,
                        from_status=srow.status,
                        to_status="CANCELLED",
                    )

            await cas_transition_task(
                db,
                user_id=user_id,
                task_id=task.id,
                from_status=task.status,
                to_status="CANCELLED",
            )
            await self.audit.append(
                db,
                user_id=user_id,
                task_id=task.id,
                action="task.cancelled",
                outcome="CANCELLED",
            )
            refreshed = (await db.execute(select(Task).where(Task.id == task.id))).scalar_one()
            data = _to_task_data(refreshed)

        await self._publish_event(
            user_id,
            ev_type="task.updated",
            task_id=task_id,
            payload={"task_id": str(task_id), "status": "CANCELLED"},
        )
        return data

    async def handle_bridge_tool_result(
        self,
        *,
        user_id: UUID,
        device_id: UUID,
        public_key: str,
        frame: dict[str, Any],
    ) -> None:
        """Verify signed tool.result returned from the desktop bridge and update DB/audit."""
        if frame.get("v") != 1 or frame.get("type") != "tool.result":
            return
        sig_b64 = str(frame.get("sig") or "")
        if not verify_canonical_signature(frame, sig_b64, public_key):
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid device signature on tool.result.")

        try:
            task_id = UUID(str(frame["task_id"]))
            step_id = UUID(str(frame["step_id"]))
        except (KeyError, ValueError, TypeError) as exc:
            raise JarvisError(ErrorCode.VALIDATION_ERROR, "Malformed tool.result frame.") from exc

        outcome_raw = str(frame.get("outcome") or "FAILED")
        task_status_out = "FAILED"
        error_code_out: str | None = None

        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            task = (
                await db.execute(select(Task).where(Task.user_id == user_id, Task.id == task_id))
            ).scalar_one_or_none()
            step = (
                await db.execute(
                    select(TaskStep).where(
                        TaskStep.user_id == user_id,
                        TaskStep.task_id == task_id,
                        TaskStep.id == step_id,
                    )
                )
            ).scalar_one_or_none()
            if task is None or step is None or step.status != "RUNNING":
                return

            if outcome_raw == "SUCCEEDED":
                spec = self.registry.get(step.tool_id)
                validated_out = spec.validate_output(frame.get("output") or {})
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=step.id,
                    from_status="RUNNING",
                    to_status="SUCCEEDED",
                    output=validated_out,
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    step_id=step.id,
                    device_id=device_id,
                    tool_id=step.tool_id,
                    action=f"tool.{step.tool_id}",
                    outcome="SUCCEEDED",
                    metadata={"output": validated_out},
                )
                # For vertical slice single/last step -> SUCCEEDED
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status=task.status,
                    to_status="SUCCEEDED",
                    result=validated_out,
                )
                task_status_out = "SUCCEEDED"
            else:
                error_code_out = str(frame.get("error_code") or ErrorCode.INTERNAL_ERROR.value)
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=step.id,
                    from_status="RUNNING",
                    to_status="FAILED",
                    error_code=error_code_out,
                )
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    from_status=task.status,
                    to_status="FAILED",
                    error_code=error_code_out,
                )
                await self.audit.append(
                    db,
                    user_id=user_id,
                    task_id=task.id,
                    step_id=step.id,
                    device_id=device_id,
                    tool_id=step.tool_id,
                    action=f"tool.{step.tool_id}",
                    outcome="FAILED",
                    metadata={
                        "error_code": error_code_out,
                        "message": str(frame.get("error_message") or ""),
                    },
                )
                task_status_out = "FAILED"

        await self._publish_event(
            user_id,
            ev_type="task.updated",
            task_id=task_id,
            payload={
                "task_id": str(task_id),
                "step_id": str(step_id),
                "status": task_status_out,
                "error_code": error_code_out,
            },
        )

    async def activate_emergency_stop(self, user_id: UUID) -> EmergencyStopData:
        now = _utcnow()
        cancelled_tasks: list[UUID] = []
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            user.emergency_stop_at = now
            user.updated_at = now

            pending_apps = list(
                (
                    await db.execute(
                        select(Approval).where(
                            Approval.user_id == user_id,
                            Approval.status.in_(["PENDING", "APPROVED"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for app_row in pending_apps:
                await cas_transition_approval(
                    db,
                    user_id=user_id,
                    approval_id=app_row.id,
                    from_status=app_row.status,
                    to_status="INVALIDATED",
                    decision_reason="Emergency stop activated",
                )

            active_steps = list(
                (
                    await db.execute(
                        select(TaskStep).where(
                            TaskStep.user_id == user_id,
                            TaskStep.status.in_(
                                ["PENDING", "WAITING_APPROVAL", "QUEUED", "RUNNING"]
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for srow in active_steps:
                await cas_transition_step(
                    db,
                    user_id=user_id,
                    step_id=srow.id,
                    from_status=srow.status,
                    to_status="CANCELLED",
                    error_code=ErrorCode.EMERGENCY_STOP_ACTIVE.value,
                )

            active_tasks = list(
                (
                    await db.execute(
                        select(Task).where(
                            Task.user_id == user_id,
                            Task.status.not_in(list(TERMINAL_TASK_STATES)),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for trow in active_tasks:
                await cas_transition_task(
                    db,
                    user_id=user_id,
                    task_id=trow.id,
                    from_status=trow.status,
                    to_status="CANCELLED",
                    error_code=ErrorCode.EMERGENCY_STOP_ACTIVE.value,
                )
                cancelled_tasks.append(trow.id)

            await self.audit.append(
                db,
                user_id=user_id,
                action="emergency_stop.activated",
                outcome="SUCCEEDED",
                metadata={"cancelled_tasks": len(cancelled_tasks)},
            )

        await self.bridge_hub.broadcast_estop_to_user(user_id, active=True)
        await self._publish_event(
            user_id,
            ev_type="emergency_stop.changed",
            payload={"active": True, "emergency_stop_at": now.isoformat()},
        )
        for tid in cancelled_tasks:
            await self._publish_event(
                user_id,
                ev_type="task.updated",
                task_id=tid,
                payload={"task_id": str(tid), "status": "CANCELLED"},
            )
        return EmergencyStopData(active=True, emergency_stop_at=now)

    async def clear_emergency_stop(self, user_id: UUID) -> EmergencyStopData:
        now = _utcnow()
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            user.emergency_stop_at = None
            user.updated_at = now
            await self.audit.append(
                db,
                user_id=user_id,
                action="emergency_stop.cleared",
                outcome="SUCCEEDED",
            )
        await self.bridge_hub.broadcast_estop_to_user(user_id, active=False)
        await self._publish_event(
            user_id,
            ev_type="emergency_stop.changed",
            payload={"active": False, "emergency_stop_at": None},
        )
        return EmergencyStopData(active=False, emergency_stop_at=None)

    async def list_tools(self) -> list[ToolDefinitionData]:
        async with self.session_factory() as db, db.begin():
            await self.registry.sync_to_db(db)
            db_rows = {
                row.tool_id: row.enabled
                for row in (await db.execute(select(ToolDefinition))).scalars().all()
            }
        items: list[ToolDefinitionData] = []
        for spec in self.registry.list_tools():
            items.append(
                ToolDefinitionData(
                    tool_id=spec.tool_id,
                    version=spec.version,
                    agent=spec.agent,
                    target_surface=spec.target_surface,
                    risk_level=spec.risk_level,
                    requires_egress=spec.requires_egress,
                    default_permission=spec.default_permission,
                    description=spec.description,
                    capabilities=list(spec.capabilities),
                    input_schema=spec.input_schema,
                    output_schema=spec.output_schema,
                    enabled=db_rows.get(spec.tool_id, True),
                )
            )
        return items

    async def list_tool_permissions(self, user_id: UUID) -> list[ToolPermissionData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            rows = list(
                (await db.execute(select(ToolPermission).where(ToolPermission.user_id == user_id)))
                .scalars()
                .all()
            )
        by_tool: dict[tuple[str, UUID | None], ToolPermission] = {
            (r.tool_id, r.device_id): r for r in rows
        }
        items: list[ToolPermissionData] = []
        for spec in self.registry.list_tools():
            existing = by_tool.get((spec.tool_id, None))
            if existing is None:
                items.append(
                    ToolPermissionData(
                        id=None,
                        device_id=None,
                        tool_id=spec.tool_id,
                        permission_level=spec.default_permission,
                        constraints={},
                        enabled=True,
                        updated_at=None,
                    )
                )
        for r in rows:
            perm_level: PermissionLevel = (
                r.permission_level  # type: ignore[assignment]
                if r.permission_level in {"DISABLED", "AUTO", "PRE_APPROVED", "ASK_EACH_TIME"}
                else "ASK_EACH_TIME"
            )
            items.append(
                ToolPermissionData(
                    id=r.id,
                    device_id=r.device_id,
                    tool_id=r.tool_id,
                    permission_level=perm_level,
                    constraints=r.constraints,
                    enabled=r.enabled,
                    updated_at=r.updated_at,
                )
            )
        return items

    async def upsert_tool_permission(
        self,
        user_id: UUID,
        tool_id: str,
        req: ToolPermissionUpdateRequest,
    ) -> ToolPermissionData:
        self.registry.get(tool_id)
        now = _utcnow()
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            if req.device_id is not None:
                dev = (
                    await db.execute(
                        select(Device).where(
                            Device.user_id == user_id,
                            Device.id == req.device_id,
                            Device.revoked_at.is_(None),
                        )
                    )
                ).scalar_one_or_none()
                if dev is None:
                    raise JarvisError(ErrorCode.NOT_FOUND, "Target device not found.")
                stmt = select(ToolPermission).where(
                    ToolPermission.user_id == user_id,
                    ToolPermission.device_id == req.device_id,
                    ToolPermission.tool_id == tool_id,
                )
            else:
                stmt = select(ToolPermission).where(
                    ToolPermission.user_id == user_id,
                    ToolPermission.device_id.is_(None),
                    ToolPermission.tool_id == tool_id,
                )
            existing = (await db.execute(stmt)).scalar_one_or_none()
            if existing is None:
                existing = ToolPermission(
                    id=uuid4(),
                    user_id=user_id,
                    device_id=req.device_id,
                    tool_id=tool_id,
                    permission_level=req.permission_level,
                    constraints=req.constraints,
                    enabled=req.enabled,
                    updated_at=now,
                )
                db.add(existing)
            else:
                existing.permission_level = req.permission_level
                existing.constraints = req.constraints
                existing.enabled = req.enabled
                existing.updated_at = now
            await db.flush()
            await self.audit.append(
                db,
                user_id=user_id,
                device_id=req.device_id,
                tool_id=tool_id,
                action="tool_permission.updated",
                outcome="SUCCEEDED",
                metadata={"permission_level": req.permission_level, "enabled": req.enabled},
            )
            perm_level: PermissionLevel = existing.permission_level  # type: ignore[assignment]
            return ToolPermissionData(
                id=existing.id,
                device_id=existing.device_id,
                tool_id=existing.tool_id,
                permission_level=perm_level,
                constraints=existing.constraints,
                enabled=existing.enabled,
                updated_at=existing.updated_at,
            )
