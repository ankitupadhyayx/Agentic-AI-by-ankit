"""Create Phase 3 research execution tables.

Revision ID: 0001_phase3_tables
Revises:
Create Date: 2026-12-03 04:15:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_phase3_tables"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "research_sessions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("session_identifier", sa.String(length=128), nullable=True),
        sa.Column("owner_token_hash", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_sessions")),
    )
    op.create_index(
        op.f("ix_research_sessions_owner_token_hash"),
        "research_sessions",
        ["owner_token_hash"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_sessions_session_identifier"),
        "research_sessions",
        ["session_identifier"],
        unique=False,
    )

    op.create_table(
        "research_executions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("session_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("original_objective", sa.Text(), nullable=False),
        sa.Column("normalized_objective", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_summary", sa.String(length=1000), nullable=True),
        sa.Column("execution_metadata", _json_type(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["research_sessions.id"],
            name=op.f("fk_research_executions_session_id_research_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_executions")),
    )
    op.create_index(
        op.f("ix_research_executions_session_id"),
        "research_executions",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_executions_status"),
        "research_executions",
        ["status"],
        unique=False,
    )

    op.create_table(
        "research_plans",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("plan_json", _json_type(), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_research_plans_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_plans")),
        sa.UniqueConstraint(
            "execution_id",
            "plan_version",
            name="uq_research_plans_exec_version",
        ),
    )
    op.create_index(
        op.f("ix_research_plans_execution_id"),
        "research_plans",
        ["execution_id"],
        unique=False,
    )

    op.create_table(
        "research_tasks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("plan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("task_type", sa.String(length=32), nullable=False),
        sa.Column("assigned_tool", sa.String(length=64), nullable=True),
        sa.Column("dependencies", _json_type(), nullable=False),
        sa.Column("input_parameters", _json_type(), nullable=False),
        sa.Column("expected_output", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("result_json", _json_type(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_summary", sa.String(length=1000), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["research_plans.id"],
            name=op.f("fk_research_tasks_plan_id_research_plans"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_tasks")),
        sa.UniqueConstraint("plan_id", "task_id", name="uq_research_tasks_plan_task_id"),
    )
    op.create_index(
        op.f("ix_research_tasks_plan_id"),
        "research_tasks",
        ["plan_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_tasks_status"),
        "research_tasks",
        ["status"],
        unique=False,
    )

    op.create_table(
        "tool_execution_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=True),
        sa.Column("tool_name", sa.String(length=64), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("input_summary", sa.String(length=500), nullable=True),
        sa.Column("output_summary", sa.String(length=500), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_tool_execution_events_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_execution_events")),
        sa.UniqueConstraint(
            "execution_id",
            "sequence_number",
            name="uq_tool_execution_events_exec_seq",
        ),
    )
    op.create_index(
        "ix_tool_execution_events_exec_created",
        "tool_execution_events",
        ["execution_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_execution_events_created_at"),
        "tool_execution_events",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_execution_events_event_type"),
        "tool_execution_events",
        ["event_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_execution_events_execution_id"),
        "tool_execution_events",
        ["execution_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_execution_events_task_id"),
        "tool_execution_events",
        ["task_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("tool_execution_events")
    op.drop_table("research_tasks")
    op.drop_table("research_plans")
    op.drop_table("research_executions")
    op.drop_table("research_sessions")
