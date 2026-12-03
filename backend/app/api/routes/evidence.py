"""REST endpoints for persisted Evidence, Claims, ClaimLinks, and Conflicts."""

import asyncio
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field

from app.api.dependencies import (
    get_research_repository,
    resolve_caller_owner_token,
    resolve_request_id,
)
from app.api.routes.research_schemas import PaginationMeta
from app.gateway.schemas import ErrorDetail
from app.persistence.models import (
    ClaimEvidenceRecord,
    EvidenceRecord,
    ResearchClaimRecord,
    ResearchConflictRecord,
)
from app.persistence.repositories import ResearchRepository

router = APIRouter(prefix="/research", tags=["Evidence & Intelligence"])


class EvidenceSummaryItem(BaseModel):
    evidence_id: UUID
    execution_id: UUID
    source_id: UUID
    source_url: str
    canonical_url: str
    source_title: str
    domain: str
    exact_quote: str
    char_start: int | None = None
    char_end: int | None = None
    evidence_type: str
    relevance_score: float = Field(ge=0.0, le=1.0)
    quality_score: float = Field(ge=0.0, le=1.0)
    published_at: datetime | None = None
    retrieved_at: datetime
    extracted_at: datetime | None = None
    verification_status: str
    claim_ids: list[UUID] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class EvidenceDetailItem(EvidenceSummaryItem):
    supporting_text: str
    quote_hash: str
    section_hint: str | None = None
    created_at: datetime


class ExecutionEvidenceListResponse(BaseModel):
    success: bool = True
    request_id: str
    execution_id: UUID
    evidence: list[EvidenceSummaryItem]
    pagination: PaginationMeta
    error: ErrorDetail | None = None


class ExecutionEvidenceDetailResponse(BaseModel):
    success: bool = True
    request_id: str
    execution_id: UUID
    evidence: EvidenceDetailItem
    error: ErrorDetail | None = None


class ClaimEvidenceLinkItem(BaseModel):
    link_id: UUID
    evidence_id: UUID
    source_id: UUID
    stance: str
    relevance_score: float
    rationale_summary: str


class ClaimItem(BaseModel):
    claim_id: UUID
    execution_id: UUID
    claim_text: str
    claim_category: str
    importance: str
    support_status: str
    confidence_score: float
    confidence_label: str
    conflict_status: str
    limitations: str | None = None
    evidence_links: list[ClaimEvidenceLinkItem] = Field(default_factory=list)


class ExecutionClaimsResponse(BaseModel):
    success: bool = True
    request_id: str
    execution_id: UUID
    claims: list[ClaimItem]
    pagination: PaginationMeta
    error: ErrorDetail | None = None


class ConflictItem(BaseModel):
    conflict_id: UUID
    execution_id: UUID
    claim_ids: list[str]
    side_a_evidence_ids: list[str]
    side_b_evidence_ids: list[str]
    conflict_category: str
    description: str
    severity: str
    resolution_status: str
    resolution_notes: str | None = None
    created_at: datetime


class ExecutionConflictsResponse(BaseModel):
    success: bool = True
    request_id: str
    execution_id: UUID
    conflicts: list[ConflictItem]
    pagination: PaginationMeta
    error: ErrorDetail | None = None


def _to_evidence_summary(row: EvidenceRecord, claim_ids: list[UUID]) -> EvidenceSummaryItem:
    return EvidenceSummaryItem(
        evidence_id=row.id,
        execution_id=row.execution_id,
        source_id=row.source_id,
        source_url=row.source_url,
        canonical_url=row.canonical_url,
        source_title=row.source_title,
        domain=row.domain,
        exact_quote=row.exact_quote,
        char_start=row.char_start,
        char_end=row.char_end,
        evidence_type=row.evidence_type,
        relevance_score=row.relevance_score,
        quality_score=row.quality_score,
        published_at=row.published_at,
        retrieved_at=row.retrieved_at,
        extracted_at=row.extracted_at,
        verification_status=row.verification_status,
        claim_ids=claim_ids,
        limitations=list(row.limitations or []),
    )


def _to_claim_item(
    claim: ResearchClaimRecord, links: list[ClaimEvidenceRecord]
) -> ClaimItem:
    return ClaimItem(
        claim_id=claim.id,
        execution_id=claim.execution_id,
        claim_text=claim.claim_text,
        claim_category=claim.claim_category,
        importance=claim.importance,
        support_status=claim.support_status,
        confidence_score=claim.confidence_score,
        confidence_label=claim.confidence_label,
        conflict_status=claim.conflict_status,
        limitations=claim.limitations,
        evidence_links=[
            ClaimEvidenceLinkItem(
                link_id=l.id,
                evidence_id=l.evidence_id,
                source_id=l.source_id,
                stance=l.stance,
                relevance_score=l.relevance_score,
                rationale_summary=l.rationale_summary,
            )
            for l in links
        ],
    )


