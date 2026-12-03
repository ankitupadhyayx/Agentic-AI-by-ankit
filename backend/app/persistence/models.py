"""SQLAlchemy 2.x ORM models for Phase 3 research sessions, executions, plans, tasks, and events."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.persistence.database import Base


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC DateTime compatible with both PostgreSQL and SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


JSONBType = JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ResearchSession(Base):
    """Logical workspace session grouping one or more research executions."""

    __tablename__ = "research_sessions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    session_identifier: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    owner_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    executions: Mapped[list["ResearchExecution"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
    )


class ResearchExecution(Base):
    """Persistent execution lifecycle record with optimistic concurrency versioning."""

    __tablename__ = "research_executions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    original_objective: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_objective: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    execution_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)
    execution_deadline_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    current_stage: Mapped[str | None] = mapped_column(String(48), nullable=True)
    current_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recovery_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_recovery_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    last_checkpoint_json: Mapped[dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)
    cancellation_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cancellation_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)

    session: Mapped[ResearchSession] = relationship(back_populates="executions")
    plans: Mapped[list["ResearchPlanRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="ResearchPlanRecord.plan_version",
    )
    events: Mapped[list["ToolExecutionEventRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="ToolExecutionEventRecord.sequence_number",
    )
    sources: Mapped[list["ResearchSourceRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="ResearchSourceRecord.final_score.desc()",
    )
    evidence_items: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
    )
    claims: Mapped[list["ResearchClaimRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
    )
    conflicts: Mapped[list["ResearchConflictRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
    )
    reports: Mapped[list["ResearchReportRecord"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
    )


class ResearchPlanRecord(Base):
    """Persisted validated plan linked to a ResearchExecution."""

    __tablename__ = "research_plans"
    __table_args__ = (
        UniqueConstraint("execution_id", "plan_version", name="uq_research_plans_exec_version"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)

    execution: Mapped[ResearchExecution] = relationship(back_populates="plans")
    tasks: Mapped[list["ResearchTaskRecord"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
    )


class ResearchTaskRecord(Base):
    """Persisted individual task belonging to a validated ResearchPlanRecord."""

    __tablename__ = "research_tasks"
    __table_args__ = (
        UniqueConstraint("plan_id", "task_id", name="uq_research_tasks_plan_task_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    assigned_tool: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dependencies: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    input_parameters: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict
    )
    expected_output: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    plan: Mapped[ResearchPlanRecord] = relationship(back_populates="tasks")


class ToolExecutionEventRecord(Base):
    """Ordered, redacted audit event trail for an execution and its tasks/tools."""

    __tablename__ = "tool_execution_events"
    __table_args__ = (
        UniqueConstraint(
            "execution_id",
            "sequence_number",
            name="uq_tool_execution_events_exec_seq",
        ),
        Index("ix_tool_execution_events_exec_created", "execution_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    tool_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    input_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    output_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, index=True
    )

    execution: Mapped[ResearchExecution] = relationship(back_populates="events")


class ResearchSourceRecord(Base):
    """Persisted search/extracted source record scoped per ResearchExecution."""

    __tablename__ = "research_sources"
    __table_args__ = (
        UniqueConstraint(
            "execution_id",
            "canonical_url_hash",
            name="uq_research_sources_exec_url_hash",
        ),
        Index("ix_research_sources_exec_final_score", "execution_id", "final_score"),
        Index("ix_research_sources_exec_domain", "execution_id", "domain"),
        Index("ix_research_sources_exec_status", "execution_id", "extraction_status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    meta_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    extracted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    freshness_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    diversity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    final_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    extraction_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NOT_EXTRACTED", index=True
    )
    extraction_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    discovered_by_queries: Mapped[list[str]] = mapped_column(
        JSONBType, nullable=False, default=list
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    execution: Mapped[ResearchExecution] = relationship(back_populates="sources")


class EvidenceRecord(Base):
    """Verified evidence excerpt anchored strictly to a persisted ResearchSourceRecord."""

    __tablename__ = "evidence_records"
    __table_args__ = (
        UniqueConstraint("execution_id", "quote_hash", name="uq_evidence_records_exec_quote_hash"),
        Index("ix_evidence_records_exec_source", "execution_id", "source_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_title: Mapped[str] = mapped_column(String(500), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False)
    supporting_text: Mapped[str] = mapped_column(Text, nullable=False)
    exact_quote: Mapped[str] = mapped_column(Text, nullable=False)
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_hint: Mapped[str | None] = mapped_column(String(200), nullable=True)
    evidence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    extracted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    limitations: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    execution: Mapped[ResearchExecution] = relationship(back_populates="evidence_items")


class ResearchClaimRecord(Base):
    """Structured claim extracted for a ResearchExecution."""

    __tablename__ = "research_claims"
    __table_args__ = (
        UniqueConstraint("execution_id", "claim_hash", name="uq_research_claims_exec_claim_hash"),
        Index("ix_research_claims_exec_status", "execution_id", "support_status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    claim_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_category: Mapped[str] = mapped_column(String(32), nullable=False)
    importance: Mapped[str] = mapped_column(String(16), nullable=False)
    support_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence_label: Mapped[str] = mapped_column(String(16), nullable=False)
    conflict_status: Mapped[str] = mapped_column(String(32), nullable=False, default="NONE")
    limitations: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    execution: Mapped[ResearchExecution] = relationship(back_populates="claims")


class ClaimEvidenceRecord(Base):
    """Typed link joining ResearchClaimRecord and EvidenceRecord inside one execution."""

    __tablename__ = "claim_evidence"
    __table_args__ = (
        UniqueConstraint("claim_id", "evidence_id", name="uq_claim_evidence_claim_ev"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_claims.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evidence_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("evidence_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stance: Mapped[str] = mapped_column(String(32), nullable=False)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rationale_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)


class ResearchConflictRecord(Base):
    """Preserved cross-source contradiction or contextual divergence record."""

    __tablename__ = "research_conflicts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim_ids: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    side_a_evidence_ids: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    side_b_evidence_ids: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    conflict_category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    execution: Mapped[ResearchExecution] = relationship(back_populates="conflicts")


class ResearchReportRecord(Base):
    """Persisted ResearchReport enforcing idempotency (at most one active report per execution)."""

    __tablename__ = "research_reports"
    __table_args__ = (
        UniqueConstraint("execution_id", name="uq_research_reports_execution_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    research_goal: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    validation_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    repair_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evidence_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    report_json: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False)
    markdown_content: Mapped[str] = mapped_column(Text, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    execution: Mapped[ResearchExecution] = relationship(back_populates="reports")
    citations: Mapped[list["ReportCitationRecord"]] = relationship(
        back_populates="report",
        cascade="all, delete-orphan",
    )


class ReportCitationRecord(Base):
    """Citation validation diagnostic & source audit link for a ResearchReportRecord."""

    __tablename__ = "report_citations"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    report_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    execution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_sources.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    evidence_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("evidence_records.id", ondelete="CASCADE"),
        nullable=True,
    )
    claim_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_claims.id", ondelete="CASCADE"),
        nullable=True,
    )
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    citation_key: Mapped[str] = mapped_column(String(128), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)

    report: Mapped[ResearchReportRecord] = relationship(back_populates="citations")


class IdempotencyRecord(Base):
    """Database-backed idempotency ledger preventing duplicate research/report requests."""

    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "scope_key",
            "operation",
            "idempotency_key",
            name="uq_idempotency_scope_op_key",
        ),
        Index("ix_idempotency_records_expires", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="IN_PROGRESS", index=True)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body_json: Mapped[dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, onupdate=_utcnow
    )
