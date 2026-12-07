"""Phase 4/5 vertical slice tables, deferred FKs, and RLS policies.

Revision ID: 0002_phase4_5_vertical_slice
Revises: 0001_phase1_core_tables
Create Date: 2026-12-07

Restore Strategy (docs/DATABASE_DESIGN.md §8 & DEPLOYMENT.md §4):
1. Pre-migration backup: capture a verified snapshot before upgrading staging/prod:
   `pg_dump --format=custom --file=pre_0002_backup.dump "$DATABASE_ADMIN_URL"`
2. Forward recovery (preferred): this migration creates additive Phase 4/5 tables and adds
   nullable FK constraints (`execution_logs.task_id`, `usage_records.task_id`) referencing
   `tasks(id)`. On failure, transactional DDL rolls back cleanly; re-run `alembic upgrade head`.
3. Rollback / restore: run `alembic downgrade 0001_phase1_core_tables` during a maintenance
   window (drops the new tables and deferred FKs) OR restore `pre_0002_backup.dump` with
   `pg_restore --clean --if-exists -d "$DATABASE_ADMIN_URL" pre_0002_backup.dump`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_phase4_5_vertical_slice"
down_revision: str | Sequence[str] | None = "0001_phase1_core_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER_OWNED_TABLES = (
    "tasks",
    "task_steps",
    "approvals",
    "tool_permissions",
)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    json_type: sa.types.TypeEngine[object] = (
        postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()
    )

    op.create_table(
        "tasks",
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
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="CREATED"),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="NORMAL"),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("plan", json_type, nullable=True),
        sa.Column("result", json_type, nullable=True),
        sa.Column("tainted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('CREATED', 'PLANNING', 'CLARIFICATION_NEEDED', 'POLICY_CHECK', "
            "'WAITING_APPROVAL', 'QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED', "
            "'TIMED_OUT', 'REJECTED', 'EXPIRED', 'DENIED')",
            name="ck_tasks_status",
        ),
        sa.CheckConstraint("priority IN ('LOW', 'NORMAL', 'HIGH')", name="ck_tasks_priority"),
    )
    op.create_index("ix_tasks_user_status_created", "tasks", ["user_id", "status", "created_at"])
    op.create_index(
        "uq_tasks_user_idempotency_key",
        "tasks",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "task_steps",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("agent", sa.String(length=64), nullable=False),
        sa.Column("tool_id", sa.String(length=128), nullable=False),
        sa.Column("tool_version", sa.String(length=32), nullable=False),
        sa.Column("args_hash", sa.String(length=80), nullable=False),
        sa.Column("input", json_type, nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("output", json_type, nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'WAITING_APPROVAL', 'QUEUED', 'RUNNING', 'SUCCEEDED', "
            "'FAILED', 'SKIPPED', 'CANCELLED', 'TIMED_OUT')",
            name="ck_task_steps_status",
        ),
        sa.UniqueConstraint("task_id", "step_index", name="uq_task_steps_task_step_index"),
    )
    op.create_index("ix_task_steps_user_id", "task_steps", ["user_id"])

    op.create_table(
        "approvals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "task_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "step_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("task_steps.id", ondelete="CASCADE"),
            nullable=False,
        ),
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
        sa.Column("tool_id", sa.String(length=128), nullable=False),
        sa.Column("tool_version", sa.String(length=32), nullable=False),
        sa.Column("args_hash", sa.String(length=80), nullable=False),
        sa.Column("target_resource", sa.String(length=256), nullable=False),
        sa.Column("action_summary", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.String(length=8), nullable=False),
        sa.Column("nonce", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("requires_step_up", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_device_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("risk_level IN ('L1', 'L2', 'L3')", name="ck_approvals_risk_level"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED', 'INVALIDATED', 'CONSUMED')",
            name="ck_approvals_status",
        ),
    )
    op.create_index(
        "ix_approvals_user_status_expires", "approvals", ["user_id", "status", "expires_at"]
    )

    op.create_table(
        "tool_definitions",
        sa.Column("tool_id", sa.String(length=128), primary_key=True, nullable=False),
        sa.Column("version", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("definition", json_type, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "tool_permissions",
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
        sa.Column("tool_id", sa.String(length=128), nullable=False),
        sa.Column("permission_level", sa.String(length=32), nullable=False),
        sa.Column("constraints", json_type, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "permission_level IN ('DISABLED', 'AUTO', 'PRE_APPROVED', 'ASK_EACH_TIME')",
            name="ck_tool_permissions_level",
        ),
        sa.UniqueConstraint("user_id", "device_id", "tool_id", name="uq_tool_permissions_scope"),
    )
    op.create_index("ix_tool_permissions_user_id", "tool_permissions", ["user_id"])
    op.create_index(
        "uq_tool_permissions_default_scope",
        "tool_permissions",
        ["user_id", "tool_id"],
        unique=True,
        postgresql_where=sa.text("device_id IS NULL"),
        sqlite_where=sa.text("device_id IS NULL"),
    )

    # Deferred Phase 1 foreign keys on PostgreSQL (SQLite lacks ALTER ADD CONSTRAINT)
    if is_pg:
        op.create_foreign_key(
            "fk_execution_logs_task_id",
            "execution_logs",
            "tasks",
            ["task_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_foreign_key(
            "fk_usage_records_task_id",
            "usage_records",
            "tasks",
            ["task_id"],
            ["id"],
            ondelete="SET NULL",
        )

        op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE tool_definitions TO jarvis_app")
        for tbl in USER_OWNED_TABLES:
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


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        for tbl in reversed(USER_OWNED_TABLES):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_user_isolation ON {tbl}")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")
        op.drop_constraint("fk_usage_records_task_id", "usage_records", type_="foreignkey")
        op.drop_constraint("fk_execution_logs_task_id", "execution_logs", type_="foreignkey")

    op.drop_index("uq_tool_permissions_default_scope", table_name="tool_permissions")
    op.drop_index("ix_tool_permissions_user_id", table_name="tool_permissions")
    op.drop_table("tool_permissions")
    op.drop_table("tool_definitions")
    op.drop_index("ix_approvals_user_status_expires", table_name="approvals")
    op.drop_table("approvals")
    op.drop_index("ix_task_steps_user_id", table_name="task_steps")
    op.drop_table("task_steps")
    op.drop_index("uq_tasks_user_idempotency_key", table_name="tasks")
    op.drop_index("ix_tasks_user_status_created", table_name="tasks")
    op.drop_table("tasks")
