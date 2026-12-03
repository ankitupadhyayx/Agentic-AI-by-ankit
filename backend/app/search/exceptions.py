"""Typed search provider and retrieval exceptions."""

from app.core.exceptions import AppError


class SearchError(AppError):
    """Base error raised by search providers and search services."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "search",
        code: str = "SEARCH_ERROR",
        status_code: int = 502,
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


class SearchConfigurationError(SearchError):
    """Raised when a search provider is disabled or missing credentials."""

    def __init__(self, message: str, *, provider: str = "tavily") -> None:
        super().__init__(
            message,
            provider=provider,
            code="SEARCH_CONFIGURATION_ERROR",
            status_code=503,
            retryable=False,
        )


class SearchAuthenticationError(SearchError):
    """Raised when search provider rejects credentials (401/403, non-retryable)."""

    def __init__(self, *, provider: str = "tavily") -> None:
        super().__init__(
            "Search provider authentication failed.",
            provider=provider,
            code="SEARCH_AUTHENTICATION_ERROR",
            status_code=503,
            retryable=False,
        )


class SearchRateLimitError(SearchError):
    """Raised when search provider returns HTTP 429 rate limit."""

    def __init__(self, *, provider: str = "tavily") -> None:
        super().__init__(
            "Search provider rate limit exceeded.",
            provider=provider,
            code="SEARCH_RATE_LIMIT_EXCEEDED",
            status_code=503,
            retryable=True,
        )


class SearchTimeoutError(SearchError):
    """Raised when search request times out."""

    def __init__(self, *, provider: str = "tavily", timeout_seconds: float | None = None) -> None:
        super().__init__(
            "Search provider request timed out.",
            provider=provider,
            code="SEARCH_TIMEOUT",
            status_code=504,
            retryable=True,
            details={"timeout_seconds": timeout_seconds} if timeout_seconds else None,
        )


class SearchUnavailableError(SearchError):
    """Raised on transient upstream 5xx or network connection failures."""

    def __init__(
        self,
        message: str = "Search provider is temporarily unavailable.",
        *,
        provider: str = "tavily",
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="SEARCH_PROVIDER_UNAVAILABLE",
            status_code=503,
            retryable=True,
        )


class SearchResponseValidationError(SearchError):
    """Raised when search provider returns malformed or unexpected JSON payloads."""

    def __init__(
        self,
        message: str = "Search provider returned a malformed response.",
        *,
        provider: str = "tavily",
    ) -> None:
        super().__init__(
            message,
            provider=provider,
            code="SEARCH_INVALID_RESPONSE",
            status_code=502,
            retryable=False,
        )


class InvalidURLError(SearchError):
    """Raised when a URL fails canonicalization or syntax validation."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            provider="normalizer",
            code="INVALID_URL",
            status_code=422,
            retryable=False,
        )


class AllSearchQueriesFailedError(SearchError):
    """Raised when every search query in a multi-query execution fails."""

    def __init__(self, message: str = "All search queries failed.", *, provider: str = "search") -> None:
        super().__init__(
            message,
            provider=provider,
            code="ALL_SEARCH_QUERIES_FAILED",
            status_code=503,
            retryable=False,
        )
