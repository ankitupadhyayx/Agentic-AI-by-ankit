"""Protected operational metrics and diagnostics endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.api.dependencies import (
    get_app_settings,
    get_db_manager,
    get_execution_manager,
    get_metrics_recorder,
    get_recovery_service,
    require_diagnostics_access,
    resolve_request_id,
)
from app.core.config import Settings
from app.gateway.schemas import ErrorDetail
from app.observability.metrics import MetricsRecorder, MetricsSnapshot
from app.observability.tracing import get_default_span_exporter
from app.orchestration.execution_manager import InProcessExecutionManager
from app.orchestration.recovery import ExecutionRecoveryService
from app.persistence.database import DatabaseManager

router = APIRouter(prefix="/system", tags=["System Diagnostics"])


class SystemMetricsResponse(BaseModel):
    """Sanitized operational metrics snapshot."""

    success: bool = True
    request_id: str
    metrics: MetricsSnapshot
    database_pool: dict[str, Any] = Field(default_factory=dict)
    active_executions: int = 0
    draining: bool = False
    error: ErrorDetail | None = None


class SystemDiagnosticsResponse(BaseModel):
    """Sanitized service diagnostics bundle requiring operator authentication."""

    success: bool = True
    request_id: str
    authenticated_as: str
    environment: str
    database_backend: str
    database_pool: dict[str, Any] = Field(default_factory=dict)
    worker_id: str
    draining: bool
    active_executions: int
    active_execution_ids: list[str] = Field(default_factory=list)
    providers: dict[str, Any] = Field(default_factory=dict)
    recovery_policy: dict[str, Any] = Field(default_factory=dict)
    recent_spans: list[dict[str, Any]] = Field(default_factory=list)
    error: ErrorDetail | None = None


@router.get("/metrics", response_model=SystemMetricsResponse)
async def get_system_metrics(
    request: Request,
    _principal: str = Depends(require_diagnostics_access),
    metrics_recorder: MetricsRecorder = Depends(get_metrics_recorder),
    db_manager: DatabaseManager = Depends(get_db_manager),
    execution_manager: InProcessExecutionManager = Depends(get_execution_manager),
) -> SystemMetricsResponse:
    """Return bounded operational metrics and non-secret database pool telemetry."""
    return SystemMetricsResponse(
        success=True,
        request_id=resolve_request_id(request),
        metrics=metrics_recorder.snapshot(),
        database_pool=db_manager.pool_status(),
        active_executions=execution_manager.active_count,
        draining=execution_manager.is_draining,
    )


@router.get("/diagnostics", response_model=SystemDiagnosticsResponse)
async def get_system_diagnostics(
    request: Request,
    principal: str = Depends(require_diagnostics_access),
    settings: Settings = Depends(get_app_settings),
    db_manager: DatabaseManager = Depends(get_db_manager),
    execution_manager: InProcessExecutionManager = Depends(get_execution_manager),
    recovery_service: ExecutionRecoveryService = Depends(get_recovery_service),
) -> SystemDiagnosticsResponse:
    """Return runtime diagnostics and recent bounded trace spans without exposing secrets."""
    llm_provider = getattr(request.app.state, "llm_provider", None)
    recent_spans = [
        span.to_summary()
        for span in get_default_span_exporter().recent_spans(limit=25)
    ]
    return SystemDiagnosticsResponse(
        success=True,
        request_id=resolve_request_id(request),
        authenticated_as=principal,
        environment=settings.APP_ENV,
        database_backend=db_manager.backend_name,
        database_pool=db_manager.pool_status(),
        worker_id=recovery_service.worker_id,
        draining=execution_manager.is_draining,
        active_executions=execution_manager.active_count,
        active_execution_ids=[str(eid) for eid in execution_manager.get_active_ids()],
        providers={
            "gemini_enabled": settings.GEMINI_ENABLED,
            "gemini_configured": bool(
                llm_provider is not None and getattr(llm_provider, "model_name", None)
            ),
            "tavily_enabled": settings.TAVILY_ENABLED,
        },
        recovery_policy={
            "lease_seconds": settings.EXECUTION_LEASE_SECONDS,
            "heartbeat_interval_seconds": settings.EXECUTION_HEARTBEAT_INTERVAL_SECONDS,
            "stale_threshold_seconds": settings.STALE_EXECUTION_THRESHOLD_SECONDS,
            "max_recovery_attempts": settings.MAX_RECOVERY_ATTEMPTS,
            "auto_resume": settings.RECOVERY_AUTO_RESUME,
        },
        recent_spans=recent_spans,
    )
