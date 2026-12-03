"""Normalized Pydantic schemas for search queries, results, deduplication, and ranking."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class SearchProviderHealth(BaseModel):
    """Availability and readiness summary of a search provider."""

    provider: str
    enabled: bool
    configured: bool
    status: Literal["ready", "unconfigured", "disabled"]


class ScoreBreakdown(BaseModel):
    """Explainable per-signal ranking scores normalized to [0.0, 1.0]."""

    model_config = ConfigDict(extra="forbid")

    relevance: float = Field(ge=0.0, le=1.0)
    freshness: float = Field(ge=0.0, le=1.0)
    quality: float = Field(ge=0.0, le=1.0)
    diversity: float = Field(ge=0.0, le=1.0)
    final_score: float = Field(ge=0.0, le=1.0)
    signals: dict[str, Any] = Field(default_factory=dict)


class SearchResult(BaseModel):
    """Provider-agnostic normalized search result."""

    source_id: UUID = Field(default_factory=uuid4)
    title: str = Field(..., min_length=1, max_length=500)
    url: str = Field(..., min_length=1, max_length=2048)
    canonical_url: str = Field(..., min_length=1, max_length=2048)
    snippet: str = Field(default="", max_length=4000)
    published_at: datetime | None = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    domain: str = Field(..., min_length=1, max_length=255)
    provider: str = Field(..., min_length=1, max_length=64)
    provider_rank: int = Field(default=1, ge=1)
    raw_score: float | None = None
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    freshness_score: float = Field(default=0.0, ge=0.0, le=1.0)
    quality_score: float = Field(default=0.0, ge=0.0, le=1.0)
    diversity_score: float = Field(default=0.0, ge=0.0, le=1.0)
    final_score: float = Field(default=0.0, ge=0.0, le=1.0)
    discovered_by_queries: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class NormalizedQuery(BaseModel):
    """Normalized deduplicated search query."""

    query_id: str
    query: str = Field(..., min_length=1, max_length=400)


class DuplicateGroup(BaseModel):
    """Explainable summary of duplicate search hits merged into one source."""

    canonical_url: str
    kept_url: str
    duplicate_urls: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class DeduplicationResult(BaseModel):
    """Outcome of source deduplication preserving provenance."""

    unique_sources: list[SearchResult]
    duplicate_count: int = Field(ge=0)
    duplicate_groups: list[DuplicateGroup] = Field(default_factory=list)


class QueryExecutionStatus(BaseModel):
    """Execution telemetry for a single search query inside multi-query search."""

    query_id: str
    query: str
    status: Literal["SUCCEEDED", "FAILED"]
    result_count: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    error_code: str | None = None
    error_message: str | None = None


class MultiQuerySearchResponse(BaseModel):
    """Aggregated normalized, deduplicated, ranked output from MultiQuerySearchService."""

    provider: str
    queries_executed: list[QueryExecutionStatus]
    partial_failure: bool
    total_raw_results: int = Field(ge=0)
    unique_sources: list[SearchResult]
    duplicate_count: int = Field(ge=0)
    duplicate_groups: list[DuplicateGroup] = Field(default_factory=list)
    ranking_duration_ms: float = Field(ge=0.0)
