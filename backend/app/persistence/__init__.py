"""Persistence package providing engine, ORM models, repositories, and event store."""

from app.persistence.database import Base, DatabaseManager, create_db_engine
from app.persistence.event_service import ExecutionEventService
from app.persistence.idempotency import (
    IdempotencyBeginResult,
    IdempotencyConflictError,
    IdempotencyInProgressError,
    IdempotencyService,
    compute_request_hash,
    derive_scope_key,
    validate_idempotency_key,
)
from app.persistence.models import (
    ClaimEvidenceRecord,
    EvidenceRecord,
    IdempotencyRecord,
    ReportCitationRecord,
    ResearchClaimRecord,
    ResearchConflictRecord,
    ResearchExecution,
    ResearchPlanRecord,
    ResearchReportRecord,
    ResearchSession,
    ResearchSourceRecord,
    ResearchTaskRecord,
    ToolExecutionEventRecord,
)
from app.persistence.repositories import (
    ResearchRepository,
    SqlAlchemyExecutionStore,
    hash_canonical_url,
    hash_owner_token,
)

__all__ = [
    "Base",
    "ClaimEvidenceRecord",
    "DatabaseManager",
    "EvidenceRecord",
    "ExecutionEventService",
    "IdempotencyBeginResult",
    "IdempotencyConflictError",
    "IdempotencyInProgressError",
    "IdempotencyRecord",
    "IdempotencyService",
    "ReportCitationRecord",
    "ResearchClaimRecord",
    "ResearchConflictRecord",
    "ResearchExecution",
    "ResearchPlanRecord",
    "ResearchReportRecord",
    "ResearchRepository",
    "ResearchSession",
    "ResearchSourceRecord",
    "ResearchTaskRecord",
    "SqlAlchemyExecutionStore",
    "ToolExecutionEventRecord",
    "compute_request_hash",
    "create_db_engine",
    "derive_scope_key",
    "hash_canonical_url",
    "hash_owner_token",
    "validate_idempotency_key",
]
