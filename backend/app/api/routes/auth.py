"""Token issuance endpoint for signed HMAC-SHA256 session authentication."""

from datetime import datetime
import hmac
from typing import Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import (
    get_app_settings,
    rate_limit_dependency,
    resolve_request_id,
)
from app.core.auth import (
    AuthNotConfiguredError,
    AuthenticationError,
    AuthorizationError,
    issue_session_token,
)
from app.core.config import Settings
from app.gateway.schemas import ErrorDetail

router = APIRouter(tags=["Auth"])


class IssueTokenRequest(BaseModel):
    """Payload to mint a scoped signed session token."""

    model_config = ConfigDict(extra="forbid")

    subject: str = Field(..., min_length=1, max_length=64)
    role: Literal["user", "operator"] = "user"


class IssueTokenResponse(BaseModel):
    """Response envelope containing issued signed Bearer token and expiration."""

    success: bool = True
    request_id: str
    token: str
    token_type: str = "Bearer"
    subject: str
    role: str
    expires_at: datetime
    error: ErrorDetail | None = None


@router.post("/auth/token", response_model=IssueTokenResponse)
async def create_session_token(
    payload: IssueTokenRequest,
    request: Request,
    x_api_key: str | None = Header(default=None, max_length=256),
    settings: Settings = Depends(get_app_settings),
    _: object = Depends(rate_limit_dependency("auth")),
) -> IssueTokenResponse:
    """Issue a signed expiring Bearer token when AUTH_SIGNING_SECRET is configured."""
    request_id = resolve_request_id(request)
    if settings.AUTH_SIGNING_SECRET is None or not settings.AUTH_SIGNING_SECRET.get_secret_value().strip():
        raise AuthNotConfiguredError()

    if payload.role == "operator":
        expected_key = (
            settings.DIAGNOSTICS_API_KEY.get_secret_value()
            if settings.DIAGNOSTICS_API_KEY is not None
            else None
        )
        if not x_api_key or not x_api_key.strip():
            raise AuthenticationError(
                "Operator token issuance requires X-API-Key authentication.",
                code="AUTHENTICATION_REQUIRED",
            )
        if not expected_key or not hmac.compare_digest(x_api_key.strip(), expected_key):
            raise AuthorizationError(
                "Invalid API key for operator token issuance.",
                code="INSUFFICIENT_PERMISSIONS",
            )

    issued = issue_session_token(
        subject=payload.subject,
        secret=settings.AUTH_SIGNING_SECRET.get_secret_value(),
        ttl_seconds=settings.AUTH_TOKEN_TTL_SECONDS,
        role=payload.role,
    )
    return IssueTokenResponse(
        success=True,
        request_id=request_id,
        token=issued.token,
        subject=issued.subject,
        role=issued.role,
        expires_at=issued.expires_at,
    )
