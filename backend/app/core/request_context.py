"""Async-safe request context storage for request ID propagation."""

from contextvars import ContextVar, Token
import re
from uuid import uuid4

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def sanitize_or_create_request_id(raw_request_id: str | None) -> str:
    """Validate incoming request ID against safe characters or generate a UUID4.

    Prevents CRLF/log-injection via untrusted X-Request-ID headers.
    """
    if raw_request_id:
        candidate = raw_request_id.strip()
        if _SAFE_REQUEST_ID_RE.fullmatch(candidate):
            return candidate
    return str(uuid4())


def get_request_id() -> str | None:
    """Return the active request ID for the current execution context."""
    return _request_id_var.get()


def set_request_id(request_id: str) -> Token[str | None]:
    """Bind a request ID to the current ContextVar and return its reset token."""
    return _request_id_var.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the previous request ID state using its ContextVar token."""
    _request_id_var.reset(token)
