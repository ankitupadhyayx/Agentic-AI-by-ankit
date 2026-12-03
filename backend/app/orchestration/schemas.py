"""Domain schemas, enums, and persistence port protocols for orchestration."""

from datetime import datetime
from enum import Enum
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from app.planning.schemas import ResearchPlan, TaskStatus


class ExecutionStatus(str, Enum):
    """Top-level lifecycle states of a ResearchExecution."""

    PENDING = "PENDING"
    PLANNING = "PLANNING"
    RUNNING = "RUNNING"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ExecutionEventType(str, Enum):
    """Persisted execution audit event types."""

    EXECUTION_CREATED = "EXECUTION_CREATED"
    PLANNING_STARTED = "PLANNING_STARTED"
    PLANNING_COMPLETED = "PLANNING_COMPLETED"
    PLAN_VALIDATED = "PLAN_VALIDATED"
    PLAN_REJECTED = "PLAN_REJECTED"
    TASK_READY = "TASK_READY"
    TASK_STARTED = "TASK_STARTED"
    TOOL_STARTED = "TOOL_STARTED"
    TOOL_COMPLETED = "TOOL_COMPLETED"
    TOOL_FAILED = "TOOL_FAILED"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_BLOCKED = "TASK_BLOCKED"
    SOURCES_DISCOVERED = "SOURCES_DISCOVERED"
    CONTENT_EXTRACTED = "CONTENT_EXTRACTED"
    EVIDENCE_COLLECTED = "EVIDENCE_COLLECTED"
    CLAIMS_EXTRACTED = "CLAIMS_EXTRACTED"
    CITATIONS_VALIDATED = "CITATIONS_VALIDATED"
    CONFLICTS_DETECTED = "CONFLICTS_DETECTED"
    REPORT_GENERATED = "REPORT_GENERATED"
    REPORT_VALIDATION_FAILED = "REPORT_VALIDATION_FAILED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_PARTIAL = "EXECUTION_PARTIAL"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    EXECUTION_CANCEL_REQUESTED = "EXECUTION_CANCEL_REQUESTED"
    EXECUTION_CANCELLED = "EXECUTION_CANCELLED"
    EXECUTION_CHECKPOINTED = "EXECUTION_CHECKPOINTED"
    EXECUTION_RECOVERED = "EXECUTION_RECOVERED"


class TaskOutcome(BaseModel):
    """Final recorded state and output of an orchestrated ResearchTask."""

    task_id: str
    status: TaskStatus
    attempt_count: int = Field(default=0, ge=0)
    result: dict[str, Any] | None = None
    error_code: str | None = None
    error_summary: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ExecutionRunResult(BaseModel):
    """Summary returned at the end of an orchestrated execution run."""

    execution_id: UUID
    final_status: ExecutionStatus
    task_outcomes: dict[str, TaskOutcome] = Field(default_factory=dict)
    tool_calls_used: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_summary: str | None = None


class ExecutionPersistencePort(Protocol):
    """Port abstracting DB persistence away from orchestration core logic."""

    async def transition_execution_status(
        self,
        execution_id: UUID,
        *,
        expected_from: ExecutionStatus,
        to_status: ExecutionStatus,
        error_code: str | None = None,
        error_summary: str | None = None,
        execution_metadata_patch: dict[str, Any] | None = None,
    ) -> None: ...

    async def save_validated_plan(
        self,
        execution_id: UUID,
        plan: ResearchPlan,
        *,
        validation_status: str = "VALIDATED",
    ) -> None: ...

    async def update_task_state(
        self,
        plan_id: UUID,
        task_id: str,
        *,
        status: TaskStatus,
        attempt_count: int | None = None,
        result_json: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_summary: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None: ...

    async def record_event(
        self,
        execution_id: UUID,
        *,
        event_type: ExecutionEventType,
        status: str,
        task_id: str | None = None,
        tool_name: str | None = None,
        input_summary: str | None = None,
        output_summary: str | None = None,
        duration_ms: float | None = None,
        error_code: str | None = None,
    ) -> None: ...

    async def get_top_source_urls(
        self,
        execution_id: UUID,
        *,
        limit: int = 5,
    ) -> list[str]: ...

    async def persist_search_sources(
        self,
        execution_id: UUID,
        sources: list[dict[str, Any]],
    ) -> int: ...

    async def persist_extraction_results(
        self,
        execution_id: UUID,
        items: list[dict[str, Any]],
    ) -> int: ...

    async def has_execution_sources(self, execution_id: UUID) -> bool: ...

    async def claim_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        execution_deadline_at: datetime | None = None,
        force_if_expired: bool = True,
    ) -> bool: ...

    async def update_execution_heartbeat(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        current_stage: str | None = None,
        current_task_id: str | None = None,
        clear_current_task: bool = False,
    ) -> bool: ...

    async def release_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str | None = None,
    ) -> None: ...

    async def record_execution_checkpoint(
        self,
        execution_id: UUID,
        *,
        stage: str,
        checkpoint_data: dict[str, Any],
        current_task_id: str | None = None,
        record_event: bool = False,
        summary: str | None = None,
    ) -> None: ...

    async def is_cancellation_requested(self, execution_id: UUID) -> bool: ...

    async def get_execution_with_plan_for_resume(
        self,
        execution_id: UUID,
    ) -> tuple[Any, ResearchPlan | None, dict[str, Any]]: ...
