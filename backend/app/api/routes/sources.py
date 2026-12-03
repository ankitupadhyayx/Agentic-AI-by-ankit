"""REST API endpoints for querying persisted research sources and extracted content."""

import asyncio
from datetime import datetime
from typing import Any, Literal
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
from app.persistence.models import ResearchSourceRecord
from app.persistence.repositories import ResearchRepository

router = APIRouter(prefix="/research", tags=["Sources"])


class SourceScoresSummary(BaseModel):
    """Explainable normalized source ranking component scores."""

    relevance_score: float = Field(ge=0.0, le=1.0)
    freshness_score: float = Field(ge=0.0, le=1.0)
    quality_score: float = Field(ge=0.0, le=1.0)
    diversity_score: float = Field(ge=0.0, le=1.0)
    final_score: float = Field(ge=0.0, le=1.0)


class ResearchSourceListItem(BaseModel):
    """Public summary representation of a retrieved ResearchSource."""

    source_id: UUID
    execution_id: UUID
    title: str
    url: str
    canonical_url: str
    final_url: str | None = None
    domain: str
    provider: str
    snippet: str
    published_at: datetime | None = None
    retrieved_at: datetime
    extracted_at: datetime | None = None
    extraction_status: str
    extraction_error_code: str | None = None
    extraction_error_message: str | None = None
    scores: SourceScoresSummary
    discovered_by_queries: list[str]
    has_extracted_text: bool
    extracted_text_length: int = Field(ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchSourceDetailItem(ResearchSourceListItem):
    """Detailed representation including sanitized extracted full text and page metadata."""

    extracted_text: str | None = None
    extracted_title: str | None = None
    meta_description: str | None = None
    author: str | None = None


class ResearchSourcesListResponse(BaseModel):
    """Paginated source listing response for a ResearchExecution."""

    success: bool = True
    request_id: str
    execution_id: UUID
    sources: list[ResearchSourceListItem]
    pagination: PaginationMeta
    error: ErrorDetail | None = None


class ResearchSourceDetailResponse(BaseModel):
    """Single source detail response scoped to a ResearchExecution."""

    success: bool = True
    request_id: str
    execution_id: UUID
    source: ResearchSourceDetailItem
    error: ErrorDetail | None = None


def _to_list_item(record: ResearchSourceRecord) -> ResearchSourceListItem:
    text = record.extracted_text or ""
    return ResearchSourceListItem(
        source_id=record.id,
        execution_id=record.execution_id,
        title=record.title,
        url=record.url,
        canonical_url=record.canonical_url,
        final_url=record.final_url,
        domain=record.domain,
        provider=record.provider,
        snippet=record.snippet,
        published_at=record.published_at,
        retrieved_at=record.retrieved_at,
        extracted_at=record.extracted_at,
        extraction_status=record.extraction_status,
        extraction_error_code=record.extraction_error_code,
        extraction_error_message=record.extraction_error_message,
        scores=SourceScoresSummary(
            relevance_score=record.relevance_score,
            freshness_score=record.freshness_score,
            quality_score=record.quality_score,
            diversity_score=record.diversity_score,
            final_score=record.final_score,
        ),
        discovered_by_queries=list(record.discovered_by_queries or []),
        has_extracted_text=bool(text),
        extracted_text_length=len(text),
        metadata=dict(record.metadata_json or {}),
    )


def _to_detail_item(record: ResearchSourceRecord) -> ResearchSourceDetailItem:
    summary = _to_list_item(record)
    return ResearchSourceDetailItem(
        **summary.model_dump(),
        extracted_text=record.extracted_text,
        extracted_title=record.extracted_title,
        meta_description=record.meta_description,
        author=record.author,
    )


@router.get("/{execution_id}/sources", response_model=ResearchSourcesListResponse)
async def list_execution_sources(
    execution_id: UUID,
    request: Request,
    domain: str | None = Query(default=None, max_length=255),
    extraction_status: Literal["NOT_EXTRACTED", "EXTRACTED", "FAILED"] | None = Query(
        default=None
    ),
    min_relevance: float | None = Query(default=None, ge=0.0, le=1.0),
    sort_by: Literal[
        "final_score",
        "relevance_score",
        "freshness_score",
        "quality_score",
        "published_at",
        "created_at",
    ] = Query(default="final_score"),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchSourcesListResponse:
    """List ranked, filtered, and paginated retrieved sources for an execution."""
    request_id = resolve_request_id(request)
    records, total = await asyncio.to_thread(
        repository.list_execution_sources,
        execution_id,
        owner_token=caller_token,
        domain=domain,
        extraction_status=extraction_status,
        min_relevance=min_relevance,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    items = [_to_list_item(row) for row in records]
    return ResearchSourcesListResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        sources=items,
        pagination=PaginationMeta(
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        ),
    )


@router.get("/{execution_id}/sources/{source_id}", response_model=ResearchSourceDetailResponse)
async def get_execution_source_detail(
    execution_id: UUID,
    source_id: UUID,
    request: Request,
    caller_token: str | None = Depends(resolve_caller_owner_token),
    repository: ResearchRepository = Depends(get_research_repository),
) -> ResearchSourceDetailResponse:
    """Fetch full extracted metadata and cleaned text for one source in an execution."""
    request_id = resolve_request_id(request)
    record = await asyncio.to_thread(
        repository.get_execution_source_by_id,
        execution_id,
        source_id,
        owner_token=caller_token,
    )
    return ResearchSourceDetailResponse(
        success=True,
        request_id=request_id,
        execution_id=execution_id,
        source=_to_detail_item(record),
    )
