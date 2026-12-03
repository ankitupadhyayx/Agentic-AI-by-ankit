"""Typed exceptions for research planning and plan validation."""

from app.core.exceptions import AppError


class PlanningError(AppError):
    """Base error raised when research planning fails."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PLANNING_ERROR",
        status_code: int = 502,
        details: dict | None = None,
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=status_code,
            details=details,
        )


class PlanValidationError(PlanningError):
    """Raised when a generated or submitted ResearchPlan violates structural or policy rules."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PLAN_VALIDATION_ERROR",
        violations: list[str] | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=422,
            details={"violations": violations} if violations else None,
        )
        self.violations = violations or [message]


class PlanCycleError(PlanValidationError):
    """Raised when the task dependency graph contains a cycle."""

    def __init__(self, cyclic_task_ids: list[str]) -> None:
        super().__init__(
            f"Task dependency graph contains a cycle involving: {', '.join(cyclic_task_ids)}.",
            code="PLAN_CYCLE_DETECTED",
            violations=[f"Cycle detected involving tasks: {cyclic_task_ids}"],
        )
        self.cyclic_task_ids = cyclic_task_ids
