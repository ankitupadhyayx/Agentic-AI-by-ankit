"""Unit tests for Phase 4 search URL normalization, Tavily provider, dedup, and ranking."""

from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.search import (
    AllSearchQueriesFailedError,
    InvalidURLError,
    MultiQuerySearchService,
    RankingWeights,
    SearchAuthenticationError,
    SearchConfigurationError,
    SearchProvider,
    SearchProviderHealth,
    SearchQueryGenerator,
    SearchRateLimitError,
    SearchResponseValidationError,
    SearchResult,
    SearchTimeoutError,
    SearchUnavailableError,
    SourceDeduplicator,
    SourceRanker,
    TavilySearchProvider,
    URLCanonicalizer,
)


class _StubMultiQueryProvider(SearchProvider):
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[str] = []

    @property
    def provider_name(self) -> str:
        return "stub"

    def health(self) -> SearchProviderHealth:
        return SearchProviderHealth(
            provider="stub",
            enabled=True,
            configured=True,
            status="ready",
        )

    async def search(
        self,
        query: str,
        *,
        max_results: int = 10,
        search_depth: str = "basic",
        include_raw_content: bool = False,
        timeout_seconds: float | None = None,
    ) -> list[SearchResult]:
        self.calls.append(query)
        return await self._handler(query, max_results)


def _sample_result(
    *,
    title: str = "Sample Doc",
    url: str = "https://docs.python.org/3/library/asyncio.html",
    canonical_url: str | None = None,
    snippet: str = "Async IO reference guide.",
    domain: str = "docs.python.org",
    published_at: datetime | None = None,
    raw_score: float | None = 0.8,
    queries: list[str] | None = None,
    provider_rank: int = 1,
) -> SearchResult:
    canon = canonical_url or url
    return SearchResult(
        title=title,
        url=url,
        canonical_url=canon,
        snippet=snippet,
        published_at=published_at,
        domain=domain,
        provider="tavily",
        provider_rank=provider_rank,
        raw_score=raw_score,
        discovered_by_queries=queries or ["python asyncio"],
    )


def test_url_canonicalizer_normalizes_and_strips_tracking_params() -> None:
    canon = URLCanonicalizer()
    normalized, domain = canon.canonicalize(
        "HTTPS://Docs.Python.ORG:443/3/library/../library/asyncio.html"
        "?utm_source=x&fbclid=abc&page=2&lang=en#top-anchor"
    )
    assert domain == "docs.python.org"
    assert normalized == "https://docs.python.org/3/library/asyncio.html?lang=en&page=2"

    http_norm, http_dom = canon.canonicalize("http://Example.com:80/")
    assert http_dom == "example.com"
    assert http_norm == "http://example.com/"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "ftp://example.com/file",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://user:secret@example.com/path",
        "https://example.com/with space",
        "https:///missing-host",
    ],
)
def test_url_canonicalizer_rejects_invalid_urls(bad_url: str) -> None:
    canon = URLCanonicalizer()
    with pytest.raises(InvalidURLError):
        canon.canonicalize(bad_url)


def test_search_query_generator_normalizes_deduplicates_and_caps() -> None:
    gen = SearchQueryGenerator(max_queries=3)
    prepared = gen.prepare_queries(
        [
            "  ",
            "Python   async frameworks benchmark",
            "python async frameworks benchmark",
            "FastAPI vs Litestar async benchmark frameworks",  # distinct enough? Wait test near-dup:
            "Python async frameworks benchmark!",  # exact after tokens -> near duplicate
            "PostgreSQL indexing strategies",
            "SQLAlchemy async pooling best practices",
            "Extra query trimmed by limit",
        ]
    )
    assert len(prepared) == 3
    assert prepared[0].query == "Python async frameworks benchmark"
    assert [q.query_id for q in prepared] == ["q1", "q2", "q3"]


@pytest.mark.asyncio
async def test_tavily_provider_parses_results_and_handles_missing_dates() -> None:
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "query": "fastapi benchmarks",
                "results": [
                    {
                        "title": "FastAPI Performance",
                        "url": "https://fastapi.tiangolo.com/benchmarks/?utm_medium=social#perf",
                        "content": "FastAPI is one of the fastest Python frameworks.",
                        "score": 0.91,
                        "published_date": "2026-02-15T12:00:00Z",
                    },
                    {
                        "title": "No Date Entry",
                        "url": "https://example.org/guide",
                        "content": "Guide text.",
                        "score": 0.5,
                    },
                    {
                        "title": "Bad URL Ignored",
                        "url": "ftp://bad.example.com/resource",
                        "content": "Should be skipped cleanly.",
                    },
                ],
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = TavilySearchProvider(
            api_key="tvly-test-secret-1234",
            http_client=client,
        )
        health = provider.health()
        assert health.status == "ready"
        assert health.configured is True

        results = await provider.search("fastapi benchmarks", max_results=5)

    assert len(captured_requests) == 1
    assert captured_requests[0].headers["Authorization"] == "Bearer tvly-test-secret-1234"
    body = json.loads(captured_requests[0].content.decode("utf-8"))
    assert body["query"] == "fastapi benchmarks"
    assert body["max_results"] == 5

    assert len(results) == 2
    assert results[0].canonical_url == "https://fastapi.tiangolo.com/benchmarks"
    assert results[0].published_at == datetime(2026, 2, 15, 12, 0, tzinfo=timezone.utc)
    assert results[1].published_at is None


