"""Research execution lifecycle REST endpoints."""

import asyncio
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.dependencies import (
    extract_client_key,
    get_app_settings,
    get_event_service,
    get_execution_manager,
    get_gateway_service,
    get_idempotency_service,
    get_metrics_recorder,
    get_research_repository,
    rate_limit_dependency,
    resolve_caller_owner_token,
    resolve_request_id,
)
from app.api.routes.research_schemas import (
    CancelExecutionRequest,
    CancelExecutionResponse,
    ExecutionEventItem,
    ExecutionProgressSummary,
    PaginationMeta,
    PlannedTaskItem,
    ResearchEventsResponse,
    ResearchExecutionStartResponse,
    ResearchExecutionStatusResponse,
    ResearchHistoryItem,
    ResearchHistoryResponse,
    ResearchHistorySummary,
    ResearchPlanResponse,
)
from app.core.config import Settings
from app.gateway.rate_limiter import RateLimitDecision
from app.gateway.schemas import ResearchRequest
from app.gateway.service import GatewayService
from app.observability.metrics import MetricsRecorder
from app.orchestration.exceptions import PlanNotFoundError, ResearchEligibilityError
from app.orchestration.execution_manager import InProcessExecutionManager, ServiceDrainingError
from app.orchestration.schemas import ExecutionStatus
from app.persistence.event_service import ExecutionEventService
from app.persistence.idempotency import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
    IdempotencyService,
    compute_request_hash,
    derive_scope_key,
)
from app.persistence.repositories import ResearchRepository, hash_owner_token
from app.planning.schemas import TaskStatus

router = APIRouter(prefix="/research", tags=["Research"])
history_router = APIRouter(tags=["Research History"])


async def _handle_list_history(
    *,
    request: Request,
    q: str | None,
    status_filter: ExecutionStatus | None,
    date_from: datetime | None,
    date_to: datetime | None,
    sort_by: Literal["created_at", "started_at", "completed_at", "status"],
    sort_order: Literal["asc", "desc"],
    limit: int,
    offset: int,
    caller_token: str | None,
    repository: ResearchRepository,
) -> ResearchHistoryResponse:
    request_id = resolve_request_id(request)
    items, total, summary = await asyncio.to_thread(
        repository.list_executions_for_caller,
        owner_token=caller_token,
        q=q,
        status=status_filter.value if status_filter is not None else None,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    history_items = [ResearchHistoryItem(**item) for item in items]
    return ResearchHistoryResponse(
        success=True,
        request_id=request_id,
        executions=history_items,
        summary=ResearchHistorySummary(**summary),
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(history_items)) < total,
        ),
    )


