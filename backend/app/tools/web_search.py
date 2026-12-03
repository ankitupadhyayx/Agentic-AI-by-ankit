"""Allowlisted WebSearchTool backed by MultiQuerySearchService."""

import time
from typing import Any

from app.search.exceptions import (
    SearchAuthenticationError,
    SearchConfigurationError,
    SearchError,
    SearchTimeoutError,
)
from app.search.search_service import MultiQuerySearchService
from app.tools.base import BaseTool
from app.tools.exceptions import (
    ToolDisabledError,
    ToolExecutionError,
    ToolInputValidationError,
    ToolTimeoutError,
)
from app.tools.schemas import WebSearchInput, WebSearchOutput


class WebSearchTool(BaseTool[WebSearchInput, WebSearchOutput]):
    """Registered web_search tool running multi-query retrieval, dedup, and ranking."""

    def __init__(
        self,
        *,
        search_service: MultiQuerySearchService,
        enabled: bool = True,
        timeout_seconds: float = 25.0,
        max_queries_per_task: int = 5,
        max_results_per_query: int = 10,
    ) -> None:
        self._search_service = search_service
        self._enabled = enabled
        self._timeout_seconds = timeout_seconds
        self._max_queries_per_task = max_queries_per_task
        self._max_results_per_query = max_results_per_query

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def description(self) -> str:
        return (
            "Search the public web with 1 to 5 focused queries, returning deduplicated "
            "and relevance-ranked authoritative source URLs with snippets."
        )

    @property
    def input_description(self) -> str:
        return (
            'Parameters: {"query": "<primary search query>"} or '
            '{"queries": "<query 1>\\n<query 2>"}, optional "max_results_per_query" (1-20).'
        )

    @property
    def output_description(self) -> str:
        return (
            "Structured search results containing ranked unique sources, per-query execution "
            "status, and deduplication telemetry."
        )

    @property
    def input_schema(self) -> type[WebSearchInput]:
        return WebSearchInput

    @property
    def output_schema(self) -> type[WebSearchOutput]:
        return WebSearchOutput

    @property
    def timeout_seconds(self) -> float:
        return self._timeout_seconds

    @property
    def enabled(self) -> bool:
        return self._enabled

    def validate_input(self, raw_input: dict[str, Any] | WebSearchInput) -> WebSearchInput:
        parsed = super().validate_input(raw_input)
        if len(parsed.queries) > self._max_queries_per_task:
            raise ToolInputValidationError(
                self.name,
                f"Exceeded maximum of {self._max_queries_per_task} queries per web_search task.",
            )
        return parsed

    async def _execute(self, parsed_input: WebSearchInput) -> WebSearchOutput:
        if not self._enabled:
            raise ToolDisabledError(self.name)

        if len(parsed_input.queries) > self._max_queries_per_task:
            raise ToolInputValidationError(
                self.name,
                f"Exceeded maximum of {self._max_queries_per_task} queries per web_search task.",
            )

        effective_per_query = min(parsed_input.max_results_per_query, self._max_results_per_query)
        start = time.perf_counter()

        try:
            response = await self._search_service.execute_queries(
                parsed_input.queries,
                max_results_per_query=effective_per_query,
            )
        except SearchTimeoutError as exc:
            raise ToolTimeoutError(self.name, self._timeout_seconds) from exc
        except SearchConfigurationError as exc:
            if "disabled" in exc.message.lower():
                raise ToolDisabledError(self.name) from exc
            raise ToolExecutionError(
                self.name,
                exc.message,
                retryable=False,
                code=exc.code,
            ) from exc
        except SearchAuthenticationError as exc:
            raise ToolExecutionError(
                self.name,
                exc.message,
                retryable=False,
                code=exc.code,
            ) from exc
        except SearchError as exc:
            if exc.code == "EMPTY_SEARCH_QUERIES":
                raise ToolInputValidationError(self.name, exc.message) from exc
            raise ToolExecutionError(
                self.name,
                exc.message,
                retryable=exc.retryable,
                code=exc.code,
            ) from exc

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return WebSearchOutput(
            provider=response.provider,
            queries_executed=response.queries_executed,
            partial_failure=response.partial_failure,
            total_raw_results=response.total_raw_results,
            unique_sources_count=len(response.unique_sources),
            duplicate_count=response.duplicate_count,
            sources=response.unique_sources,
            duration_ms=elapsed_ms,
        )
