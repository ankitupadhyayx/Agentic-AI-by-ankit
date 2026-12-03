"""REST endpoints for generating and retrieving validated ResearchReports."""

import asyncio
from collections import defaultdict
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import (
    extract_client_key,
    get_evidence_service,
    get_idempotency_service,
    get_metrics_recorder,
    get_research_repository,
    rate_limit_dependency,
    resolve_caller_owner_token,
    resolve_request_id,
)
from app.api.routes.research_schemas import PaginationMeta
from app.evidence.schemas import (
    CitationValidationStatus,
    CoverageMetricsSummary,
    ReportStatus,
    ResearchReportSchema,
)
from app.evidence.service import EvidenceIntelligenceService
from app.gateway.rate_limiter import RateLimitDecision
from app.gateway.schemas import ErrorDetail
from app.observability.metrics import MetricsRecorder
from app.orchestration.exceptions import InvalidStateTransitionError
from app.orchestration.schemas import ExecutionStatus
from app.persistence.idempotency import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
    IdempotencyService,
    compute_request_hash,
    derive_scope_key,
)
from app.persistence.models import ReportCitationRecord, ResearchReportRecord
from app.persistence.repositories import ResearchRepository, hash_owner_token

router = APIRouter(tags=["Reports"])

_REPORT_LOCKS: dict[UUID, asyncio.Lock] = defaultdict(asyncio.Lock)


class GenerateReportRequest(BaseModel):
    """Optional report generation control payload."""

    model_config = ConfigDict(extra="forbid")

    regenerate: bool = False


class ReportCitationItem(BaseModel):
    """Audit record of an individual report citation verification check."""

    citation_id: UUID
    source_id: UUID | None = None
    evidence_id: UUID | None = None
    claim_id: UUID | None = None
    target_type: str
    citation_key: str
    validation_status: CitationValidationStatus
    valid: bool
    message: str
    created_at: datetime


class ReportCitationSummary(BaseModel):
    total_checked: int
    valid_count: int
    invalid_count: int
    all_valid: bool


class ResearchReportEnvelopeResponse(BaseModel):
    """Consistent API response envelope returning structured JSON + Markdown report."""

    success: bool = True
    request_id: str
    execution_id: UUID
    report_id: UUID
    created: bool = False
    report: ResearchReportSchema
    citation_summary: ReportCitationSummary
    citations: list[ReportCitationItem] = Field(default_factory=list)
    error: ErrorDetail | None = None


def _build_envelope_from_db(
    *,
    request_id: str,
    report_row: ResearchReportRecord,
    citations: list[ReportCitationRecord],
    created: bool,
) -> ResearchReportEnvelopeResponse:
    report_schema = ResearchReportSchema.model_validate(report_row.report_json)
    citation_items = [
        ReportCitationItem(
            citation_id=c.id,
            source_id=c.source_id,
            evidence_id=c.evidence_id,
            claim_id=c.claim_id,
            target_type=c.target_type,
            citation_key=c.citation_key,
            validation_status=CitationValidationStatus(c.validation_status),
            valid=c.valid,
            message=c.message,
            created_at=c.created_at,
        )
        for c in citations
    ]
    valid_c = sum(1 for item in citation_items if item.valid)
    invalid_c = len(citation_items) - valid_c
    return ResearchReportEnvelopeResponse(
        success=True,
        request_id=request_id,
        execution_id=report_row.execution_id,
        report_id=report_row.id,
        created=created,
        report=report_schema,
        citation_summary=ReportCitationSummary(
            total_checked=len(citation_items),
            valid_count=valid_c,
            invalid_count=invalid_c,
            all_valid=(invalid_c == 0 and report_schema.validation_passed),
        ),
        citations=citation_items,
    )


