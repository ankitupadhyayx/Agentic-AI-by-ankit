"""Deterministic orchestration budgets, retry policy, and failure policy."""

import asyncio
from enum import Enum

from pydantic import BaseModel, Field

from app.orchestration.exceptions import ExecutionBudgetExceededError
from app.planning.schemas import TaskStatus


class DependencyFailurePolicy(str, Enum):
    """Determines how dependent tasks react when an upstream dependency fails."""

    BLOCK_DEPENDENTS = "BLOCK_DEPENDENTS"
    SKIP_DEPENDENTS = "SKIP_DEPENDENTS"


class OrchestrationLimits(BaseModel):
    """Configurable Python-enforced execution limits."""

    max_tasks_per_plan: int = Field(default=10, ge=1)
    max_parallel_tasks: int = Field(default=3, ge=1)
    max_task_timeout_seconds: float = Field(default=60.0, gt=0.0)
    max_execution_duration_seconds: float = Field(default=300.0, gt=0.0)
    max_task_retries: int = Field(default=1, ge=0)
    task_retry_backoff_seconds: float = Field(default=0.25, ge=0.0)
    max_total_tool_calls: int = Field(default=15, ge=1)


class ToolBudgetTracker:
    """Async-safe budget tracker enforcing max_total_tool_calls across concurrent tasks."""

    def __init__(
        self, max_total_tool_calls: int, *, initial_calls_used: int = 0
    ) -> None:
        self._max_total_tool_calls = max_total_tool_calls
        self._calls_used = max(0, initial_calls_used)
        self._lock = asyncio.Lock()

    @property
    def calls_used(self) -> int:
        return self._calls_used

    async def reserve_call(self, tool_name: str) -> int:
        """Reserve one tool invocation slot or raise ExecutionBudgetExceededError."""
        async with self._lock:
            if self._calls_used >= self._max_total_tool_calls:
                raise ExecutionBudgetExceededError(
                    f"Maximum total tool call budget ({self._max_total_tool_calls}) exceeded "
                    f"while attempting to run '{tool_name}'."
                )
            self._calls_used += 1
            return self._calls_used


def downstream_status_for_failed_dependency(policy: DependencyFailurePolicy) -> TaskStatus:
    """Map dependency failure policy to resulting terminal status for blocked tasks."""
    if policy == DependencyFailurePolicy.SKIP_DEPENDENTS:
        return TaskStatus.SKIPPED
    return TaskStatus.BLOCKED
