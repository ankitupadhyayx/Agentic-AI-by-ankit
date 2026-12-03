"""Typed orchestration, lifecycle, ownership, and budget exceptions."""

from typing import Any

from app.core.exceptions import AppError


class OrchestrationError(AppError):
    """Base error for research orchestration lifecycle failures."""


class InvalidStateTransitionError(OrchestrationError):
    """Raised when attempting an illegal execution or task state transition."""

    def __init__(self, entity: str, current_state: str, target_state: str) -> None:
        super().__init__(
            code="INVALID_STATE_TRANSITION",
            message=f"Illegal {entity} transition from '{current_state}' to '{target_state}'.",
            status_code=409,
            details={
                "entity": entity,
                "current_state": current_state,
                "target_state": target_state,
            },
        )


class ExecutionBudgetExceededError(OrchestrationError):
    """Raised when an execution exceeds configured tool-call or task budgets."""

    def __init__(self, message: str, *, code: str = "EXECUTION_BUDGET_EXCEEDED") -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=429,
        )


class ExecutionTimeoutError(OrchestrationError):
    """Raised when an overall execution exceeds its max duration budget."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(
            code="EXECUTION_TIMEOUT",
            message=f"Research execution exceeded overall duration limit of {timeout_seconds}s.",
            status_code=504,
            details={"timeout_seconds": timeout_seconds},
        )


class ExecutionNotFoundError(OrchestrationError):
    """Raised when a requested execution ID does not exist."""

    def __init__(self, execution_id: str) -> None:
        super().__init__(
            code="EXECUTION_NOT_FOUND",
            message=f"Research execution '{execution_id}' was not found.",
            status_code=404,
        )


class PlanNotFoundError(OrchestrationError):
    """Raised when a plan has not yet been generated for an execution."""

    def __init__(self, execution_id: str) -> None:
        super().__init__(
            code="PLAN_NOT_FOUND",
            message=f"No validated plan is currently available for execution '{execution_id}'.",
            status_code=404,
        )


class SourceNotFoundError(OrchestrationError):
    """Raised when a requested research source does not exist for an execution."""

    def __init__(self, execution_id: str, source_id: str) -> None:
        super().__init__(
            code="SOURCE_NOT_FOUND",
            message=f"Research source '{source_id}' was not found for execution '{execution_id}'.",
            status_code=404,
        )


class ExecutionAccessDeniedError(OrchestrationError):
    """Raised when session/ownership verification rejects access to an execution."""

    def __init__(self) -> None:
        super().__init__(
            code="EXECUTION_ACCESS_DENIED",
            message="Access denied for the requested research execution.",
            status_code=403,
        )


class ResearchEligibilityError(OrchestrationError):
    """Raised when a request fails gateway validation or is not eligible for research."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="RESEARCH_NOT_ELIGIBLE",
            message=message,
            status_code=422,
            details=details,
        )
