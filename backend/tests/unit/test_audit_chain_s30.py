"""Scenario S-30: Per-user execution_logs hash chain and tamper detection."""

from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from jarvis.database.models import ExecutionLog, User
from jarvis.database.repositories import AuditLogRepository
from jarvis.database.session import set_rls_user
from jarvis.security.audit_chain import AuditChainEntry, verify_hash_chain


async def test_s30_audit_hash_chain_and_tamper_detection(db_engine: AsyncEngine) -> None:
    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    repo = AuditLogRepository()
    uid = uuid4()

    async with sf() as db, db.begin():
        db.add(User(id=uid, email=f"audit_{uid.hex[:8]}@jarvis.local", display_name="Audit User"))
        await db.flush()
        await set_rls_user(db, uid)
        await repo.append(
            db,
            user_id=uid,
            action="auth.login",
            outcome="SUCCEEDED",
            metadata={"platform": "windows"},
        )
        await repo.append(
            db, user_id=uid, action="chat.message", outcome="SUCCEEDED", metadata={"model": "mock"}
        )
        await repo.append(
            db, user_id=uid, action="auth.logout", outcome="SUCCEEDED", metadata={"ok": True}
        )

    async with sf() as db, db.begin():
        await set_rls_user(db, uid)
        ok, bad_seq = await repo.verify_user_chain(db, uid)
        assert ok is True
        assert bad_seq is None

        rows = list(
            (
                await db.execute(
                    select(ExecutionLog)
                    .where(ExecutionLog.user_id == uid)
                    .order_by(ExecutionLog.seq.asc())
                )
            )
            .scalars()
            .all()
        )
        entries = [
            AuditChainEntry(
                id=r.id,
                user_id=r.user_id,
                seq=r.seq,
                task_id=r.task_id,
                step_id=r.step_id,
                device_id=r.device_id,
                tool_id=r.tool_id,
                action=r.action,
                outcome=r.outcome,
                metadata_json=r.metadata_json,
                prev_hash=r.prev_hash,
                hash=r.hash,
                created_at=r.created_at,
            )
            for r in rows
        ]

    # Tamper detection on metadata, outcome, and missing middle row
    tampered_meta = [
        entries[0],
        replace(entries[1], metadata_json={"model": "tampered"}),
        entries[2],
    ]
    assert verify_hash_chain(tampered_meta) == (False, 2)

    tampered_outcome = [entries[0], replace(entries[1], outcome="DENIED"), entries[2]]
    assert verify_hash_chain(tampered_outcome) == (False, 2)

    deleted_middle = [entries[0], entries[2]]
    assert verify_hash_chain(deleted_middle) == (False, 3)
