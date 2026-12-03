"""Add Phase 6 execution recovery fields, worker leases, and idempotency_records table.

Revision ID: 0004_phase6_reliability
Revises: 0003_phase5_evidence_and_reports
Create Date: 2026-12-03 05:15:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0004_phase6_reliability"
down_revision: Union[str, Sequence[str], None] = "0003_phase5_evidence_and_reports"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("research_executions", sa.Column("worker_id", sa.String(length=128), nullable=True))
    op.add_column(
        "research_executions", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "research_executions", sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "research_executions",
        sa.Column("execution_deadline_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("research_executions", sa.Column("current_stage", sa.String(length=48), nullable=True))
    op.add_column("research_executions", sa.Column("current_task_id", sa.String(length=64), nullable=True))
    op.add_column(
        "research_executions",
        sa.Column("recovery_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "research_executions",
        sa.Column("max_recovery_attempts", sa.Integer(), nullable=False, server_default="2"),
    )
    op.add_column("research_executions", sa.Column("last_checkpoint_json", _json_type(), nullable=True))
    op.add_column(
        "research_executions",
        sa.Column("cancellation_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "research_executions", sa.Column("cancellation_reason", sa.String(length=300), nullable=True)
    )

    op.create_index(op.f("ix_research_executions_worker_id"), "research_executions", ["worker_id"])
    op.create_index(
        op.f("ix_research_executions_lease_expires_at"), "research_executions", ["lease_expires_at"]
    )
    op.create_index(
        op.f("ix_research_executions_last_heartbeat_at"), "research_executions", ["last_heartbeat_at"]
    )

    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("operation", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("response_status_code", sa.Integer(), nullable=True),
        sa.Column("response_body_json", _json_type(), nullable=True),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_idempotency_records")),
        sa.UniqueConstraint("scope_key", "operation", "idempotency_key", name="uq_idempotency_scope_op_key"),
    )
    op.create_index("ix_idempotency_records_expires", "idempotency_records", ["expires_at"])
    op.create_index(op.f("ix_idempotency_records_scope_key"), "idempotency_records", ["scope_key"])
    op.create_index(op.f("ix_idempotency_records_operation"), "idempotency_records", ["operation"])
    op.create_index(op.f("ix_idempotency_records_status"), "idempotency_records", ["status"])


def downgrade() -> None:
    op.drop_index(op.f("ix_idempotency_records_status"), table_name="idempotency_records")
    op.drop_index(op.f("ix_idempotency_records_operation"), table_name="idempotency_records")
    op.drop_index(op.f("ix_idempotency_records_scope_key"), table_name="idempotency_records")
    op.drop_index("ix_idempotency_records_expires", table_name="idempotency_records")
    op.drop_table("idempotency_records")

    op.drop_index(op.f("ix_research_executions_last_heartbeat_at"), table_name="research_executions")
    op.drop_index(op.f("ix_research_executions_lease_expires_at"), table_name="research_executions")
    op.drop_index(op.f("ix_research_executions_worker_id"), table_name="research_executions")

    op.drop_column("research_executions", "cancellation_reason")
    op.drop_column("research_executions", "cancellation_requested")
    op.drop_column("research_executions", "last_checkpoint_json")
    op.drop_column("research_executions", "max_recovery_attempts")
    op.drop_column("research_executions", "recovery_attempts")
    op.drop_column("research_executions", "current_task_id")
    op.drop_column("research_executions", "current_stage")
    op.drop_column("research_executions", "execution_deadline_at")
    op.drop_column("research_executions", "last_heartbeat_at")
    op.drop_column("research_executions", "lease_expires_at")
    op.drop_column("research_executions", "worker_id")
