"""Create Phase 5 evidence, claim, conflict, report, and citation validation tables.

Revision ID: 0003_phase5_evidence_and_reports
Revises: 0002_phase4_research_sources
Create Date: 2026-12-03 05:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_phase5_evidence_and_reports"
down_revision: Union[str, Sequence[str], None] = "0002_phase4_research_sources"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "evidence_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("source_title", sa.String(length=500), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=False),
        sa.Column("supporting_text", sa.Text(), nullable=False),
        sa.Column("exact_quote", sa.Text(), nullable=False),
        sa.Column("quote_hash", sa.String(length=64), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=True),
        sa.Column("char_end", sa.Integer(), nullable=True),
        sa.Column("section_hint", sa.String(length=200), nullable=True),
        sa.Column("evidence_type", sa.String(length=32), nullable=False),
        sa.Column("relevance_score", sa.Float(), nullable=False),
        sa.Column("quality_score", sa.Float(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("limitations", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_evidence_records_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["research_sources.id"],
            name=op.f("fk_evidence_records_source_id_research_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_records")),
        sa.UniqueConstraint("execution_id", "quote_hash", name="uq_evidence_records_exec_quote_hash"),
    )
    op.create_index("ix_evidence_records_exec_source", "evidence_records", ["execution_id", "source_id"])
    op.create_index(op.f("ix_evidence_records_execution_id"), "evidence_records", ["execution_id"])
    op.create_index(op.f("ix_evidence_records_source_id"), "evidence_records", ["source_id"])
    op.create_index(op.f("ix_evidence_records_verification_status"), "evidence_records", ["verification_status"])

    op.create_table(
        "research_claims",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("claim_hash", sa.String(length=64), nullable=False),
        sa.Column("claim_category", sa.String(length=32), nullable=False),
        sa.Column("importance", sa.String(length=16), nullable=False),
        sa.Column("support_status", sa.String(length=32), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("confidence_label", sa.String(length=16), nullable=False),
        sa.Column("conflict_status", sa.String(length=32), nullable=False),
        sa.Column("limitations", sa.Text(), nullable=True),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_research_claims_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_claims")),
        sa.UniqueConstraint("execution_id", "claim_hash", name="uq_research_claims_exec_claim_hash"),
    )
    op.create_index("ix_research_claims_exec_status", "research_claims", ["execution_id", "support_status"])
    op.create_index(op.f("ix_research_claims_execution_id"), "research_claims", ["execution_id"])
    op.create_index(op.f("ix_research_claims_support_status"), "research_claims", ["support_status"])

    op.create_table(
        "claim_evidence",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("claim_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("evidence_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("stance", sa.String(length=32), nullable=False),
        sa.Column("relevance_score", sa.Float(), nullable=False),
        sa.Column("rationale_summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["research_claims.id"],
            name=op.f("fk_claim_evidence_claim_id_research_claims"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence_records.id"],
            name=op.f("fk_claim_evidence_evidence_id_evidence_records"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_claim_evidence_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["research_sources.id"],
            name=op.f("fk_claim_evidence_source_id_research_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_evidence")),
        sa.UniqueConstraint("claim_id", "evidence_id", name="uq_claim_evidence_claim_ev"),
    )
    op.create_index(op.f("ix_claim_evidence_claim_id"), "claim_evidence", ["claim_id"])
    op.create_index(op.f("ix_claim_evidence_evidence_id"), "claim_evidence", ["evidence_id"])
    op.create_index(op.f("ix_claim_evidence_execution_id"), "claim_evidence", ["execution_id"])
    op.create_index(op.f("ix_claim_evidence_source_id"), "claim_evidence", ["source_id"])

    op.create_table(
        "research_conflicts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("claim_ids", _json_type(), nullable=False),
        sa.Column("side_a_evidence_ids", _json_type(), nullable=False),
        sa.Column("side_b_evidence_ids", _json_type(), nullable=False),
        sa.Column("conflict_category", sa.String(length=48), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("resolution_status", sa.String(length=32), nullable=False),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_research_conflicts_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_conflicts")),
    )
    op.create_index(op.f("ix_research_conflicts_conflict_category"), "research_conflicts", ["conflict_category"])
    op.create_index(op.f("ix_research_conflicts_execution_id"), "research_conflicts", ["execution_id"])
    op.create_index(op.f("ix_research_conflicts_resolution_status"), "research_conflicts", ["resolution_status"])

    op.create_table(
        "research_reports",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("research_goal", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("validation_passed", sa.Boolean(), nullable=False),
        sa.Column("repair_attempts", sa.Integer(), nullable=False),
        sa.Column("evidence_coverage_pct", sa.Float(), nullable=False),
        sa.Column("report_json", _json_type(), nullable=False),
        sa.Column("markdown_content", sa.Text(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_research_reports_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_reports")),
        sa.UniqueConstraint("execution_id", name="uq_research_reports_execution_id"),
    )
    op.create_index(op.f("ix_research_reports_execution_id"), "research_reports", ["execution_id"])
    op.create_index(op.f("ix_research_reports_status"), "research_reports", ["status"])

    op.create_table(
        "report_citations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("report_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("evidence_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("claim_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("citation_key", sa.String(length=128), nullable=False),
        sa.Column("validation_status", sa.String(length=40), nullable=False),
        sa.Column("valid", sa.Boolean(), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["research_claims.id"],
            name=op.f("fk_report_citations_claim_id_research_claims"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence_records.id"],
            name=op.f("fk_report_citations_evidence_id_evidence_records"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_report_citations_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["research_reports.id"],
            name=op.f("fk_report_citations_report_id_research_reports"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["research_sources.id"],
            name=op.f("fk_report_citations_source_id_research_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_citations")),
    )
    op.create_index(op.f("ix_report_citations_execution_id"), "report_citations", ["execution_id"])
    op.create_index(op.f("ix_report_citations_report_id"), "report_citations", ["report_id"])
    op.create_index(op.f("ix_report_citations_source_id"), "report_citations", ["source_id"])
    op.create_index(op.f("ix_report_citations_validation_status"), "report_citations", ["validation_status"])


def downgrade() -> None:
    op.drop_index(op.f("ix_report_citations_validation_status"), table_name="report_citations")
    op.drop_index(op.f("ix_report_citations_source_id"), table_name="report_citations")
    op.drop_index(op.f("ix_report_citations_report_id"), table_name="report_citations")
    op.drop_index(op.f("ix_report_citations_execution_id"), table_name="report_citations")
    op.drop_table("report_citations")

    op.drop_index(op.f("ix_research_reports_status"), table_name="research_reports")
    op.drop_index(op.f("ix_research_reports_execution_id"), table_name="research_reports")
    op.drop_table("research_reports")

    op.drop_index(op.f("ix_research_conflicts_resolution_status"), table_name="research_conflicts")
    op.drop_index(op.f("ix_research_conflicts_execution_id"), table_name="research_conflicts")
    op.drop_index(op.f("ix_research_conflicts_conflict_category"), table_name="research_conflicts")
    op.drop_table("research_conflicts")

    op.drop_index(op.f("ix_claim_evidence_source_id"), table_name="claim_evidence")
    op.drop_index(op.f("ix_claim_evidence_execution_id"), table_name="claim_evidence")
    op.drop_index(op.f("ix_claim_evidence_evidence_id"), table_name="claim_evidence")
    op.drop_index(op.f("ix_claim_evidence_claim_id"), table_name="claim_evidence")
    op.drop_table("claim_evidence")

    op.drop_index(op.f("ix_research_claims_support_status"), table_name="research_claims")
    op.drop_index(op.f("ix_research_claims_execution_id"), table_name="research_claims")
    op.drop_index("ix_research_claims_exec_status", table_name="research_claims")
    op.drop_table("research_claims")

    op.drop_index(op.f("ix_evidence_records_verification_status"), table_name="evidence_records")
    op.drop_index(op.f("ix_evidence_records_source_id"), table_name="evidence_records")
    op.drop_index(op.f("ix_evidence_records_execution_id"), table_name="evidence_records")
    op.drop_index("ix_evidence_records_exec_source", table_name="evidence_records")
    op.drop_table("evidence_records")
