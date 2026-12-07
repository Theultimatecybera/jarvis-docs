"""Scenario S-30: Per-user execution_logs hash chain and tamper detection."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from jarvis.database.models import ExecutionLog, User
from jarvis.database.repositories import AuditLogRepository


async def test_s30_audit_hash_chain_and_tamper_detection(db_engine: AsyncEngine) -> None:
    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    repo = AuditLogRepository()
    uid = uuid4()

    async with sf() as db, db.begin():
        db.add(User(id=uid, email="audit@jarvis.local", display_name="Audit User"))
        await db.flush()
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
        ok, bad_seq = await repo.verify_user_chain(db, uid)
        assert ok is True
        assert bad_seq is None

    # Tamper with row seq=2 metadata directly in DB and verify detection
    async with sf() as db, db.begin():
        res = await db.execute(
            select(ExecutionLog).where(ExecutionLog.user_id == uid, ExecutionLog.seq == 2)
        )
        row2 = res.scalar_one()
        row2.metadata_json = {"model": "tampered"}
        await db.flush()

    async with sf() as db, db.begin():
        ok, bad_seq = await repo.verify_user_chain(db, uid)
        assert ok is False
        assert bad_seq == 2
