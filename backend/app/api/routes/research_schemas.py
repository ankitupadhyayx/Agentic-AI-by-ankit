"""Pydantic v2 API request and response schemas for Phase 3 Research endpoints."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.gateway.schemas import ErrorDetail
from app.orchestration.schemas import ExecutionStatus


class ResearchExecutionStartResponse(BaseModel):
    """Accepted response returned immediately by POST /api/v1/research."""

    success: bool = True
    request_id: str
    execution_id: UUID
    session_id: UUID
    status: ExecutionStatus
    objective: str
    created_at: datetime
    error: ErrorDetail | None = None


class ExecutionProgressSummary(BaseModel):
    """Aggregated task progress metrics for an execution."""

    total_tasks: int = 0
    completed_tasks: int = 0
    failed_tasks: int = 0
    blocked_tasks: int = 0
    running_tasks: int = 0
    pending_tasks: int = 0
    cancelled_tasks: int = 0
    completion_percentage: float = 0.0


class ResearchExecutionStatusResponse(BaseModel):
    """Execution status, progress, and safe error summary."""

    success: bool = True
    request_id: str
    execution_id: UUID
    session_id: UUID
    status: ExecutionStatus
    objective: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    progress_summary: ExecutionProgressSummary
    task_counts_by_status: dict[str, int]
    current_stage: str | None = None
    recovery_attempts: int = 0
    cancellation_requested: bool = False
    duration_seconds: float | None = None
    error_code: str | None = None
    error_summary: str | None = None
    error: ErrorDetail | None = None


class PlannedTaskItem(BaseModel):
    """Sanitized public view of a planned and executed ResearchTask."""

    task_id: str
    title: str
    description: str
    task_type: str
    assigned_tool: str | None = None
    dependencies: list[str]
    expected_output: str
    status: str
    attempt_count: int
    result_json: dict[str, Any] | None = None
    error_code: str | None = None
    error_summary: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ResearchPlanResponse(BaseModel):
    """Validated research plan and task dependency response."""

    success: bool = True
    request_id: str
    plan_id: UUID
    execution_id: UUID
    objective: str
    summary: str | None = None
    execution_strategy: str | None = None
    estimated_complexity: str | None = None
    validation_status: str
    plan_version: int
    created_at: datetime
    tasks: list[PlannedTaskItem]
    error: ErrorDetail | None = None


class ExecutionEventItem(BaseModel):
    """Public representation of a persisted ToolExecutionEvent."""

    event_id: UUID
    sequence_number: int
    timestamp: datetime
    event_type: str
    task_id: str | None = None
    tool_name: str | None = None
    status: str
    input_summary: str | None = None
    output_summary: str | None = None
    duration_ms: float | None = None
    error_code: str | None = None


class PaginationMeta(BaseModel):
    """Offset pagination metadata."""

    total: int
    limit: int
    offset: int
    has_more: bool


class ResearchEventsResponse(BaseModel):
    """Paginated execution events response."""

    success: bool = True
    request_id: str
    execution_id: UUID
    events: list[ExecutionEventItem]
    pagination: PaginationMeta
    error: ErrorDetail | None = None


class CancelExecutionRequest(BaseModel):
    """Optional cancellation reason payload."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class CancelExecutionResponse(BaseModel):
    """Response confirming cooperative cancellation request."""

    success: bool = True
    request_id: str
    execution_id: UUID
    status: ExecutionStatus
    cancellation_requested: bool
    already_terminal: bool
    message: str
    error: ErrorDetail | None = None


class ResearchHistoryItem(BaseModel):
    """Summary entry returned in paginated research execution history."""

    execution_id: UUID
    session_id: UUID
    objective: str
    status: ExecutionStatus
    current_stage: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_seconds: float | None = None
    source_count: int = 0
    evidence_count: int = 0
    has_report: bool = False
    report_id: UUID | None = None
    recovery_attempts: int = 0
    error_code: str | None = None


class ResearchHistorySummary(BaseModel):
    """Scoped aggregate execution status counters across caller history."""

    total: int = 0
    completed: int = 0
    partial: int = 0
    failed: int = 0
    cancelled: int = 0
    active: int = 0


class ResearchHistoryResponse(BaseModel):
    """Paginated caller-scoped execution history response."""

    success: bool = True
    request_id: str
    executions: list[ResearchHistoryItem] = Field(default_factory=list)
    summary: ResearchHistorySummary = Field(default_factory=ResearchHistorySummary)
    pagination: PaginationMeta
    error: ErrorDetail | None = None
