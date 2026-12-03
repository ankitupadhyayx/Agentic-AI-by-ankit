"""Strict Pydantic v2 schemas for research plans, tasks, and Gemini planner outputs."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskType(str, Enum):
    """Supported deterministic task types within a ResearchPlan."""

    WEB_SEARCH = "WEB_SEARCH"
    CONTENT_EXTRACTION = "CONTENT_EXTRACTION"
    CALCULATION = "CALCULATION"
    ANALYSIS = "ANALYSIS"
    SYNTHESIS = "SYNTHESIS"
    VERIFICATION = "VERIFICATION"


class TaskStatus(str, Enum):
    """Lifecycle states of an individual ResearchTask."""

    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class ExecutionStrategy(str, Enum):
    """High-level orchestration strategy proposed for a plan."""

    SEQUENTIAL = "SEQUENTIAL"
    DAG_PARALLEL = "DAG_PARALLEL"


class ComplexityLevel(str, Enum):
    """Estimated execution complexity tier."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ToolParameterEntry(BaseModel):
    """Key-value entry avoiding empty OBJECT schema issues in Gemini structured output."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    value: str | int | float | bool


class LLMResearchTaskPayload(BaseModel):
    """Untrusted task structure produced directly by Gemini structured output."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(..., min_length=2, max_length=160)
    description: str = Field(..., min_length=2, max_length=1000)
    task_type: TaskType
    assigned_tool: str | None = Field(default=None, max_length=64)
    dependencies: list[str] = Field(default_factory=list, max_length=20)
    input_parameters: list[ToolParameterEntry] = Field(default_factory=list, max_length=20)
    expected_output: str = Field(..., min_length=2, max_length=500)
    priority: int = Field(default=1, ge=1, le=10)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    max_retries: int = Field(default=1, ge=0, le=5)

    @field_validator("assigned_tool")
    @classmethod
    def normalize_tool(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("input_parameters", mode="before")
    @classmethod
    def accept_dict_or_entries(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return [{"key": str(k), "value": v} for k, v in value.items()]
        return value


class LLMResearchPlanPayload(BaseModel):
    """Untrusted research plan payload validated immediately after Gemini responds."""

    model_config = ConfigDict(extra="forbid")

    objective: str = Field(..., min_length=2, max_length=2000)
    summary: str = Field(..., min_length=2, max_length=1000)
    tasks: list[LLMResearchTaskPayload] = Field(..., min_length=1, max_length=25)
    execution_strategy: ExecutionStrategy = ExecutionStrategy.DAG_PARALLEL
    estimated_complexity: ComplexityLevel = ComplexityLevel.MEDIUM


class ResearchTask(BaseModel):
    """Validated domain representation of a single planned research task."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(..., min_length=2, max_length=160)
    description: str = Field(..., min_length=2, max_length=1000)
    task_type: TaskType
    assigned_tool: str | None = Field(default=None, max_length=64)
    dependencies: list[str] = Field(default_factory=list, max_length=20)
    input_parameters: dict[str, Any] = Field(default_factory=dict)
    expected_output: str = Field(..., min_length=2, max_length=500)
    priority: int = Field(default=1, ge=1, le=10)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    max_retries: int = Field(default=1, ge=0, le=5)
    status: TaskStatus = TaskStatus.PENDING


class ResearchPlan(BaseModel):
    """Authoritative Python-validated research plan ready for DAG orchestration."""

    model_config = ConfigDict(extra="forbid")

    plan_id: UUID = Field(default_factory=uuid4)
    objective: str = Field(..., min_length=2, max_length=2000)
    summary: str = Field(..., min_length=2, max_length=1000)
    tasks: list[ResearchTask] = Field(..., min_length=1, max_length=50)
    execution_strategy: ExecutionStrategy = ExecutionStrategy.DAG_PARALLEL
    estimated_complexity: ComplexityLevel = ComplexityLevel.MEDIUM
    estimated_task_count: int = Field(..., ge=1, le=50)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    planning_metadata: dict[str, Any] = Field(default_factory=dict)
