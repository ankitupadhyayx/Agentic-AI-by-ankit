"""Search package exporting provider abstractions, Tavily adapter, normalizer, dedup, and ranker."""

from app.search.base import SearchProvider
from app.search.deduplicator import SourceDeduplicator
from app.search.exceptions import (
    AllSearchQueriesFailedError,
    InvalidURLError,
    SearchAuthenticationError,
    SearchConfigurationError,
    SearchError,
    SearchRateLimitError,
    SearchResponseValidationError,
    SearchTimeoutError,
    SearchUnavailableError,
)
from app.search.normalizer import URLCanonicalizer
from app.search.provider_factory import create_search_provider
from app.search.query_generator import SearchQueryGenerator
from app.search.ranker import RankingWeights, SourceRanker
from app.search.schemas import (
    DeduplicationResult,
    DuplicateGroup,
    MultiQuerySearchResponse,
    NormalizedQuery,
    QueryExecutionStatus,
    ScoreBreakdown,
    SearchProviderHealth,
    SearchResult,
)
from app.search.search_service import MultiQuerySearchService
from app.search.tavily_provider import TavilySearchProvider

__all__ = [
    "AllSearchQueriesFailedError",
    "DeduplicationResult",
    "DuplicateGroup",
    "InvalidURLError",
    "MultiQuerySearchResponse",
    "MultiQuerySearchService",
    "NormalizedQuery",
    "QueryExecutionStatus",
    "RankingWeights",
    "ScoreBreakdown",
    "SearchAuthenticationError",
    "SearchConfigurationError",
    "SearchError",
    "SearchProvider",
    "SearchProviderHealth",
    "SearchQueryGenerator",
    "SearchRateLimitError",
    "SearchResponseValidationError",
    "SearchResult",
    "SearchTimeoutError",
    "SearchUnavailableError",
    "SourceDeduplicator",
    "SourceRanker",
    "TavilySearchProvider",
    "URLCanonicalizer",
    "create_search_provider",
]