@router.post("/research/{execution_id}/report", response_model=ResearchReportEnvelopeResponse)
async def generate_execution_report(
    execution_id: UUID,
    request: Request,
    response: Response,
    payload: GenerateReportRequest | None = Body(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    rate_limit: RateLimitDecision = Depends(rate_limit_dependency("report_generate")),
    repository: ResearchRepository = Depends(get_research_repository),
    evidence_service: EvidenceIntelligenceService = Depends(get_evidence_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
    metrics_recorder: MetricsRecorder = Depends(get_metrics_recorder),
    client_key: str = Depends(extract_client_key),
) -> ResearchReportEnvelopeResponse | JSONResponse:
    """Idempotently generate (or explicitly regenerate) a validated ResearchReport."""
    response.headers["X-RateLimit-Limit"] = str(rate_limit.limit)
    response.headers["X-RateLimit-Remaining"] = str(rate_limit.remaining)
    request_id = resolve_request_id(request)
    regenerate = bool(payload.regenerate) if payload is not None else False

    execution = await asyncio.to_thread(
        repository.get_execution_for_caller,
        execution_id,
        owner_token=caller_token,
        load_plans=True,
    )
    current_status = ExecutionStatus(execution.status)
    if current_status in {
        ExecutionStatus.PENDING,
        ExecutionStatus.PLANNING,
        ExecutionStatus.RUNNING,
        ExecutionStatus.VALIDATING,
    }:
        raise InvalidStateTransitionError(
            "execution_report_generation",
            current_status.value,
            "TERMINAL_STATE_REQUIRED",
        )

    idem_record_id: UUID | None = None
    if idempotency_key is not None:
        scope_key = derive_scope_key(
            owner_token_hash=hash_owner_token(caller_token),
            client_key=client_key,
        )
        req_hash = compute_request_hash(
            {
                "execution_id": str(execution_id),
                "regenerate": regenerate,
            }
        )
        try:
            idem_result = await asyncio.to_thread(
                idempotency_service.begin,
                scope_key=scope_key,
                operation="report_generate",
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
                status_code=idem_result.status_code or 200,
                headers={
                    "X-Request-ID": request_id,
                    "X-Idempotent-Replay": "true",
                    "X-RateLimit-Limit": str(rate_limit.limit),
                    "X-RateLimit-Remaining": str(rate_limit.remaining),
                },
                content=idem_result.response_body,
            )
        idem_record_id = idem_result.record_id

    plan_summary = None
    if execution.plans:
        plan_json = execution.plans[-1].plan_json or {}
        plan_summary = plan_json.get("summary")

    try:
        lock = _REPORT_LOCKS[execution_id]
        async with lock:
            result = await evidence_service.run_full_pipeline(
                execution_id=execution_id,
                objective=execution.normalized_objective,
                plan_summary=plan_summary,
                regenerate_report=regenerate,
            )

        report_row, citations = await asyncio.to_thread(
            repository.get_execution_report,
            execution_id,
            owner_token=caller_token,
        )
        envelope = _build_envelope_from_db(
            request_id=request_id,
            report_row=report_row,
            citations=citations,
            created=result.created_new_report,
        )
        if idem_record_id is not None:
            await asyncio.to_thread(
                idempotency_service.complete,
                idem_record_id,
                status_code=200,
                response_body=jsonable_encoder(envelope),
                resource_id=str(report_row.id),
            )
        return envelope
    except Exception:
        if idem_record_id is not None:
            await asyncio.to_thread(idempotency_service.release, idem_record_id)
        raise


@router.get("/research/{execution_id}/report", response_model=ResearchReportEnvelopeResponse)
async def get_execution_report(
    execution_id: UUID,
    request: Request,
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchReportEnvelopeResponse:
    """Retrieve the persisted ResearchReport and citation checks for execution_id."""
    request_id = resolve_request_id(request)
    report_row, citations = await asyncio.to_thread(
        repository.get_execution_report,
        execution_id,
        owner_token=caller_token,
    )
    return _build_envelope_from_db(
        request_id=request_id,
        report_row=report_row,
        citations=citations,
        created=False,
    )


class SavedReportSummaryItem(BaseModel):
    """Summary entry returned by GET /api/v1/reports for Saved Reports library."""

    report_id: UUID
    execution_id: UUID
    title: str
    research_goal: str
    status: ReportStatus
    validation_passed: bool
    generated_at: datetime
    provider: str
    model: str | None = None
    quality_summary: CoverageMetricsSummary
    citation_valid_count: int = 0
    citation_invalid_count: int = 0


class SavedReportsListResponse(BaseModel):
    """Paginated caller-scoped persisted reports response."""

    success: bool = True
    request_id: str
    reports: list[SavedReportSummaryItem] = Field(default_factory=list)
    pagination: PaginationMeta
    error: ErrorDetail | None = None


@router.get("/reports", response_model=SavedReportsListResponse)
async def list_saved_reports(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    status_filter: ReportStatus | None = Query(default=None, alias="status"),
    sort_by: Literal["generated_at", "title", "status"] = Query(default="generated_at"),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> SavedReportsListResponse:
    """List persisted caller-scoped reports with search, filtering, sorting, and pagination."""
    request_id = resolve_request_id(request)
    items, total = await asyncio.to_thread(
        repository.list_reports_for_caller,
        owner_token=caller_token,
        q=q,
        status=status_filter.value if status_filter is not None else None,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    report_items = [SavedReportSummaryItem(**item) for item in items]
    return SavedReportsListResponse(
        success=True,
        request_id=request_id,
        reports=report_items,
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(report_items)) < total,
        ),
    )


@router.get("/reports/{report_id}", response_model=ResearchReportEnvelopeResponse)
async def get_report_by_id(
    report_id: UUID,
    request: Request,
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchReportEnvelopeResponse:
    """Retrieve a persisted ResearchReport by report_id enforcing parent session ownership."""
    request_id = resolve_request_id(request)
    report_row, citations = await asyncio.to_thread(
        repository.get_report_by_id,
        report_id,
        owner_token=caller_token,
    )
    return _build_envelope_from_db(
        request_id=request_id,
        report_row=report_row,
        citations=citations,
        created=False,
    )
