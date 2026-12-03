"""MultiQuerySearchService coordinating query prep, provider search, dedup, and ranking."""

import time

from app.search.base import SearchProvider
from app.search.deduplicator import SourceDeduplicator
from app.search.exceptions import AllSearchQueriesFailedError, SearchError
from app.search.query_generator import SearchQueryGenerator
from app.search.ranker import SourceRanker
from app.search.schemas import (
    MultiQuerySearchResponse,
    QueryExecutionStatus,
    SearchResult,
)


class MultiQuerySearchService:
    """Executes bounded multi-query searches with partial-failure resilience and ranking."""

    def __init__(
        self,
        *,
        provider: SearchProvider,
        query_generator: SearchQueryGenerator | None = None,
        deduplicator: SourceDeduplicator | None = None,
        ranker: SourceRanker | None = None,
        max_results_per_query: int = 10,
        max_total_results: int = 20,
        max_concurrent_queries: int = 3,
        timeout_seconds: float = 20.0,
    ) -> None:
        self._provider = provider
        self._query_generator = query_generator or SearchQueryGenerator()
        self._deduplicator = deduplicator or SourceDeduplicator()
        self._ranker = ranker or SourceRanker()
        self._max_results_per_query = max_results_per_query
        self._max_total_results = max_total_results
        self._max_concurrent_queries = max_concurrent_queries
        self._timeout_seconds = timeout_seconds

    async def execute_queries(
        self,
        raw_queries: list[str],
        *,
        max_results_per_query: int | None = None,
    ) -> MultiQuerySearchResponse:
        """Normalize queries, execute concurrently, deduplicate, and rank results."""
        prepared = self._query_generator.prepare_queries(raw_queries)
        if not prepared:
            raise SearchError(
                "At least one non-empty search query is required.",
                code="EMPTY_SEARCH_QUERIES",
                status_code=422,
                retryable=False,
            )

        per_query_limit = (
            min(max_results_per_query, self._max_results_per_query)
            if max_results_per_query is not None
            else self._max_results_per_query
        )

        query_strings = [item.query for item in prepared]
        query_start = time.perf_counter()
        outcomes = await self._provider.search_many(
            query_strings,
            max_results_per_query=per_query_limit,
            max_concurrency=self._max_concurrent_queries,
            timeout_seconds=self._timeout_seconds,
        )
        total_search_ms = round((time.perf_counter() - query_start) * 1000, 2)

        statuses: list[QueryExecutionStatus] = []
        raw_results: list[SearchResult] = []
        succeeded_queries = 0
        failed_errors: list[Exception] = []

        for item, (_, outcome) in zip(prepared, outcomes):
            if isinstance(outcome, Exception):
                failed_errors.append(outcome)
                err_code = outcome.code if isinstance(outcome, SearchError) else "SEARCH_QUERY_FAILED"
                err_msg = (
                    outcome.message
                    if isinstance(outcome, SearchError)
                    else "Search query failed."
                )
                statuses.append(
                    QueryExecutionStatus(
                        query_id=item.query_id,
                        query=item.query,
                        status="FAILED",
                        result_count=0,
                        latency_ms=round(total_search_ms / max(1, len(prepared)), 2),
                        error_code=err_code,
                        error_message=err_msg,
                    )
                )
            else:
                succeeded_queries += 1
                raw_results.extend(outcome)
                statuses.append(
                    QueryExecutionStatus(
                        query_id=item.query_id,
                        query=item.query,
                        status="SUCCEEDED",
                        result_count=len(outcome),
                        latency_ms=round(total_search_ms / max(1, len(prepared)), 2),
                    )
                )

        if succeeded_queries == 0:
            if len(failed_errors) == 1 and isinstance(failed_errors[0], SearchError):
                raise failed_errors[0]
            if failed_errors and all(
                isinstance(err, SearchError) and err.code == failed_errors[0].code
                for err in failed_errors
                if isinstance(failed_errors[0], SearchError)
            ):
                raise failed_errors[0]
            raise AllSearchQueriesFailedError(
                "All search queries failed across provider calls.",
                provider=self._provider.provider_name,
            )

        dedup_res = self._deduplicator.deduplicate(raw_results)

        rank_start = time.perf_counter()
        ranked = self._ranker.rank(
            dedup_res.unique_sources,
            queries=query_strings,
        )
        ranking_ms = round((time.perf_counter() - rank_start) * 1000, 2)

        bounded_sources = ranked[: self._max_total_results]

        return MultiQuerySearchResponse(
            provider=self._provider.provider_name,
            queries_executed=statuses,
            partial_failure=(len(failed_errors) > 0),
            total_raw_results=len(raw_results),
            unique_sources=bounded_sources,
            duplicate_count=dedup_res.duplicate_count,
            duplicate_groups=dedup_res.duplicate_groups,
            ranking_duration_ms=ranking_ms,
        )
