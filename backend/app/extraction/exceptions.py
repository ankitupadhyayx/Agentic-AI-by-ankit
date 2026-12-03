"""Typed SSRF, DNS, redirect, limit, and extraction exceptions."""

from app.core.exceptions import AppError


class ExtractionError(AppError):
    """Base error for secure web content extraction."""

    def __init__(
        self,
        message: str,
        *,
        url: str = "",
        code: str = "EXTRACTION_ERROR",
        status_code: int = 502,
        retryable: bool = False,
        details: dict | None = None,
    ) -> None:
        merged_details = {"retryable": retryable}
        if details:
            merged_details.update(details)
        super().__init__(
            code=code,
            message=message,
            status_code=status_code,
            details=merged_details,
        )
        self.url = url
        self.retryable = retryable


class UnsafeURLError(ExtractionError):
    """Raised when a URL or resolved IP violates SSRF security boundaries."""

    def __init__(self, message: str, *, url: str = "", code: str = "UNSAFE_URL_BLOCKED") -> None:
        super().__init__(
            message,
            url=url,
            code=code,
            status_code=422,
            retryable=False,
        )


class RedirectBlockedError(UnsafeURLError):
    """Raised when an HTTP redirect violates scheme, loop, count, or SSRF policy."""

    def __init__(self, message: str, *, url: str = "") -> None:
        super().__init__(message, url=url, code="UNSAFE_REDIRECT_BLOCKED")


class DNSResolutionError(ExtractionError):
    """Raised when hostname DNS lookup fails or yields no addresses."""

    def __init__(self, message: str, *, url: str = "") -> None:
        super().__init__(
            message,
            url=url,
            code="DNS_RESOLUTION_FAILED",
            status_code=502,
            retryable=False,
        )


class UnsupportedContentTypeError(ExtractionError):
    """Raised when a fetched resource has a disallowed Content-Type."""

    def __init__(self, content_type: str, *, url: str = "") -> None:
        super().__init__(
            f"Unsupported content type '{content_type}'.",
            url=url,
            code="UNSUPPORTED_CONTENT_TYPE",
            status_code=415,
            retryable=False,
            details={"content_type": content_type},
        )


class ResponseTooLargeError(ExtractionError):
    """Raised when wire or decompressed payload exceeds configured safety caps."""

    def __init__(self, message: str, *, url: str = "") -> None:
        super().__init__(
            message,
            url=url,
            code="RESPONSE_TOO_LARGE",
            status_code=413,
            retryable=False,
        )


class ExtractionTimeoutError(ExtractionError):
    """Raised when HTTP connect/read/total extraction exceeds timeout."""

    def __init__(self, timeout_seconds: float, *, url: str = "") -> None:
        super().__init__(
            f"Content extraction timed out after {timeout_seconds}s.",
            url=url,
            code="EXTRACTION_TIMEOUT",
            status_code=504,
            retryable=True,
            details={"timeout_seconds": timeout_seconds},
        )


class ExtractionFetchError(ExtractionError):
    """Raised on TLS failures, upstream 4xx/5xx HTTP errors, or empty content."""

    def __init__(
        self,
        message: str,
        *,
        url: str = "",
        code: str = "EXTRACTION_FETCH_FAILED",
        retryable: bool = False,
    ) -> None:
        super().__init__(
            message,
            url=url,
            code=code,
            status_code=502,
            retryable=retryable,
        )
