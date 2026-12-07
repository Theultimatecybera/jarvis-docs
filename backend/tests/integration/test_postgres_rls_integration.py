"""PostgreSQL S-10 (RLS isolation), S-30/append-only logs, and S-31 (migrations) tests."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from jarvis.database.repositories import (
    AuditLogRepository,
    ConversationRepository,
    MessageRepository,
)
from jarvis.database.session import (
    create_session_factory,
    normalize_async_database_url,
    set_rls_user,
)

PG_URL = os.environ.get("DATABASE_URL", "")
PG_ADMIN_URL = os.environ.get("DATABASE_ADMIN_URL", "")
IS_POSTGRES = PG_URL.startswith("postgres")


def _require_postgres_or_skip() -> None:
    if not IS_POSTGRES:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("PostgreSQL DATABASE_URL is required when REQUIRE_POSTGRES_TESTS=1")
        pytest.skip("Requires PostgreSQL DATABASE_URL with RLS")


async def test_postgres_rls_enforces_user_isolation_and_append_only_logs() -> None:
    """Postgres S-10 & append-only execution_logs: RLS across tables + tamper resistance."""
    _require_postgres_or_skip()
    engine = create_async_engine(
        normalize_async_database_url(PG_URL), future=True, poolclass=NullPool
    )
    sf = create_session_factory(engine)
    user_a = uuid4()
    user_b = uuid4()
    conv_repo = ConversationRepository()
    msg_repo = MessageRepository()
    audit_repo = AuditLogRepository()

    try:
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
            msg_a = await msg_repo.create(
                db,
                user_id=user_a,
                conversation_id=conv_a.id,
                role="user",
                content="User A confidential text",
                language="en",
            )
            log_a = await audit_repo.append(
                db, user_id=user_a, action="rls.test", outcome="SUCCEEDED", metadata={"ok": True}
            )

        # Unset app.user_id -> fail closed (0 rows across conversations, messages, execution_logs)
        async with sf() as db, db.begin():
            for table, row_id in (
                ("conversations", conv_a.id),
                ("messages", msg_a.id),
                ("execution_logs", log_a.id),
            ):
                res = await db.execute(
                    text(f"SELECT count(*) FROM {table} WHERE id = :rid"),  # noqa: S608
                    {"rid": row_id},
                )
                assert res.scalar_one() == 0

        # Set app.user_id = user_b -> 0 rows visible for User A across tables
        async with sf() as db, db.begin():
            await set_rls_user(db, user_b)
            for table, row_id in (
                ("conversations", conv_a.id),
                ("messages", msg_a.id),
                ("execution_logs", log_a.id),
            ):
                res = await db.execute(
                    text(f"SELECT count(*) FROM {table} WHERE id = :rid"),  # noqa: S608
                    {"rid": row_id},
                )
                assert res.scalar_one() == 0

        # Set app.user_id = user_a -> User A can read own rows and verify hash chain
        async with sf() as db, db.begin():
            await set_rls_user(db, user_a)
            ok, bad_seq = await audit_repo.verify_user_chain(db, user_a)
            assert ok is True
            assert bad_seq is None

        # Verify jarvis_app cannot UPDATE or DELETE execution_logs
        async with sf() as db, db.begin():
            await set_rls_user(db, user_a)
            with pytest.raises(DBAPIError):
                await db.execute(
                    text("UPDATE execution_logs SET action = 'tampered' WHERE id = :lid"),
                    {"lid": log_a.id},
                )

        async with sf() as db, db.begin():
            await set_rls_user(db, user_a)
            with pytest.raises(DBAPIError):
                await db.execute(
                    text("DELETE FROM execution_logs WHERE id = :lid"),
                    {"lid": log_a.id},
                )
    finally:
        await engine.dispose()


def test_postgres_s31_alembic_upgrade_constraints_and_downgrade() -> None:
    """Postgres S-31: disposable DB forward migration, CHECKs, RLS, and downgrade."""
    _require_postgres_or_skip()
    if not PG_ADMIN_URL:
        pytest.fail("DATABASE_ADMIN_URL is required for PostgreSQL S-31 migration test")

    backend_root = Path(__file__).resolve().parents[2]
    temp_db = f"jarvis_s31_{uuid4().hex[:8]}"
    admin_conn_str = PG_ADMIN_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    base_url, _ = admin_conn_str.rsplit("/", 1)
    temp_url = f"{base_url}/{temp_db}"
    sa_temp_url = temp_url.replace("postgresql://", "postgresql+psycopg://", 1)

    with psycopg.connect(admin_conn_str, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{temp_db}"')

    old_admin = os.environ.get("DATABASE_ADMIN_URL")
    try:
        os.environ["DATABASE_ADMIN_URL"] = temp_url
        cfg = Config(str(backend_root / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_root / "src/jarvis/database/migrations"))

        # Forward migration
        command.upgrade(cfg, "head")

        engine = create_engine(sa_temp_url)
        tables = set(inspect(engine).get_table_names())
        expected = {
            "users",
            "user_settings",
            "devices",
            "sessions",
            "device_pairings",
            "conversations",
            "messages",
            "usage_records",
            "user_budgets",
            "idempotency_keys",
            "execution_logs",
            "tasks",
            "task_steps",
            "approvals",
            "tool_definitions",
            "tool_permissions",
        }
        assert expected.issubset(tables)

        # Verify RLS is enabled and forced on all user-owned tables + CHECK constraints
        with engine.begin() as conn:
            rls_rows = conn.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = ANY(:names)"
                ),
                {"names": list(expected - {"users", "tool_definitions"})},
            ).fetchall()
            assert len(rls_rows) == len(expected) - 2
            for _name, rls_on, rls_force in rls_rows:
                assert rls_on is True
                assert rls_force is True

            uid = uuid4()
            conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, display_name, locale, created_at, updated_at, status) "
                    "VALUES (:uid, 's31@jarvis.local', 'S31', 'en', NOW(), NOW(), 'ACTIVE')"
                ),
                {"uid": uid},
            )

        with pytest.raises(DBAPIError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO execution_logs "
                    "(id, user_id, seq, action, outcome, metadata, prev_hash, hash, created_at) "
                    "VALUES (:lid, :uid, 1, 'x', 'INVALID_OUTCOME', '{}'::jsonb, "
                    "decode('00', 'hex'), decode('00', 'hex'), NOW())"
                ),
                {"lid": uuid4(), "uid": uid},
            )
        with pytest.raises(DBAPIError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO tasks "
                    "(id, user_id, status, priority, tainted, created_at) "
                    "VALUES (:tid, :uid, 'INVALID_STATE', 'NORMAL', false, NOW())"
                ),
                {"tid": uuid4(), "uid": uid},
            )
        # Deferred FK on execution_logs.task_id -> tasks(id)
        with pytest.raises(DBAPIError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO execution_logs "
                    "(id, user_id, seq, task_id, action, outcome, metadata, prev_hash, hash, "
                    "created_at) "
                    "VALUES (:lid, :uid, 2, :missing_tid, 'fk.check', 'SUCCEEDED', '{}'::jsonb, "
                    "decode('00', 'hex'), decode('00', 'hex'), NOW())"
                ),
                {"lid": uuid4(), "uid": uid, "missing_tid": uuid4()},
            )
        engine.dispose()

        # Downgrade 0002 -> 0001 then upgrade back to head before full base downgrade
        command.downgrade(cfg, "0001_phase1_core_tables")
        engine_mid = create_engine(sa_temp_url)
        mid_tables = set(inspect(engine_mid).get_table_names())
        assert "users" in mid_tables
        assert "tasks" not in mid_tables
        engine_mid.dispose()

        command.upgrade(cfg, "head")
        engine_reupgraded = create_engine(sa_temp_url)
        assert expected.issubset(set(inspect(engine_reupgraded).get_table_names()))
        engine_reupgraded.dispose()

        # Downgrade restore path check
        command.downgrade(cfg, "base")
        engine_after = create_engine(sa_temp_url)
        assert not expected.intersection(set(inspect(engine_after).get_table_names()))
        engine_after.dispose()
    finally:
        if old_admin is None:
            os.environ.pop("DATABASE_ADMIN_URL", None)
        else:
            os.environ["DATABASE_ADMIN_URL"] = old_admin
        with psycopg.connect(admin_conn_str, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{temp_db}" WITH (FORCE)')
