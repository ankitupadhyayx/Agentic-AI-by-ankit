"""FastAPI dependency providers for auth, tiered rate limiting, persistence, and services."""

import logging
from typing import Callable

from fastapi import Depends, Header, Request

from app.core.auth import (
    resolve_caller_owner_and_role,
    verify_diagnostics_credentials,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import RateLimitExceededError
from app.core.request_context import get_request_id, sanitize_or_create_request_id
from app.evidence.service import EvidenceIntelligenceService
from app.gateway.rate_limiter import RateLimitDecision, RateLimiter
from app.gateway.service import GatewayService
from app.observability.metrics import MetricsRecorder
from app.orchestration.execution_manager import InProcessExecutionManager
from app.orchestration.recovery import ExecutionRecoveryService
from app.persistence.database import DatabaseManager
from app.persistence.event_service import ExecutionEventService
from app.persistence.idempotency import IdempotencyService
from app.persistence.repositories import ResearchRepository

_logger = logging.getLogger(__name__)


def get_app_settings(request: Request) -> Settings:
    """Resolve Settings from app state when available, else cached config."""
    app_settings: Settings | None = getattr(request.app.state, "settings", None)
    return app_settings if app_settings is not None else get_settings()


def resolve_request_id(request: Request) -> str:
    """Retrieve the active sanitized request ID bound by RequestIDMiddleware."""
    state_req_id: str | None = getattr(request.state, "request_id", None)
    return state_req_id or get_request_id() or sanitize_or_create_request_id(None)


def get_gateway_service(request: Request) -> GatewayService:
    """Resolve the configured GatewayService instance from application state."""
    return request.app.state.gateway_service


def get_rate_limiter(request: Request) -> RateLimiter:
    """Resolve the configured RateLimiter instance from application state."""
    return request.app.state.rate_limiter


def get_research_repository(request: Request) -> ResearchRepository:
    """Resolve the ResearchRepository instance from application state."""
    return request.app.state.research_repository


def get_event_service(request: Request) -> ExecutionEventService:
    """Resolve the ExecutionEventService instance from application state."""
    return request.app.state.event_service


def get_execution_manager(request: Request) -> InProcessExecutionManager:
    """Resolve the InProcessExecutionManager instance from application state."""
    return request.app.state.execution_manager


def get_evidence_service(request: Request) -> EvidenceIntelligenceService:
    """Resolve the Phase 5 EvidenceIntelligenceService instance from application state."""
    return request.app.state.evidence_service


def get_metrics_recorder(request: Request) -> MetricsRecorder:
    """Resolve the MetricsRecorder instance from application state."""
    return request.app.state.metrics_recorder


def get_db_manager(request: Request) -> DatabaseManager:
    """Resolve the pooled DatabaseManager instance from application state."""
    return request.app.state.db_manager


def get_idempotency_service(request: Request) -> IdempotencyService:
    """Resolve the IdempotencyService instance from application state."""
    return request.app.state.idempotency_service


def get_recovery_service(request: Request) -> ExecutionRecoveryService:
    """Resolve the ExecutionRecoveryService instance from application state."""
    return request.app.state.recovery_service


def resolve_caller_owner_token(
    authorization: str | None = Header(default=None, alias="Authorization", max_length=1024),
    x_session_token: str | None = Header(default=None, max_length=128),
    settings: Settings = Depends(get_app_settings),
) -> str | None:
    """Resolve caller ownership identity supporting signed Bearer tokens and X-Session-Token."""
    owner_token, _role = resolve_caller_owner_and_role(
        authorization=authorization,
        x_session_token=x_session_token,
        settings=settings,
    )
    return owner_token


def require_diagnostics_access(
    authorization: str | None = Header(default=None, alias="Authorization", max_length=1024),
    x_api_key: str | None = Header(default=None, alias="X-API-Key", max_length=256),
    settings: Settings = Depends(get_app_settings),
) -> str:
    """Enforce operator authentication on metrics and diagnostics routes."""
    return verify_diagnostics_credentials(
        authorization=authorization,
        x_api_key=x_api_key,
        settings=settings,
    )


def extract_client_key(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> str:
    """Identify the rate-limit client key without blindly trusting proxy headers."""
    if settings.TRUST_PROXY_HEADERS:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_hop = forwarded_for.split(",")[0].strip()
            if first_hop:
                return first_hop
    return request.client.host if request.client and request.client.host else "unknown"


def _consume_bucket(
    limiter: RateLimiter,
    client_key: str,
    bucket: str,
) -> RateLimitDecision:
    consume_fn = getattr(limiter, "consume")
    try:
        return consume_fn(client_key, bucket=bucket)
    except TypeError:
        return consume_fn(client_key)


def rate_limit_dependency(bucket: str = "default") -> Callable[..., RateLimitDecision]:
    """Build a FastAPI dependency enforcing quota on a specific traffic bucket."""

    def _enforce_bucket_rate_limit(
        request: Request,
        settings: Settings = Depends(get_app_settings),
        limiter: RateLimiter = Depends(get_rate_limiter),
        client_key: str = Depends(extract_client_key),
    ) -> RateLimitDecision:
        decision = _consume_bucket(limiter, client_key, bucket)
        if not decision.allowed:
            recorder = getattr(request.app.state, "metrics_recorder", None)
            if recorder is not None and hasattr(recorder, "record_rate_limit_exceeded"):
                recorder.record_rate_limit_exceeded(bucket=bucket)
            _logger.warning(
                "Rate limit exceeded",
                extra={
                    "request_id": resolve_request_id(request),
                    "rate_limit_bucket": bucket,
                    "error_category": "RATE_LIMIT_EXCEEDED",
                },
            )
            raise RateLimitExceededError(
                limit=decision.limit,
                window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
                retry_after_seconds=decision.retry_after_seconds,
            )
        return decision

    return _enforce_bucket_rate_limit


enforce_rate_limit = rate_limit_dependency("default")
