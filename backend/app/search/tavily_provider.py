"""Tavily REST API implementation of SearchProvider using async HTTPX."""

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import time
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.search.base import SearchProvider
from app.search.exceptions import (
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
from app.search.schemas import SearchProviderHealth, SearchResult

_TAVILY_SEARCH_ENDPOINT = "https://api.tavily.com/search"
_PLACEHOLDER_KEYS = frozenset({"your-tavily-api-key-here", "changeme", "placeholder"})


class _TavilyRawResultItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = None
    url: str
    content: str | None = None
    score: float | None = None
    published_date: str | None = None


class _TavilyRawResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str | None = None
    results: list[_TavilyRawResultItem] = Field(default_factory=list)


def parse_optional_datetime(raw_value: str | None) -> datetime | None:
    """Parse ISO-8601 or RFC-2822 dates safely into UTC; never invent missing dates."""
    if not raw_value or not isinstance(raw_value, str):
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    try:
        iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
        dt = datetime.fromisoformat(iso_candidate)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


class TavilySearchProvider(SearchProvider):
    """SearchProvider implementation integrating the Tavily POST /search REST API."""

    def __init__(
        self,
        *,
        api_key: str | None,
        enabled: bool = True,
        timeout_seconds: float = 20.0,
        max_retries: int = 1,
        retry_backoff_seconds: float = 0.5,
        http_client: httpx.AsyncClient | None = None,
        canonicalizer: URLCanonicalizer | None = None,
    ) -> None:
        self._api_key = api_key.strip() if isinstance(api_key, str) else None
        self._enabled = enabled
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds
        self._client = http_client
        self._owns_client = http_client is None
        self._canonicalizer = canonicalizer or URLCanonicalizer()

    @property
    def provider_name(self) -> str:
        return "tavily"

    def _is_configured(self) -> bool:
        return bool(self._api_key and self._api_key.lower() not in _PLACEHOLDER_KEYS)

    def health(self) -> SearchProviderHealth:
        if not self._enabled:
            return SearchProviderHealth(
                provider=self.provider_name,
                enabled=False,
                configured=self._is_configured(),
                status="disabled",
            )
        configured = self._is_configured()
        return SearchProviderHealth(
            provider=self.provider_name,
            enabled=True,
            configured=configured,
            status="ready" if configured else "unconfigured",
        )

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout_seconds),
                trust_env=False,
                follow_redirects=False,
            )
        return self._client

    async def search(
        self,
        query: str,
        *,
        max_results: int = 10,
        timeout_seconds: float | None = None,
    ) -> list[SearchResult]:
        if not self._enabled:
            raise SearchConfigurationError(
                "Tavily search provider is disabled.",
                provider=self.provider_name,
            )
        if not self._is_configured():
            raise SearchConfigurationError(
                "Tavily API key is not configured.",
                provider=self.provider_name,
            )

        cleaned_query = query.strip()
        if not cleaned_query:
            return []

        effective_timeout = timeout_seconds or self._timeout_seconds
        client = self._get_client()
        payload = {
            "query": cleaned_query,
            "max_results": max_results,
            "search_depth": "basic",
            "include_answer": False,
            "include_raw_content": False,
            "include_published_date": True,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }

        last_error: SearchError | None = None
        for attempt in range(self._max_retries + 1):
            start = time.perf_counter()
            try:
                response = await asyncio.wait_for(
                    client.post(
                        _TAVILY_SEARCH_ENDPOINT,
                        json=payload,
                        headers=headers,
                        timeout=effective_timeout,
                    ),
                    timeout=effective_timeout,
                )
                return self._parse_response(response, query=cleaned_query)
            except (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException) as exc:
                last_error = SearchTimeoutError(
                    provider=self.provider_name,
                    timeout_seconds=effective_timeout,
                )
                if attempt >= self._max_retries:
                    raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = SearchUnavailableError(
                    "Network error communicating with Tavily search API.",
                    provider=self.provider_name,
                )
                if attempt >= self._max_retries:
                    raise last_error from exc
            except SearchError as exc:
                if not exc.retryable or attempt >= self._max_retries:
                    raise
                last_error = exc

            if self._retry_backoff_seconds > 0:
                await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))

        assert last_error is not None
        raise last_error

    def _parse_response(self, response: httpx.Response, *, query: str) -> list[SearchResult]:
        status = response.status_code
        if status in (401, 403):
            raise SearchAuthenticationError(provider=self.provider_name)
        if status == 429:
            raise SearchRateLimitError(provider=self.provider_name)
        if status >= 500:
            raise SearchUnavailableError(
                f"Tavily upstream error (HTTP {status}).",
                provider=self.provider_name,
            )
        if status >= 400:
            raise SearchResponseValidationError(
                f"Tavily rejected search request (HTTP {status}).",
                provider=self.provider_name,
            )

        try:
            body: Any = response.json()
        except ValueError as exc:
            raise SearchResponseValidationError(
                "Tavily returned invalid JSON.",
                provider=self.provider_name,
            ) from exc

        if not isinstance(body, dict) or "results" not in body or not isinstance(body["results"], list):
            raise SearchResponseValidationError(
                "Tavily JSON payload missing 'results' list.",
                provider=self.provider_name,
            )

        try:
            parsed = _TavilyRawResponse.model_validate(body)
        except ValidationError as exc:
            raise SearchResponseValidationError(
                "Tavily search result items failed schema validation.",
                provider=self.provider_name,
            ) from exc

        now = datetime.now(timezone.utc)
        normalized_results: list[SearchResult] = []
        for idx, item in enumerate(parsed.results, start=1):
            try:
                canonical_url, domain = self._canonicalizer.canonicalize(item.url)
            except InvalidURLError:
                continue

            title = (item.title or "").strip() or domain
            snippet = (item.content or "").strip()[:4000]
            published_at = parse_optional_datetime(item.published_date)

            normalized_results.append(
                SearchResult(
                    title=title[:500],
                    url=item.url.strip()[:2048],
                    canonical_url=canonical_url,
                    snippet=snippet,
                    published_at=published_at,
                    retrieved_at=now,
                    domain=domain,
                    provider=self.provider_name,
                    provider_rank=idx,
                    raw_score=item.score,
                    discovered_by_queries=[query],
                    metadata={},
                )
            )
        return normalized_results

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
