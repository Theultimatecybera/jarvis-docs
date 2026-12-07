"""Phase 1 core tables, RLS policies, and append-only audit log hash chain.

Revision ID: 0001_phase1_core_tables
Revises: None
Create Date: 2026-12-07

Restore Strategy (docs/DATABASE_DESIGN.md §8 & DEPLOYMENT.md §4):
1. Pre-migration backup: take a verified pg_dump/snapshot before applying in staging/prod:
   `pg_dump --format=custom --file=pre_0001_backup.dump "$DATABASE_ADMIN_URL"`
2. Forward recovery (preferred): initial additive schema migration; on failure, transactional
   DDL rolls back cleanly. Fix configuration and re-run `alembic upgrade head`.
3. Rollback / restore: run `alembic downgrade base` on a maintenance window OR restore the
   pre-migration dump (`pg_restore --clean --if-exists -d "$DATABASE_ADMIN_URL"
   pre_0001_backup.dump`) to satisfy RPO <= 15m and RTO <= 4h. Never run destructive downgrade
   on production data without a verified backup.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_phase1_core_tables"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER_OWNED_TABLES = (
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
)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    json_type: sa.types.TypeEngine[object] = (
        postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()
    )

    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jarvis_app') THEN
                    CREATE ROLE jarvis_app LOGIN PASSWORD 'jarvis_app_local'
                        NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                END IF;
            END
            $$;
            """
        )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False, unique=True),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("locale", sa.String(length=32), nullable=False, server_default="en"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("emergency_stop_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "user_settings",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "preferred_language", sa.String(length=16), nullable=False, server_default="auto"
        ),
        sa.Column(
            "memory_capture_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "proactive_notifications_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "audio_retention_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("audio_retention_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("log_retention_days", sa.Integer(), nullable=False, server_default="365"),
        sa.Column("wake_word_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "devices",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device_name", sa.String(length=120), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("public_key", sa.Text(), nullable=True),
        sa.Column("key_fingerprint", sa.String(length=128), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])

    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("devices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("refresh_token_hash", sa.String(length=64), nullable=False),
        sa.Column("family_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reuse_detected_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_family_id", "sessions", ["family_id"])
    op.create_index("ix_sessions_refresh_token_hash", "sessions", ["refresh_token_hash"])

    op.create_table(
        "device_pairings",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_session_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("device_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_index("ix_device_pairings_user_id", "device_pairings", ["user_id"])

    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])

    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("metadata", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'assistant', 'tool')", name="ck_messages_role"),
    )
    op.create_index("ix_messages_user_id", "messages", ["user_id"])
    op.create_index(
        "ix_messages_conversation_created", "messages", ["conversation_id", "created_at"]
    )

    op.create_table(
        "usage_records",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("input_units", sa.Integer(), nullable=False),
        sa.Column("output_units", sa.Integer(), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("task_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_usage_records_user_id", "usage_records", ["user_id"])

    op.create_table(
        "user_budgets",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("monthly_limit", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("per_task_limit", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("warn_at_percent", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "idempotency_keys",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("key", sa.String(length=128), primary_key=True, nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_ref", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "execution_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("task_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("step_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("device_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("tool_id", sa.String(length=128), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("metadata", json_type, nullable=False),
        sa.Column("prev_hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column("hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('STARTED', 'SUCCEEDED', 'FAILED', 'DENIED', 'CANCELLED', 'TIMED_OUT')",
            name="ck_execution_logs_outcome",
        ),
        sa.UniqueConstraint("user_id", "seq", name="uq_execution_logs_user_seq"),
    )
    op.create_index("ix_execution_logs_user_created", "execution_logs", ["user_id", "created_at"])

    if is_pg:
        op.execute("GRANT USAGE ON SCHEMA public TO jarvis_app")
        op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE users TO jarvis_app")
        for tbl in USER_OWNED_TABLES:
            if tbl == "execution_logs":
                # Append-only per DATABASE_DESIGN.md section 3: INSERT and SELECT only for app role
                op.execute(f"GRANT SELECT, INSERT ON TABLE {tbl} TO jarvis_app")
            else:
                op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {tbl} TO jarvis_app")

            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"""
                CREATE POLICY {tbl}_user_isolation ON {tbl}
                USING (user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)
                WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)
                """
            )

        op.execute(
            """
            CREATE OR REPLACE FUNCTION prevent_execution_logs_mutation()
            RETURNS trigger AS $$
            BEGIN
                IF current_user = 'jarvis_app' THEN
                    RAISE EXCEPTION 'execution_logs is append-only for application role';
                END IF;
                RETURN OLD;
            END;
            $$ LANGUAGE plpgsql;

            CREATE TRIGGER trg_execution_logs_append_only
            BEFORE UPDATE OR DELETE ON execution_logs
            FOR EACH ROW EXECUTE FUNCTION prevent_execution_logs_mutation();
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if is_pg:
        op.execute("DROP TRIGGER IF EXISTS trg_execution_logs_append_only ON execution_logs")
        op.execute("DROP FUNCTION IF EXISTS prevent_execution_logs_mutation()")
        for tbl in reversed(USER_OWNED_TABLES):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_user_isolation ON {tbl}")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

    for tbl in reversed(USER_OWNED_TABLES):
        op.drop_table(tbl)
    op.drop_table("users")
