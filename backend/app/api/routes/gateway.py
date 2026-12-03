"""Intelligent Input Gateway validation endpoint."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.api.dependencies import (
    enforce_rate_limit,
    get_app_settings,
    get_gateway_service,
    resolve_request_id,
)
from app.core.config import Settings
from app.gateway.rate_limiter import RateLimitDecision
from app.gateway.schemas import GatewayResponse, ResearchRequest
from app.gateway.service import GatewayService

router = APIRouter(prefix="/gateway", tags=["Gateway"])


class GatewayLimitsResponse(BaseModel):
    """Non-secret runtime limits and provider availability for frontend UI."""

    success: bool = True
    request_id: str
    min_input_length: int
    max_input_length: int
    rate_limit_requests: int
    rate_limit_research_requests: int
    rate_limit_report_requests: int
    rate_limit_window_seconds: int
    max_tasks_per_plan: int
    max_execution_duration_seconds: float
    gemini_enabled: bool
    tavily_enabled: bool
    auth_tokens_enabled: bool


@router.get("/limits", response_model=GatewayLimitsResponse)
async def get_gateway_limits(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> GatewayLimitsResponse:
    """Expose safe non-secret validation limits and enabled capabilities to the UI."""
    return GatewayLimitsResponse(
        success=True,
        request_id=resolve_request_id(request),
        min_input_length=settings.MIN_INPUT_LENGTH,
        max_input_length=settings.MAX_INPUT_LENGTH,
        rate_limit_requests=settings.RATE_LIMIT_REQUESTS,
        rate_limit_research_requests=settings.RATE_LIMIT_RESEARCH_REQUESTS,
        rate_limit_report_requests=settings.RATE_LIMIT_REPORT_REQUESTS,
        rate_limit_window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
        max_tasks_per_plan=settings.MAX_TASKS_PER_PLAN,
        max_execution_duration_seconds=settings.MAX_EXECUTION_DURATION_SECONDS,
        gemini_enabled=settings.GEMINI_ENABLED,
        tavily_enabled=settings.TAVILY_ENABLED,
        auth_tokens_enabled=bool(
            settings.AUTH_SIGNING_SECRET is not None
            and settings.AUTH_SIGNING_SECRET.get_secret_value().strip()
        ),
    )


@router.post("/validate", response_model=GatewayResponse)
async def validate_input(
    payload: ResearchRequest,
    request: Request,
    response: Response,
    rate_limit: RateLimitDecision = Depends(enforce_rate_limit),
    gateway_service: GatewayService = Depends(get_gateway_service),
) -> GatewayResponse:
    """Validate user input, enforce rate limits, and run hybrid intent classification.

    Executes deterministic security/fast-path rules before calling Gemini for
    ambiguous semantic inputs, and never starts research execution or Tavily search.
    """
    response.headers["X-RateLimit-Limit"] = str(rate_limit.limit)
    response.headers["X-RateLimit-Remaining"] = str(rate_limit.remaining)
    request_id = resolve_request_id(request)
    return await gateway_service.evaluate_async(payload, request_id=request_id)
