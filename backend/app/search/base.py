"""Abstract SearchProvider interface decoupling business logic from search vendors."""

from abc import ABC, abstractmethod
import asyncio

from app.search.schemas import SearchProviderHealth, SearchResult


class SearchProvider(ABC):
    """Provider-agnostic interface for normalized live web search."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Canonical provider name (e.g., 'tavily')."""

    @abstractmethod
    def health(self) -> SearchProviderHealth:
        """Return availability and configuration status without leaking secrets."""

    @abstractmethod
    async def search(
        self,
        query: str,
        *,
        max_results: int = 10,
        timeout_seconds: float | None = None,
    ) -> list[SearchResult]:
        """Execute one search query and return normalized SearchResult objects."""

    async def search_many(
        self,
        queries: list[str],
        *,
        max_results_per_query: int = 10,
        max_concurrency: int = 3,
        timeout_seconds: float | None = None,
    ) -> list[tuple[str, list[SearchResult] | Exception]]:
        """Execute multiple queries with bounded concurrency, preserving partial results."""
        semaphore = asyncio.Semaphore(max(1, max_concurrency))

        async def _run_one(query: str) -> tuple[str, list[SearchResult] | Exception]:
            async with semaphore:
                try:
                    results = await self.search(
                        query,
                        max_results=max_results_per_query,
                        timeout_seconds=timeout_seconds,
                    )
                    return query, results
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    return query, exc

        tasks = [asyncio.create_task(_run_one(q)) for q in queries]
        return list(await asyncio.gather(*tasks))

    async def close(self) -> None:
        """Release underlying HTTP client resources cleanly."""
        return None
