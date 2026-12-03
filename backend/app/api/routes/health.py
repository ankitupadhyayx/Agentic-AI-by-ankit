"""Liveness and timeout-bounded dependency readiness health endpoints."""

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.dependencies import (
    get_app_settings,
    get_db_manager,
    get_execution_manager,
    resolve_request_id,
)
from app.core.config import Settings
from app.gateway.schemas import ErrorDetail, HealthResponse
from app.orchestration.execution_manager import InProcessExecutionManager
from app.persistence.database import DatabaseManager

router = APIRouter(tags=["Health"])


class LiveHealthResponse(BaseModel):
    success: bool = True
    status: str = "alive"
    draining: bool = False
    request_id: str


class DependencyCheckResult(BaseModel):
    status: str
    required: bool = True
    details: dict[str, Any] = Field(default_factory=dict)


class ReadyHealthResponse(BaseModel):
    success: bool
    status: str  # "ready", "degraded", or "unready"
    request_id: str
    draining: bool = False
    dependencies: dict[str, DependencyCheckResult] = Field(default_factory=dict)
    error: ErrorDetail | None = None


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Return service liveness status without hitting external providers."""
    return HealthResponse(
        success=True,
        status="healthy",
        request_id=resolve_request_id(request),
    )


@router.get("/health/live", response_model=LiveHealthResponse)
async def liveness_probe(
    request: Request,
    execution_manager: InProcessExecutionManager = Depends(get_execution_manager),
) -> LiveHealthResponse:
    """Lightweight Kubernetes/process liveness probe responding immediately."""
    return LiveHealthResponse(
        success=True,
        status="alive",
        draining=execution_manager.is_draining,
        request_id=resolve_request_id(request),
    )


@router.get("/health/ready", response_model=ReadyHealthResponse)
async def readiness_probe(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db_manager: DatabaseManager = Depends(get_db_manager),
    execution_manager: InProcessExecutionManager = Depends(get_execution_manager),
) -> ReadyHealthResponse | JSONResponse:
    """Verify DB connectivity within strict timeout; degrade cleanly on optional external providers."""
    request_id = resolve_request_id(request)
    draining = execution_manager.is_draining

    db_ok = False
    db_error: str | None = None
    try:
        db_ok = await asyncio.wait_for(
            asyncio.to_thread(db_manager.check_health),
            timeout=settings.HEALTH_CHECK_TIMEOUT_SECONDS,
        )
        if not db_ok:
            db_error = "Database health check returned False."
    except asyncio.TimeoutError:
        db_error = f"Database check timed out after {settings.HEALTH_CHECK_TIMEOUT_SECONDS}s."
    except Exception as exc:
        db_error = f"Database check failed ({type(exc).__name__})."

    llm_provider = getattr(request.app.state, "llm_provider", None)
    gemini_ready = bool(
        settings.GEMINI_ENABLED
        and llm_provider is not None
        and getattr(llm_provider, "model_name", None)
    )
    search_provider = getattr(request.app.state, "search_provider", None)
    tavily_key = (
        settings.TAVILY_API_KEY.get_secret_value()
        if settings.TAVILY_API_KEY is not None
        else None
    )
    tavily_ready = bool(
        settings.TAVILY_ENABLED
        and search_provider is not None
        and (tavily_key and "placeholder" not in tavily_key.lower() and "your-tavily" not in tavily_key.lower())
    )

    dependencies = {
        "database": DependencyCheckResult(
            status="healthy" if db_ok else "unhealthy",
            required=True,
            details={"backend": db_manager.backend_name},
        ),
        "gemini": DependencyCheckResult(
            status="configured" if gemini_ready else "degraded",
            required=False,
            details={"enabled": settings.GEMINI_ENABLED},
        ),
        "tavily": DependencyCheckResult(
            status="configured" if tavily_ready else "degraded",
            required=False,
            details={"enabled": settings.TAVILY_ENABLED},
        ),
    }

    if draining or not db_ok:
        code = "SERVICE_SHUTTING_DOWN" if draining else "DATABASE_UNAVAILABLE"
        msg = (
            "Service is draining for shutdown."
            if draining
            else (db_error or "Database dependency is unreachable.")
        )
        payload = ReadyHealthResponse(
            success=False,
            status="unready",
            request_id=request_id,
            draining=draining,
            dependencies=dependencies,
            error=ErrorDetail(code=code, message=msg),
        )
        return JSONResponse(
            status_code=503,
            headers={"X-Request-ID": request_id, "Retry-After": "5"},
            content=payload.model_dump(),
        )

    overall_status = "ready" if (gemini_ready and tavily_ready) else "degraded"
    return ReadyHealthResponse(
        success=True,
        status=overall_status,
        request_id=request_id,
        draining=False,
        dependencies=dependencies,
    )
