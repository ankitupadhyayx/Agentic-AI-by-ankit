"""Minimal HMAC-SHA256 signed session authentication and operator authorization."""

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
from typing import Literal

from app.core.config import Settings
from app.core.exceptions import AppError

_TOKEN_PREFIX = "rp1"
_SUBJECT_PATTERN = re.compile(r"^[A-Za-z0-9._:@-]{1,64}$")


class AuthenticationError(AppError):
    """Raised when required authentication credentials are missing, malformed, or expired."""

    def __init__(
        self,
        message: str = "Authentication failed.",
        *,
        code: str = "AUTHENTICATION_FAILED",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )


class AuthorizationError(AppError):
    """Raised when an authenticated principal lacks permissions for the target resource."""

    def __init__(
        self,
        message: str = "Insufficient permissions for the requested resource.",
        *,
        code: str = "INSUFFICIENT_PERMISSIONS",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=403,
        )


class AuthNotConfiguredError(AppError):
    """Raised when signed token operations are requested without AUTH_SIGNING_SECRET configured."""

    def __init__(self) -> None:
        super().__init__(
            code="AUTH_NOT_CONFIGURED",
            message="Signed session token authentication is not configured on this server.",
            status_code=503,
        )


@dataclass(frozen=True, slots=True)
class VerifiedTokenClaims:
    """Verified claims decoded from a signed HMAC-SHA256 session token."""

    subject: str
    role: Literal["user", "operator"]
    issued_at: int
    expires_at: int


@dataclass(frozen=True, slots=True)
class IssuedSessionToken:
    """Issued signed token bundle returned to callers."""

    token: str
    subject: str
    role: Literal["user", "operator"]
    expires_at: datetime


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def _compute_signature(signing_input: str, secret: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return _b64url_encode(digest)


def issue_session_token(
    *,
    subject: str,
    secret: str,
    ttl_seconds: int = 3600,
    role: Literal["user", "operator"] = "user",
    now: datetime | None = None,
) -> IssuedSessionToken:
    """Mint a compact signed HMAC-SHA256 expiring session token."""
    cleaned_subject = subject.strip()
    if not _SUBJECT_PATTERN.fullmatch(cleaned_subject):
        raise AuthenticationError(
            "Token subject must be 1-64 safe characters (A-Z, a-z, 0-9, . _ : @ -).",
            code="INVALID_TOKEN_SUBJECT",
        )
    if not secret or len(secret.strip()) < 16:
        raise AuthNotConfiguredError()
    if role not in {"user", "operator"}:
        raise AuthorizationError("Unsupported token role.", code="INVALID_ROLE")

    issued_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ttl = max(60, ttl_seconds)
    expires_dt = issued_dt + timedelta(seconds=ttl)

    payload = {
        "sub": cleaned_subject,
        "role": role,
        "iat": int(issued_dt.timestamp()),
        "exp": int(expires_dt.timestamp()),
    }
    encoded_payload = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{_TOKEN_PREFIX}.{encoded_payload}"
    signature = _compute_signature(signing_input, secret)
    return IssuedSessionToken(
        token=f"{signing_input}.{signature}",
        subject=cleaned_subject,
        role=role,
        expires_at=expires_dt,
    )


def verify_session_token(
    token: str,
    *,
    secret: str | None,
    now: datetime | None = None,
) -> VerifiedTokenClaims:
    """Verify HMAC-SHA256 signature and expiration timestamp of a signed session token."""
    if not secret or not secret.strip():
        raise AuthenticationError(
            "Bearer token authentication is not configured.",
            code="AUTH_NOT_CONFIGURED",
        )

    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != _TOKEN_PREFIX:
        raise AuthenticationError("Malformed authentication token.", code="INVALID_TOKEN")

    signing_input = f"{parts[0]}.{parts[1]}"
    expected_sig = _compute_signature(signing_input, secret)
    if not hmac.compare_digest(parts[2], expected_sig):
        raise AuthenticationError("Invalid authentication token signature.", code="INVALID_TOKEN")

    try:
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Malformed token payload.", code="INVALID_TOKEN") from exc

    if not isinstance(payload, dict):
        raise AuthenticationError("Malformed token payload.", code="INVALID_TOKEN")

    subject = payload.get("sub")
    role = payload.get("role", "user")
    iat = payload.get("iat")
    exp = payload.get("exp")
    if (
        not isinstance(subject, str)
        or not _SUBJECT_PATTERN.fullmatch(subject)
        or role not in {"user", "operator"}
        or not isinstance(iat, int)
        or not isinstance(exp, int)
    ):
        raise AuthenticationError("Invalid token claims.", code="INVALID_TOKEN")

    current_ts = int((now or datetime.now(timezone.utc)).astimezone(timezone.utc).timestamp())
    if exp <= current_ts:
        raise AuthenticationError("Authentication token has expired.", code="TOKEN_EXPIRED")

    return VerifiedTokenClaims(
        subject=subject,
        role=role,
        issued_at=iat,
        expires_at=exp,
    )


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None or not authorization.strip():
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthenticationError(
            "Authorization header must use Bearer token format.",
            code="INVALID_AUTH_HEADER",
        )
    return parts[1].strip()


def resolve_caller_owner_and_role(
    *,
    authorization: str | None,
    x_session_token: str | None,
    settings: Settings,
) -> tuple[str | None, str]:
    """Resolve effective ownership token string and role, verifying Bearer tokens fail-closed."""
    bearer = _extract_bearer_token(authorization)
    if bearer is not None:
        secret = (
            settings.AUTH_SIGNING_SECRET.get_secret_value()
            if settings.AUTH_SIGNING_SECRET is not None
            else None
        )
        claims = verify_session_token(bearer, secret=secret)
        return f"signed:{claims.subject}", claims.role

    if x_session_token is not None and x_session_token.strip():
        return x_session_token.strip(), "user"

    return None, "anonymous"


def verify_diagnostics_credentials(
    *,
    authorization: str | None,
    x_api_key: str | None,
    settings: Settings,
) -> str:
    """Verify operator API key or signed operator Bearer token in constant time."""
    if not settings.REQUIRE_AUTH_FOR_DIAGNOSTICS:
        return "open"

    expected_api_key = (
        settings.DIAGNOSTICS_API_KEY.get_secret_value()
        if settings.DIAGNOSTICS_API_KEY is not None
        else None
    )

    if x_api_key is not None and x_api_key.strip():
        if expected_api_key and hmac.compare_digest(x_api_key.strip(), expected_api_key):
            return "api_key"
        raise AuthenticationError("Invalid diagnostics API key.", code="INVALID_API_KEY")

    bearer = _extract_bearer_token(authorization)
    if bearer is not None:
        if expected_api_key and hmac.compare_digest(bearer, expected_api_key):
            return "api_key"
        signing_secret = (
            settings.AUTH_SIGNING_SECRET.get_secret_value()
            if settings.AUTH_SIGNING_SECRET is not None
            else None
        )
        if bearer.startswith(f"{_TOKEN_PREFIX}.") and signing_secret:
            claims = verify_session_token(bearer, secret=signing_secret)
            if claims.role != "operator":
                raise AuthorizationError(
                    "Operator role is required to access diagnostics endpoints.",
                    code="INSUFFICIENT_PERMISSIONS",
                )
            return f"operator:{claims.subject}"
        raise AuthenticationError(
            "Invalid or unrecognized diagnostics credentials.",
            code="INVALID_CREDENTIALS",
        )

    raise AuthenticationError(
        "Diagnostics authentication credentials are required.",
        code="AUTHENTICATION_REQUIRED",
    )
