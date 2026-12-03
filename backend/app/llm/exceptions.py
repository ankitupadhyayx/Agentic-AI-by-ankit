"""Typed LLM provider exceptions mapped cleanly to HTTP and fallback behavior."""

from app.core.exceptions import AppError


class LLMProviderError(AppError):
    """Base error raised by LLM provider adapters without exposing credentials."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        code: str = "LLM_PROVIDER_ERROR",
        status_code: int = 503,
        retryable: bool = False,
        details: dict | None = None,
    ) -> None:
        merged_details = {"provider": provider, "retryable": retryable}
        if details:
            merged_details.update(details)
        super().__init__(
            code=code,
            message=message,
            status_code=status_code,
            details=merged_details,
        )
        self.provider = provider
        self.retryable = retryable


class LLMConfigurationError(LLMProviderError):
    """Raised when required provider credentials or model settings are missing."""

    def __init__(self, message: str, *, provider: str = "gemini") -> None:
        super().__init__(
            message,
            provider=provider,
            code="LLM_CONFIGURATION_ERROR",
            status_code=503,
            retryable=False,
        )


class LLMAuthenticationError(LLMProviderError):
    """Raised on invalid API keys or unauthorized provider access (non-retryable)."""

    def __init__(
        self,
        message: str = "LLM provider authentication failed.",
        *,
        provider: str = "gemini",
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="LLM_AUTHENTICATION_ERROR",
            status_code=503,
            retryable=False,
        )


class LLMRateLimitError(LLMProviderError):
    """Raised when the upstream LLM provider returns HTTP 429 / quota exhaustion."""

    def __init__(
        self,
        message: str = "LLM provider rate limit exceeded.",
        *,
        provider: str = "gemini",
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="LLM_RATE_LIMIT_EXCEEDED",
            status_code=503,
            retryable=True,
        )


class LLMTimeoutError(LLMProviderError):
    """Raised when an LLM request exceeds its configured timeout budget."""

    def __init__(
        self,
        message: str = "LLM provider request timed out.",
        *,
        provider: str = "gemini",
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="LLM_TIMEOUT",
            status_code=503,
            retryable=True,
        )


class LLMUnavailableError(LLMProviderError):
    """Raised on transient network errors or 5xx upstream outages."""

    def __init__(
        self,
        message: str = "LLM provider is temporarily unavailable.",
        *,
        provider: str = "gemini",
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="LLM_PROVIDER_UNAVAILABLE",
            status_code=503,
            retryable=True,
        )


class LLMResponseValidationError(LLMProviderError):
    """Raised when an LLM returns empty, blocked, or invalid structured output."""

    def __init__(
        self,
        message: str = "LLM returned an invalid or unusable structured response.",
        *,
        provider: str = "gemini",
        details: dict | None = None,
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="LLM_INVALID_RESPONSE",
            status_code=502,
            retryable=False,
            details=details,
        )
