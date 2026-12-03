"""Centralized domain and HTTP-mapped application exception hierarchy."""

from typing import Any


class AppError(Exception):
    """Base exception mapped to structured error responses without leaking internals."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = headers


class InputValidationError(AppError):
    """Raised when user input fails structural or character validation rules."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "invalid_input",
        details: dict[str, Any] | None = None,
    ) -> None:
        merged_details = {"reason": reason}
        if details:
            merged_details.update(details)
        super().__init__(
            code="INPUT_VALIDATION_ERROR",
            message=message,
            status_code=422,
            details=merged_details,
        )


class RateLimitExceededError(AppError):
    """Raised when a client exceeds configured gateway request limits."""

    def __init__(
        self,
        *,
        limit: int,
        window_seconds: int,
        retry_after_seconds: int,
    ) -> None:
        retry_after = max(1, retry_after_seconds)
        super().__init__(
            code="RATE_LIMIT_EXCEEDED",
            message=(
                f"Rate limit exceeded ({limit} requests per {window_seconds}s). "
                "Please retry later."
            ),
            status_code=429,
            details={
                "limit": limit,
                "window_seconds": window_seconds,
                "retry_after_seconds": retry_after,
            },
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )


class ConfigurationError(AppError):
    """Raised when required runtime configuration is invalid or missing."""

    def __init__(self, message: str) -> None:
        super().__init__(
            code="CONFIGURATION_ERROR",
            message=message,
            status_code=500,
        )
