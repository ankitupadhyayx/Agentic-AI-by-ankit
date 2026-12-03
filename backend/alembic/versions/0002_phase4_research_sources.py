"""Create Phase 4 research_sources table for retrieved and extracted sources.

Revision ID: 0002_phase4_research_sources
Revises: 0001_phase3_tables
Create Date: 2026-12-03 04:40:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_phase4_research_sources"
down_revision: Union[str, Sequence[str], None] = "0001_phase3_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "research_sources",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("canonical_url_hash", sa.String(length=64), nullable=False),
        sa.Column("final_url", sa.Text(), nullable=True),
        sa.Column("domain", sa.String(length=255), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("snippet", sa.Text(), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("extracted_title", sa.String(length=500), nullable=True),
        sa.Column("meta_description", sa.Text(), nullable=True),
        sa.Column("author", sa.String(length=255), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("relevance_score", sa.Float(), nullable=False),
        sa.Column("freshness_score", sa.Float(), nullable=False),
        sa.Column("quality_score", sa.Float(), nullable=False),
        sa.Column("diversity_score", sa.Float(), nullable=False),
        sa.Column("final_score", sa.Float(), nullable=False),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("extraction_error_code", sa.String(length=64), nullable=True),
        sa.Column("extraction_error_message", sa.String(length=500), nullable=True),
        sa.Column("discovered_by_queries", _json_type(), nullable=False),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["research_executions.id"],
            name=op.f("fk_research_sources_execution_id_research_executions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_sources")),
        sa.UniqueConstraint(
            "execution_id",
            "canonical_url_hash",
            name="uq_research_sources_exec_url_hash",
        ),
    )
    op.create_index(
        "ix_research_sources_exec_final_score",
        "research_sources",
        ["execution_id", "final_score"],
        unique=False,
    )
    op.create_index(
        "ix_research_sources_exec_domain",
        "research_sources",
        ["execution_id", "domain"],
        unique=False,
    )
    op.create_index(
        "ix_research_sources_exec_status",
        "research_sources",
        ["execution_id", "extraction_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_sources_execution_id"),
        "research_sources",
        ["execution_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_sources_domain"),
        "research_sources",
        ["domain"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_sources_provider"),
        "research_sources",
        ["provider"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_sources_extraction_status"),
        "research_sources",
        ["extraction_status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_research_sources_extraction_status"), table_name="research_sources")
    op.drop_index(op.f("ix_research_sources_provider"), table_name="research_sources")
    op.drop_index(op.f("ix_research_sources_domain"), table_name="research_sources")
    op.drop_index(op.f("ix_research_sources_execution_id"), table_name="research_sources")
    op.drop_index("ix_research_sources_exec_status", table_name="research_sources")
    op.drop_index("ix_research_sources_exec_domain", table_name="research_sources")
    op.drop_index("ix_research_sources_exec_final_score", table_name="research_sources")
    op.drop_table("research_sources")