@pytest.mark.asyncio
async def test_tavily_provider_handles_empty_results() -> None:
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json={"results": []}))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = TavilySearchProvider(api_key="tvly-test-key", http_client=client)
        assert await provider.search("obscure topic") == []


@pytest.mark.asyncio
async def test_tavily_provider_configuration_and_error_mapping() -> None:
    unconfigured = TavilySearchProvider(api_key="your-tavily-api-key-here")
    assert unconfigured.health().status == "unconfigured"
    with pytest.raises(SearchConfigurationError):
        await unconfigured.search("test")

    disabled = TavilySearchProvider(api_key="tvly-valid", enabled=False)
    assert disabled.health().status == "disabled"
    with pytest.raises(SearchConfigurationError):
        await disabled.search("test")

    # 401 never retries
    auth_calls = 0

    def auth_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal auth_calls
        auth_calls += 1
        return httpx.Response(401, json={"error": "invalid api key"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(auth_handler)) as client:
        provider = TavilySearchProvider(
            api_key="tvly-bad",
            max_retries=2,
            retry_backoff_seconds=0.0,
            http_client=client,
        )
        with pytest.raises(SearchAuthenticationError) as exc_info:
            await provider.search("test")
        assert auth_calls == 1
        assert exc_info.value.retryable is False

    # 429 retries then succeeds on second call
    rl_calls = 0

    def rl_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal rl_calls
        rl_calls += 1
        if rl_calls == 1:
            return httpx.Response(429, json={"error": "rate limit"})
        return httpx.Response(200, json={"results": [{"url": "https://example.org/ok", "title": "OK"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(rl_handler)) as client:
        provider = TavilySearchProvider(
            api_key="tvly-ok",
            max_retries=1,
            retry_backoff_seconds=0.0,
            http_client=client,
        )
        recovered = await provider.search("test")
        assert rl_calls == 2
        assert len(recovered) == 1

    # Always 429 raises SearchRateLimitError
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(429))
    ) as client:
        provider = TavilySearchProvider(
            api_key="tvly-ok",
            max_retries=0,
            http_client=client,
        )
        with pytest.raises(SearchRateLimitError):
            await provider.search("test")

    # Always 503 raises SearchUnavailableError
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(503))
    ) as client:
        provider = TavilySearchProvider(
            api_key="tvly-ok",
            max_retries=0,
            http_client=client,
        )
        with pytest.raises(SearchUnavailableError):
            await provider.search("test")

    # Malformed JSON raises SearchResponseValidationError
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=b"not-json"))
    ) as client:
        provider = TavilySearchProvider(api_key="tvly-ok", http_client=client)
        with pytest.raises(SearchResponseValidationError):
            await provider.search("test")

    # Timeout raises SearchTimeoutError
    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        provider = TavilySearchProvider(
            api_key="tvly-ok",
            max_retries=0,
            http_client=client,
        )
        with pytest.raises(SearchTimeoutError):
            await provider.search("test")


def test_source_deduplicator_merges_canonical_and_provenance() -> None:
    dedup = SourceDeduplicator()
    r1 = _sample_result(
        title="Asyncio Documentation",
        url="https://docs.python.org/3/library/asyncio.html?utm_source=feed",
        canonical_url="https://docs.python.org/3/library/asyncio.html",
        snippet="Short snippet.",
        raw_score=0.6,
        queries=["python asyncio"],
    )
    r2 = _sample_result(
        title="Asyncio Documentation",
        url="https://docs.python.org/3/library/asyncio.html#event-loop",
        canonical_url="https://docs.python.org/3/library/asyncio.html",
        snippet="Comprehensive guide to Python asyncio event loops, tasks, and synchronization primitives.",
        raw_score=0.92,
        queries=["asyncio event loop"],
    )
    r3 = _sample_result(
        title="Different Page Same Domain",
        url="https://docs.python.org/3/library/concurrent.futures.html",
        canonical_url="https://docs.python.org/3/library/concurrent.futures.html",
        snippet="ThreadPoolExecutor and ProcessPoolExecutor documentation.",
        queries=["python concurrency"],
    )

    outcome = dedup.deduplicate([r1, r2, r3])
    assert outcome.duplicate_count == 1
    assert len(outcome.unique_sources) == 2
    assert len(outcome.duplicate_groups) == 1
    assert outcome.duplicate_groups[0].reasons == ["canonical_url_match"]

    merged = outcome.unique_sources[0]
    assert merged.discovered_by_queries == ["python asyncio", "asyncio event loop"]
    assert merged.raw_score == 0.92
    assert "Comprehensive guide" in merged.snippet