@router.get("", response_model=ResearchHistoryResponse)
async def list_research_executions(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    status_filter: ExecutionStatus | None = Query(default=None, alias="status"),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort_by: Literal["created_at", "started_at", "completed_at", "status"] = Query(
        default="created_at"
    ),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchHistoryResponse:
    """List paginated caller-scoped research executions with search and status filters."""
    return await _handle_list_history(
        request=request,
        q=q,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
        caller_token=caller_token,
        repository=repository,
    )


@history_router.get("/history", response_model=ResearchHistoryResponse)
async def list_research_history_alias(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    status_filter: ExecutionStatus | None = Query(default=None, alias="status"),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort_by: Literal["created_at", "started_at", "completed_at", "status"] = Query(
        default="created_at"
    ),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchHistoryResponse:
    """PRD-compatible alias for paginated caller-scoped research execution history."""
    return await _handle_list_history(
        request=request,
        q=q,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
        caller_token=caller_token,
        repository=repository,
    )


@router.post(
    "",
    response_model=ResearchExecutionStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_research_execution(
    payload: ResearchRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    rate_limit: RateLimitDecision = Depends(rate_limit_dependency("research_create")),
    settings: Settings = Depends(get_app_settings),
    gateway_service: GatewayService = Depends(get_gateway_service),
    repository: ResearchRepository = Depends(get_research_repository),
    execution_manager: InProcessExecutionManager = Depends(get_execution_manager),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
    metrics_recorder: MetricsRecorder = Depends(get_metrics_recorder),
    client_key: str = Depends(extract_client_key),
) -> ResearchExecutionStartResponse | JSONResponse:
    """Validate eligibility via gateway, enforce idempotency, persist PENDING execution, and schedule workflow."""
    response.headers["X-RateLimit-Limit"] = str(rate_limit.limit)
    response.headers["X-RateLimit-Remaining"] = str(rate_limit.remaining)
    request_id = resolve_request_id(request)

    if execution_manager.is_draining:
        raise ServiceDrainingError()

    session_identifier = str(payload.session_id) if payload.session_id is not None else None
    idem_record_id: UUID | None = None
    if idempotency_key is not None:
        scope_key = derive_scope_key(
            owner_token_hash=hash_owner_token(caller_token),
            client_key=client_key,
        )
        req_hash = compute_request_hash(
            {
                "message": payload.message.strip(),
                "session_id": session_identifier,
                "metadata": payload.metadata or {},
            }
        )
        try:
            idem_result = await asyncio.to_thread(
                idempotency_service.begin,
                scope_key=scope_key,
                operation="research_create",
                idempotency_key=idempotency_key,
                request_hash=req_hash,
            )
        except IdempotencyConflictError:
            metrics_recorder.record_idempotency_outcome("conflict")
            raise
        except IdempotencyInProgressError:
            metrics_recorder.record_idempotency_outcome("in_progress")
            raise

        if idem_result.mode == "REPLAY" and idem_result.response_body is not None:
            metrics_recorder.record_idempotency_outcome("replay")
            return JSONResponse(
                status_code=idem_result.status_code or status.HTTP_202_ACCEPTED,
                headers={
                    "X-Request-ID": request_id,
                    "X-Idempotent-Replay": "true",
                    "X-RateLimit-Limit": str(rate_limit.limit),
                    "X-RateLimit-Remaining": str(rate_limit.remaining),
                },
                content=idem_result.response_body,
            )
        idem_record_id = idem_result.record_id

    try:
        gateway_result = await gateway_service.evaluate_async(payload, request_id=request_id)
        if not gateway_result.research_allowed:
            raise ResearchEligibilityError(
                gateway_result.response_message,
                details={
                    "intent": gateway_result.intent.value if gateway_result.intent else None,
                    "requires_clarification": gateway_result.requires_clarification,
                },
            )

        normalized = gateway_result.normalized_message or payload.message.strip()
        research_session, execution = await asyncio.to_thread(
            repository.create_session_and_execution,
            original_objective=payload.message,
            normalized_objective=normalized,
            session_identifier=session_identifier,
            owner_token=caller_token,
            metadata_json=payload.metadata or {},
            execution_metadata={"request_id": request_id},
            max_recovery_attempts=settings.MAX_RECOVERY_ATTEMPTS,
        )

        execution_manager.submit_execution(
            execution_id=execution.id,
            objective=normalized,
        )

        start_response = ResearchExecutionStartResponse(
            success=True,
            request_id=request_id,
            execution_id=execution.id,
            session_id=research_session.id,
            status=ExecutionStatus(execution.status),
            objective=execution.normalized_objective,
            created_at=execution.created_at,
        )
        if idem_record_id is not None:
            await asyncio.to_thread(
                idempotency_service.complete,
                idem_record_id,
                status_code=status.HTTP_202_ACCEPTED,
                response_body=start_response.model_dump(mode="json"),
                resource_id=str(execution.id),
            )
        return start_response
    except Exception:
        if idem_record_id is not None:
            await asyncio.to_thread(idempotency_service.release, idem_record_id)
        raise


@router.get("/{execution_id}", response_model=ResearchExecutionStatusResponse)
async def get_execution_status(
    execution_id: UUID,
    request: Request,
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchExecutionStatusResponse:
    """Retrieve execution status, timestamps, task counts, and progress summary."""
    request_id = resolve_request_id(request)
    execution = await asyncio.to_thread(
        repository.get_execution_for_caller,
        execution_id,
        owner_token=caller_token,
        load_plans=True,
    )

    tasks = execution.plans[-1].tasks if execution.plans else []
    counts: dict[str, int] = {}
    for task in tasks:
        counts[task.status] = counts.get(task.status, 0) + 1

    total = len(tasks)
    completed = counts.get(TaskStatus.SUCCEEDED.value, 0)
    failed = counts.get(TaskStatus.FAILED.value, 0)
    blocked = counts.get(TaskStatus.BLOCKED.value, 0) + counts.get(
        TaskStatus.SKIPPED.value, 0
    )
    running = counts.get(TaskStatus.RUNNING.value, 0)
    pending = counts.get(TaskStatus.PENDING.value, 0) + counts.get(
        TaskStatus.READY.value, 0
    )
    cancelled = counts.get(TaskStatus.CANCELLED.value, 0)
    terminal_done = completed + failed + blocked + cancelled
    completion_pct = round((terminal_done / total) * 100.0, 2) if total > 0 else 0.0

    duration_s: float | None = None
    if execution.started_at is not None:
        end_ref = execution.completed_at or datetime.now(timezone.utc)
        duration_s = round(max(0.0, (end_ref - execution.started_at).total_seconds()), 2)

    return ResearchExecutionStatusResponse(
        success=True,
        request_id=request_id,
        execution_id=execution.id,
        session_id=execution.session_id,
        status=ExecutionStatus(execution.status),
        objective=execution.normalized_objective,
        created_at=execution.created_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        progress_summary=ExecutionProgressSummary(
            total_tasks=total,
            completed_tasks=completed,
            failed_tasks=failed,
            blocked_tasks=blocked,
            running_tasks=running,
            pending_tasks=pending,
            cancelled_tasks=cancelled,
            completion_percentage=completion_pct,
        ),
        task_counts_by_status=counts,
        current_stage=execution.current_stage,
        recovery_attempts=int(execution.recovery_attempts or 0),
        cancellation_requested=bool(execution.cancellation_requested),
        duration_seconds=duration_s,
        error_code=execution.error_code,
        error_summary=execution.error_summary,
    )


@router.get("/{execution_id}/plan", response_model=ResearchPlanResponse)
async def get_execution_plan(
    execution_id: UUID,
    request: Request,
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchPlanResponse:
    """Return validated research plan and task dependency details without hidden prompts."""
    request_id = resolve_request_id(request)
    execution = await asyncio.to_thread(
        repository.get_execution_for_caller,
        execution_id,
        owner_token=caller_token,
        load_plans=True,
    )
    if not execution.plans:
        raise PlanNotFoundError(str(execution_id))

    plan_record = execution.plans[-1]
    plan_json = plan_record.plan_json or {}
    raw_tasks = plan_json.get("tasks", [])
    order_lookup = {
        t.get("task_id"): idx for idx, t in enumerate(raw_tasks) if isinstance(t, dict)
    }
    ordered_tasks = sorted(
        plan_record.tasks,
        key=lambda t: order_lookup.get(t.task_id, 10_000),
    )

    return ResearchPlanResponse(
        success=True,
        request_id=request_id,
        plan_id=plan_record.id,
        execution_id=execution.id,
        objective=plan_record.objective,
        summary=plan_json.get("summary"),
        execution_strategy=plan_json.get("execution_strategy"),
        estimated_complexity=plan_json.get("estimated_complexity"),
        validation_status=plan_record.validation_status,
        plan_version=plan_record.plan_version,
        created_at=plan_record.created_at,
        tasks=[
            PlannedTaskItem(
                task_id=task.task_id,
                title=task.title,
                description=task.description,
                task_type=task.task_type,
                assigned_tool=task.assigned_tool,
                dependencies=list(task.dependencies or []),
                expected_output=task.expected_output,
                status=task.status,
                attempt_count=task.attempt_count,
                result_json=task.result_json,
                error_code=task.error_code,
                error_summary=task.error_summary,
                started_at=task.started_at,
                completed_at=task.completed_at,
            )
            for task in ordered_tasks
        ],
    )


@router.get("/{execution_id}/events", response_model=ResearchEventsResponse)
async def get_execution_events(
    execution_id: UUID,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
    event_service: ExecutionEventService = Depends(get_event_service),
) -> ResearchEventsResponse:
    """Return ordered, paginated execution audit events."""
    request_id = resolve_request_id(request)
    await asyncio.to_thread(
        repository.get_execution_for_caller,
        execution_id,
        owner_token=caller_token,
        load_plans=False,
    )

    events, total = await asyncio.to_thread(
        event_service.list_events,
        execution_id,
        limit=limit,
        offset=offset,
    )
    return ResearchEventsResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        events=[
            ExecutionEventItem(
                event_id=evt.id,
                sequence_number=evt.sequence_number,
                timestamp=evt.created_at,
                event_type=evt.event_type,
                task_id=evt.task_id,
                tool_name=evt.tool_name,
                status=evt.status,
                input_summary=evt.input_summary,
                output_summary=evt.output_summary,
                duration_ms=evt.duration_ms,
                error_code=evt.error_code,
            )
            for evt in events
        ],
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(events)) < total,
        ),
    )


@router.post("/{execution_id}/cancel", response_model=CancelExecutionResponse)
async def cancel_research_execution(
    execution_id: UUID,
    request: Request,
    payload: CancelExecutionRequest | None = Body(default=None),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
    execution_manager: InProcessExecutionManager = Depends(get_execution_manager),
) -> CancelExecutionResponse:
    """Request idempotent cooperative cancellation for a research execution."""
    request_id = resolve_request_id(request)
    reason = (
        payload.reason
        if payload and payload.reason
        else "Cancellation requested via API."
    )
    execution = await asyncio.to_thread(
        repository.mark_cancellation_requested,
        execution_id,
        reason=reason,
        owner_token=caller_token,
        record_event=False,
    )
    resulting_status, requested, already_terminal = (
        await execution_manager.cancel_execution(
            execution_id,
            current_db_status=ExecutionStatus(execution.status),
            reason=reason,
        )
    )
    message = (
        f"Execution is already in terminal state '{resulting_status.value}'."
        if already_terminal
        else "Cancellation requested for research execution."
    )
    return CancelExecutionResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        status=resulting_status,
        cancellation_requested=requested,
        already_terminal=already_terminal,
        message=message,
    )