def _to_conflict_item(row: ResearchConflictRecord) -> ConflictItem:
    return ConflictItem(
        conflict_id=row.id,
        execution_id=row.execution_id,
        claim_ids=list(row.claim_ids or []),
        side_a_evidence_ids=list(row.side_a_evidence_ids or []),
        side_b_evidence_ids=list(row.side_b_evidence_ids or []),
        conflict_category=row.conflict_category,
        description=row.description,
        severity=row.severity,
        resolution_status=row.resolution_status,
        resolution_notes=row.resolution_notes,
        created_at=row.created_at,
    )


@router.get("/{execution_id}/evidence", response_model=ExecutionEvidenceListResponse)
async def list_execution_evidence(
    execution_id: UUID,
    request: Request,
    verification_status: Literal[
        "VERIFIED", "UNVERIFIED", "QUOTE_MISMATCH", "SOURCE_UNAVAILABLE"
    ]
    | None = Query(default=None),
    source_id: UUID | None = Query(default=None),
    evidence_type: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ExecutionEvidenceListResponse:
    """List verified, paginated evidence records for a research execution."""
    request_id = resolve_request_id(request)
    rows_with_claims, total = await asyncio.to_thread(
        repository.list_execution_evidence,
        execution_id,
        owner_token=caller_token,
        verification_status=verification_status,
        source_id=source_id,
        evidence_type=evidence_type,
        limit=limit,
        offset=offset,
    )
    items = [_to_evidence_summary(row, cids) for row, cids in rows_with_claims]
    return ExecutionEvidenceListResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        evidence=items,
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        ),
    )


@router.get("/{execution_id}/evidence/{evidence_id}", response_model=ExecutionEvidenceDetailResponse)
async def get_execution_evidence_detail(
    execution_id: UUID,
    evidence_id: UUID,
    request: Request,
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ExecutionEvidenceDetailResponse:
    """Retrieve full detail and provenance for a single Evidence record."""
    request_id = resolve_request_id(request)
    row, cids = await asyncio.to_thread(
        repository.get_execution_evidence_by_id,
        execution_id,
        evidence_id,
        owner_token=caller_token,
    )
    summary = _to_evidence_summary(row, cids)
    return ExecutionEvidenceDetailResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        evidence=EvidenceDetailItem(
            **summary.model_dump(),
            supporting_text=row.supporting_text,
            quote_hash=row.quote_hash,
            section_hint=row.section_hint,
            created_at=row.created_at,
        ),
    )


@router.get("/{execution_id}/claims", response_model=ExecutionClaimsResponse)
async def list_execution_claims(
    execution_id: UUID,
    request: Request,
    support_status: Literal[
        "SUPPORTED",
        "PARTIALLY_SUPPORTED",
        "CONTRADICTED",
        "UNSUPPORTED",
        "INSUFFICIENT_EVIDENCE",
    ]
    | None = Query(default=None),
    importance: Literal["HIGH", "MEDIUM", "LOW"] | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ExecutionClaimsResponse:
    """List extracted claims and validated ClaimEvidence links for an execution."""
    request_id = resolve_request_id(request)
    claims_with_links, total = await asyncio.to_thread(
        repository.list_execution_claims,
        execution_id,
        owner_token=caller_token,
        support_status=support_status,
        importance=importance,
        limit=limit,
        offset=offset,
    )
    items = [_to_claim_item(claim, links) for claim, links in claims_with_links]
    return ExecutionClaimsResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        claims=items,
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        ),
    )


@router.get("/{execution_id}/conflicts", response_model=ExecutionConflictsResponse)
async def list_execution_conflicts(
    execution_id: UUID,
    request: Request,
    conflict_category: str | None = Query(default=None, max_length=48),
    severity: Literal["LOW", "MEDIUM", "HIGH"] | None = Query(default=None),
    resolution_status: Literal[
        "UNRESOLVED", "CONTEXTUALLY_EXPLAINED", "POTENTIAL_CONFLICT"
    ]
    | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ExecutionConflictsResponse:
    """List preserved cross-source contradictions and disagreements for an execution."""
    request_id = resolve_request_id(request)
    rows, total = await asyncio.to_thread(
        repository.list_execution_conflicts,
        execution_id,
        owner_token=caller_token,
        conflict_category=conflict_category,
        severity=severity,
        resolution_status=resolution_status,
        limit=limit,
        offset=offset,
    )
    items = [_to_conflict_item(row) for row in rows]
    return ExecutionConflictsResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        conflicts=items,
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        ),
    )
