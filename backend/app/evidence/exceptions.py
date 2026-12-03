"""Typed exceptions for evidence intelligence, citation validation, and reporting."""

from typing import Any

from app.core.exceptions import AppError


class EvidenceError(AppError):
    """Base error for Phase 5 evidence, claim, conflict, and report operations."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "EVIDENCE_ERROR",
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=status_code,
            details=details,
        )


class EvidenceNotFoundError(EvidenceError):
    """Raised when a requested evidence item does not exist for an execution."""

    def __init__(self, execution_id: str, evidence_id: str) -> None:
        super().__init__(
            f"Evidence '{evidence_id}' was not found for execution '{execution_id}'.",
            code="EVIDENCE_NOT_FOUND",
            status_code=404,
        )


class ReportNotFoundError(EvidenceError):
    """Raised when a requested research report does not exist."""

    def __init__(self, identifier: str) -> None:
        super().__init__(
            f"Research report for '{identifier}' was not found.",
            code="REPORT_NOT_FOUND",
            status_code=404,
        )


class ReportValidationError(EvidenceError):
    """Raised when report citation integrity validation fails beyond bounded repair."""

    def __init__(
        self,
        message: str,
        *,
        validation_errors: list[str] | None = None,
    ) -> None:
        super().__init__(
            message,
            code="REPORT_VALIDATION_FAILED",
            status_code=422,
            details={"validation_errors": validation_errors or []},
        )
        self.validation_errors = validation_errors or []


class EvidenceProcessingError(EvidenceError):
    """Raised when a downstream LLM or processing failure prevents stage completion."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "EVIDENCE_PROCESSING_FAILED",
        status_code: int = 502,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status_code,
            details=details,
        )
