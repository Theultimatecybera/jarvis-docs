"""PostgreSQL-only RLS & append-only execution_logs tests (runs in CI / Docker Postgres)."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from jarvis.database.repositories import AuditLogRepository, ConversationRepository
from jarvis.database.session import (
    create_session_factory,
    normalize_async_database_url,
    set_rls_user,
)

PG_URL = os.environ.get("DATABASE_URL", "")
IS_POSTGRES = PG_URL.startswith("postgres")


@pytest.mark.skipif(not IS_POSTGRES, reason="Requires PostgreSQL DATABASE_URL with RLS")
async def test_postgres_rls_enforces_user_isolation_and_append_only_logs() -> None:
    engine = create_async_engine(normalize_async_database_url(PG_URL), future=True)
    sf = create_session_factory(engine)
    user_a = uuid4()
    user_b = uuid4()
    conv_repo = ConversationRepository()
    audit_repo = AuditLogRepository()

    try:
        # Insert users and verify jarvis_app cannot see user_a's rows when app.user_id is user_b
        async with sf() as db, db.begin():
            await db.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, display_name, locale, created_at, updated_at, status) "
                    "VALUES (:id1, :e1, 'A', 'en', NOW(), NOW(), 'ACTIVE'), "
                    "(:id2, :e2, 'B', 'en', NOW(), NOW(), 'ACTIVE')"
                ),
                {
                    "id1": user_a,
                    "e1": f"rls_a_{user_a.hex}@jarvis.local",
                    "id2": user_b,
                    "e2": f"rls_b_{user_b.hex}@jarvis.local",
                },
            )
            await set_rls_user(db, user_a)
            conv_a = await conv_repo.create(db, user_id=user_a, title="PG RLS Secret")
            log_a = await audit_repo.append(
                db, user_id=user_a, action="rls.test", outcome="SUCCEEDED", metadata={"ok": True}
            )

        # Unset app.user_id -> fail closed (0 rows)
        async with sf() as db, db.begin():
            res = await db.execute(
                text("SELECT count(*) FROM conversations WHERE id = :cid"), {"cid": conv_a.id}
            )
            assert res.scalar_one() == 0

        # Set app.user_id = user_b -> 0 rows for user_a's conversation
        async with sf() as db, db.begin():
            await set_rls_user(db, user_b)
            res = await db.execute(
                text("SELECT count(*) FROM conversations WHERE id = :cid"), {"cid": conv_a.id}
            )
            assert res.scalar_one() == 0

        # Verify jarvis_app cannot UPDATE or DELETE execution_logs
        async with sf() as db, db.begin():
            await set_rls_user(db, user_a)
            with pytest.raises(DBAPIError):
                await db.execute(
                    text("UPDATE execution_logs SET action = 'tampered' WHERE id = :lid"),
                    {"lid": log_a.id},
                )
    finally:
        await engine.dispose()
