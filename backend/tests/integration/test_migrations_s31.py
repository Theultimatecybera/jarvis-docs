"""Scenario S-31: Forward/rollback Alembic migrations and schema constraints."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


def test_s31_alembic_forward_and_downgrade_on_disposable_db(tmp_path: Path) -> None:
    backend_root = Path(__file__).resolve().parents[2]
    db_path = tmp_path / "alembic_test.db"
    sync_url = f"sqlite:///{db_path.as_posix()}"

    old_admin = os.environ.get("DATABASE_ADMIN_URL")
    os.environ["DATABASE_ADMIN_URL"] = sync_url
    try:
        cfg = Config(str(backend_root / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_root / "src/jarvis/database/migrations"))
        command.upgrade(cfg, "head")

        engine = create_engine(sync_url)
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

        # Verify CHECK constraint rejects invalid role/outcome
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, display_name, locale, created_at, updated_at, status) "
                    "VALUES ('00000000-0000-0000-0000-000000000001', 'a@b.c', 'A', 'en', "
                    "'2026-12-07T00:00:00Z', '2026-12-07T00:00:00Z', 'ACTIVE')"
                )
            )
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO execution_logs "
                    "(id, user_id, seq, action, outcome, metadata, prev_hash, hash, created_at) "
                    "VALUES ('00000000-0000-0000-0000-000000000002', "
                    "'00000000-0000-0000-0000-000000000001', 1, 'x', 'BOGUS', '{}', "
                    "X'00', X'00', '2026-12-07T00:00:00Z')"
                )
            )
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO tasks "
                    "(id, user_id, status, priority, tainted, created_at) "
                    "VALUES ('00000000-0000-0000-0000-000000000003', "
                    "'00000000-0000-0000-0000-000000000001', 'BOGUS_STATE', 'NORMAL', 0, "
                    "'2026-12-07T00:00:00Z')"
                )
            )
        engine.dispose()

        command.downgrade(cfg, "base")
        engine_after = create_engine(sync_url)
        assert not expected.intersection(set(inspect(engine_after).get_table_names()))
        engine_after.dispose()
    finally:
        if old_admin is None:
            os.environ.pop("DATABASE_ADMIN_URL", None)
        else:
            os.environ["DATABASE_ADMIN_URL"] = old_admin
