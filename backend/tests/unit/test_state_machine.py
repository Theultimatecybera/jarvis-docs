"""Unit tests for Task, Step, and Approval CAS state machines (LLD section 5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from jarvis.database.models import Approval, Base, Task, TaskStep, User
from jarvis.database.session import create_session_factory
from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.state_machine import (
    TERMINAL_TASK_STATES,
    cas_transition_approval,
    cas_transition_step,
    cas_transition_task,
    validate_approval_transition,
    validate_step_transition,
    validate_task_transition,
)


def test_state_machine_rejects_invalid_and_terminal_transitions() -> None:
    validate_task_transition("CREATED", "PLANNING")
    validate_step_transition("PENDING", "WAITING_APPROVAL")
    validate_approval_transition("PENDING", "APPROVED")
    validate_approval_transition("APPROVED", "CONSUMED")

    for terminal in TERMINAL_TASK_STATES:
        with pytest.raises(JarvisError) as exc_info:
            validate_task_transition(terminal, "RUNNING")
        assert exc_info.value.code == ErrorCode.CONFLICT

    with pytest.raises(JarvisError):
        validate_step_transition("SUCCEEDED", "RUNNING")

    with pytest.raises(JarvisError):
        validate_approval_transition("CONSUMED", "APPROVED")


async def test_cas_transitions_enforce_single_winner_and_user_scope(tmp_path: Path) -> None:
    db_file = tmp_path / "sm.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = create_session_factory(engine)
    uid = uuid4()
    other_uid = uuid4()
    task_id = uuid4()
    step_id = uuid4()
    approval_id = uuid4()

    try:
        async with sf() as db, db.begin():
            db.add(User(id=uid, email="sm@jarvis.local", display_name="SM", locale="en"))
            db.add(
                Task(
                    id=task_id,
                    user_id=uid,
                    status="CREATED",
                    priority="NORMAL",
                )
            )
            db.add(
                TaskStep(
                    id=step_id,
                    user_id=uid,
                    task_id=task_id,
                    step_index=0,
                    agent="desktop_agent",
                    tool_id="app.launch",
                    tool_version="1.0.0",
                    args_hash="sha256:00",
                    input={"app_id": "notepad"},
                    status="PENDING",
                )
            )
            db.add(
                Approval(
                    id=approval_id,
                    task_id=task_id,
                    step_id=step_id,
                    user_id=uid,
                    tool_id="app.launch",
                    tool_version="1.0.0",
                    args_hash="sha256:00",
                    target_resource="notepad",
                    action_summary="Launch Notepad",
                    risk_level="L1",
                    nonce="n1",
                    status="PENDING",
                    expires_at=datetime.now(UTC) + timedelta(minutes=5),
                )
            )

        # Wrong user cannot CAS
        async with sf() as db, db.begin():
            with pytest.raises(JarvisError) as exc_info:
                await cas_transition_task(
                    db,
                    user_id=other_uid,
                    task_id=task_id,
                    from_status="CREATED",
                    to_status="PLANNING",
                )
            assert exc_info.value.code == ErrorCode.CONFLICT

        # Happy path CAS chain
        async with sf() as db, db.begin():
            await cas_transition_task(
                db, user_id=uid, task_id=task_id, from_status="CREATED", to_status="PLANNING"
            )
            await cas_transition_task(
                db, user_id=uid, task_id=task_id, from_status="PLANNING", to_status="POLICY_CHECK"
            )
            await cas_transition_task(
                db,
                user_id=uid,
                task_id=task_id,
                from_status="POLICY_CHECK",
                to_status="WAITING_APPROVAL",
            )
            await cas_transition_step(
                db,
                user_id=uid,
                step_id=step_id,
                from_status="PENDING",
                to_status="WAITING_APPROVAL",
            )
            await cas_transition_approval(
                db,
                user_id=uid,
                approval_id=approval_id,
                from_status="PENDING",
                to_status="APPROVED",
            )
            await cas_transition_approval(
                db,
                user_id=uid,
                approval_id=approval_id,
                from_status="APPROVED",
                to_status="CONSUMED",
            )

        # Re-consuming an already CONSUMED approval fails CAS
        async with sf() as db, db.begin():
            with pytest.raises(JarvisError) as exc_info:
                await cas_transition_approval(
                    db,
                    user_id=uid,
                    approval_id=approval_id,
                    from_status="APPROVED",
                    to_status="CONSUMED",
                )
            assert exc_info.value.code == ErrorCode.CONFLICT

        async with sf() as db:
            row = (
                await db.execute(select(Approval).where(Approval.id == approval_id))
            ).scalar_one()
            assert row.status == "CONSUMED"
            assert row.decided_at is not None
    finally:
        await engine.dispose()