def test_source_ranker_explainable_scoring_freshness_quality_and_diversity() -> None:
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    ranker = SourceRanker()

    strong_gov = _sample_result(
        title="FastAPI Async Architecture Benchmarks",
        url="https://docs.python.org/async-benchmarks",
        snippet="Official documentation benchmark comparing async Python web frameworks latency throughput.",
        domain="docs.python.org",
        published_at=now - timedelta(days=10),
        raw_score=0.70,
        queries=["fastapi async benchmarks", "python web frameworks"],
    )
    second_same_domain = _sample_result(
        title="FastAPI Async Architecture Benchmarks Part 2",
        url="https://docs.python.org/async-benchmarks-2",
        snippet="Official documentation benchmark comparing async Python web frameworks latency throughput.",
        domain="docs.python.org",
        published_at=now - timedelta(days=10),
        raw_score=0.70,
        queries=["fastapi async benchmarks", "python web frameworks"],
    )
    low_quality_blog = _sample_result(
        title="Unrelated Celebrity News",
        url="https://medium.com/random-post",
        snippet="Totally unrelated content.",
        domain="medium.com",
        published_at=now - timedelta(days=900),
        raw_score=0.99,  # Raw score alone must not trick ranker!
        queries=["fastapi async benchmarks"],
    )
    no_date_edu = _sample_result(
        title="Async Python Systems Paper",
        url="https://cs.stanford.edu/async-python",
        snippet="Academic benchmark of async Python runtimes.",
        domain="cs.stanford.edu",
        published_at=None,
        raw_score=0.65,
        queries=["fastapi async benchmarks"],
    )

    ranked = ranker.rank(
        [low_quality_blog, no_date_edu, strong_gov, second_same_domain],
        queries=["fastapi async benchmarks", "python web frameworks"],
        reference_time=now,
    )

    assert ranked[0].canonical_url == strong_gov.canonical_url
    assert ranked[-1].canonical_url == low_quality_blog.canonical_url
    assert "score_breakdown" in ranked[0].metadata
    assert ranked[0].final_score > ranked[1].final_score
    # Diversity score dampens repeated second result from docs.python.org
    same_domain_hits = [r for r in ranked if r.domain == "docs.python.org"]
    assert same_domain_hits[0].diversity_score == 1.0
    assert same_domain_hits[1].diversity_score < 1.0
    # Missing published_at gets neutral freshness rather than 0 or crash
    edu_hit = next(r for r in ranked if r.domain == "cs.stanford.edu")
    assert edu_hit.freshness_score == 0.5


def test_ranking_weights_and_settings_validation() -> None:
    with pytest.raises(ValidationError):
        RankingWeights(relevance=0.5, freshness=0.5, quality=0.5, diversity=0.5)

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            SOURCE_RANKING_RELEVANCE_WEIGHT=0.8,
            SOURCE_RANKING_FRESHNESS_WEIGHT=0.2,
            SOURCE_RANKING_QUALITY_WEIGHT=0.2,
            SOURCE_RANKING_DIVERSITY_WEIGHT=0.1,
        )


@pytest.mark.asyncio
async def test_multi_query_search_service_handles_partial_and_total_failures() -> None:
    async def partial_handler(query: str, _max_results: int) -> list[SearchResult]:
        if "fail" in query:
            raise SearchUnavailableError("Temporary glitch")
        return [
            _sample_result(
                title="Kubernetes Security Hardening",
                url="https://kubernetes.io/docs/concepts/security/",
                snippet="Kubernetes security best practices.",
                domain="kubernetes.io",
                queries=[query],
            )
        ]

    svc = MultiQuerySearchService(provider=_StubMultiQueryProvider(partial_handler))
    res = await svc.execute_queries(["kubernetes security", "this query will fail"])
    assert res.partial_failure is True
    assert len(res.unique_sources) == 1
    assert any(q.status == "FAILED" for q in res.queries_executed)
    assert any(q.status == "SUCCEEDED" for q in res.queries_executed)

    # All failing raises
    async def all_fail_handler(query: str, _max_results: int) -> list[SearchResult]:
        if "first" in query:
            raise SearchTimeoutError(timeout_seconds=1.0)
        raise SearchUnavailableError("down")

    svc_fail = MultiQuerySearchService(provider=_StubMultiQueryProvider(all_fail_handler))
    with pytest.raises(AllSearchQueriesFailedError):
        await svc_fail.execute_queries(["first query", "second query"])
