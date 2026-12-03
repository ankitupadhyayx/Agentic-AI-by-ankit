"""Unit tests for Phase 4 WebSearchTool, ContentExtractionTool, ToolRegistry, and PlanValidator."""

import httpx
import pytest

from app.extraction import SafeContentExtractor, SafeDNSResolver, SSRFURLValidator
from app.planning.schemas import ResearchPlan, ResearchTask, TaskType
from app.planning.validator import PlanValidationLimits, PlanValidator
from app.planning.exceptions import PlanValidationError
from app.search import (
    MultiQuerySearchService,
    SearchProvider,
    SearchProviderHealth,
    SearchResult,
    SearchTimeoutError,
    TavilySearchProvider,
)
from app.tools import (
    CalculatorTool,
    ContentExtractionTool,
    ToolDisabledError,
    ToolExecutionError,
    ToolInputValidationError,
    ToolRegistry,
    ToolTimeoutError,
    WebSearchTool,
)


class _DummySearchProvider(SearchProvider):
    def __init__(self, *, mode: str = "ok") -> None:
        self._mode = mode

    @property
    def provider_name(self) -> str:
        return "dummy"

    def health(self) -> SearchProviderHealth:
        return SearchProviderHealth(
            provider="dummy",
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
        if self._mode == "timeout":
            raise SearchTimeoutError(provider="dummy", timeout_seconds=1.0)
        return [
            SearchResult(
                title=f"Result for {query}",
                url="https://docs.python.org/3/",
                canonical_url="https://docs.python.org/3/",
                snippet=f"Documentation matching {query}",
                domain="docs.python.org",
                provider="dummy",
                discovered_by_queries=[query],
            )
        ]


def _make_safe_extractor(mode: str = "ok") -> SafeContentExtractor:
    validator = SSRFURLValidator()

    async def lookup(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    resolver = SafeDNSResolver(url_validator=validator, lookup_fn=lookup)

    def handle(request: httpx.Request) -> httpx.Response:
        if mode == "timeout":
            raise httpx.ReadTimeout("timed out")
        if request.url.path == "/fail":
            return httpx.Response(404)
        return httpx.Response(
            200,
            text="<html><head><title>Python Docs</title></head><body><main><p>Official Python 3 asyncio reference guide with comprehensive examples.</p></main></body></html>",
            headers={"Content-Type": "text/html"},
        )

    return SafeContentExtractor(
        dns_resolver=resolver,
        timeout_seconds=2.0,
        transport_factory=lambda _t: httpx.MockTransport(handle),
    )


@pytest.mark.asyncio
async def test_web_search_tool_registration_coercion_and_errors() -> None:
    svc = MultiQuerySearchService(provider=_DummySearchProvider())
    tool = WebSearchTool(search_service=svc, max_queries_per_task=3)

    registry = ToolRegistry()
    registry.register(CalculatorTool())
    registry.register(tool)

    caps = registry.list_capabilities()
    names = {c.name for c in caps}
    assert {"calculator", "web_search"}.issubset(names)

    # Scalar query string & multi-line queries string (Gemini ToolParameterEntry style)
    out_single = await registry.execute_tool("web_search", {"query": "python asyncio guide"})
    assert out_single.unique_sources_count == 1
    assert out_single.sources[0].canonical_url == "https://docs.python.org/3/"

    out_multi = await registry.execute_tool(
        "web_search",
        {"queries": "python asyncio\nfastapi architecture"},
    )
    assert len(out_multi.queries_executed) == 2

    # Exceeding max_queries_per_task fails input validation
    with pytest.raises(ToolInputValidationError):
        await registry.execute_tool(
            "web_search",
            {"queries": ["q1 alpha", "q2 beta", "q3 gamma", "q4 delta"]},
        )

    # Empty queries fails validation
    with pytest.raises(ToolInputValidationError):
        await registry.execute_tool("web_search", {"queries": "   "})

    # Timeout raises ToolTimeoutError
    timeout_tool = WebSearchTool(
        search_service=MultiQuerySearchService(provider=_DummySearchProvider(mode="timeout"))
    )
    with pytest.raises(ToolTimeoutError):
        await timeout_tool.execute({"queries": ["python timeout test"]})

    # Unconfigured Tavily provider propagates non-retryable ToolExecutionError
    unconfigured_tool = WebSearchTool(
        search_service=MultiQuerySearchService(provider=TavilySearchProvider(api_key=None))
    )
    with pytest.raises(ToolExecutionError) as exc_info:
        await unconfigured_tool.execute({"query": "python test"})
    assert exc_info.value.retryable is False

    # Disabled tool raises ToolDisabledError
    disabled_tool = WebSearchTool(search_service=svc, enabled=False)
    with pytest.raises(ToolDisabledError):
        await disabled_tool.execute({"query": "python test"})


@pytest.mark.asyncio
async def test_content_extraction_tool_ssrf_partial_failure_and_execution_sources_flag() -> None:
    extractor = _make_safe_extractor()
    tool = ContentExtractionTool(extractor=extractor, max_urls_per_task=4)

    # Single URL string (scalar ToolParameterEntry style)
    out_ok = await tool.execute({"url": "https://public.example.com/docs"})
    assert out_ok.extracted_count == 1
    assert out_ok.failed_count == 0
    assert out_ok.items[0].content is not None
    assert out_ok.items[0].content.title == "Python Docs"

    # Partial failure (1 good + 1 404) preserves extracted item
    out_partial = await tool.execute(
        {
            "urls": [
                "https://public.example.com/docs",
                "https://public.example.com/fail",
            ]
        }
    )
    assert out_partial.extracted_count == 1
    assert out_partial.failed_count == 1
    assert out_partial.partial_failure is True

    # All-SSRF target URLs fail strictly with ToolInputValidationError
    with pytest.raises(ToolInputValidationError):
        await tool.execute({"urls": ["http://127.0.0.1/admin"]})

    # Missing URLs with use_execution_sources=False fails validation
    with pytest.raises(ToolInputValidationError):
        await tool.execute({"use_execution_sources": False})

    # use_execution_sources=True validates cleanly with empty urls
    validated = tool.validate_input({"use_execution_sources": True, "max_urls": 3})
    assert validated.use_execution_sources is True
    empty_run = await tool.execute({"use_execution_sources": True})
    assert empty_run.total_requested == 0

    # Timeout raises ToolTimeoutError
    timeout_tool = ContentExtractionTool(extractor=_make_safe_extractor(mode="timeout"))
    with pytest.raises(ToolTimeoutError):
        await timeout_tool.execute({"url": "https://public.example.com/slow"})


def test_plan_validator_accepts_phase4_search_and_extraction_tasks() -> None:
    registry = ToolRegistry()
    registry.register(CalculatorTool())
    registry.register(
        WebSearchTool(search_service=MultiQuerySearchService(provider=_DummySearchProvider()))
    )
    registry.register(ContentExtractionTool(extractor=_make_safe_extractor()))

    validator = PlanValidator(tool_registry=registry, limits=PlanValidationLimits())

    valid_plan = ResearchPlan(
        objective="Research asyncio structured concurrency",
        summary="Search then extract then synthesize",
        tasks=[
            ResearchTask(
                task_id="t1",
                title="Web search",
                description="Run multi-query search",
                task_type=TaskType.WEB_SEARCH,
                assigned_tool="web_search",
                dependencies=[],
                input_parameters={"queries": "python taskgroup\nasyncio structured concurrency"},
                expected_output="Ranked URLs",
            ),
            ResearchTask(
                task_id="t2",
                title="Extract top articles",
                description="Extract content from discovered URLs",
                task_type=TaskType.CONTENT_EXTRACTION,
                assigned_tool="content_extract",
                dependencies=["t1"],
                input_parameters={"use_execution_sources": True, "max_urls": 4},
                expected_output="Clean extracted texts",
            ),
            ResearchTask(
                task_id="t3",
                title="Synthesize findings",
                description="Review findings",
                task_type=TaskType.SYNTHESIS,
                assigned_tool=None,
                dependencies=["t2"],
                input_parameters={},
                expected_output="Executive summary",
            ),
        ],
        estimated_task_count=3,
    )
    graph = validator.validate(valid_plan)
    assert graph.max_depth() == 3

    # Mismatched tool on WEB_SEARCH task is rejected
    bad_plan = ResearchPlan(
        objective="Bad tool test",
        summary="Mismatch",
        tasks=[
            ResearchTask(
                task_id="t1",
                title="Web search without web_search tool",
                description="Missing tool",
                task_type=TaskType.WEB_SEARCH,
                assigned_tool=None,
                dependencies=[],
                input_parameters={},
                expected_output="None",
            )
        ],
        estimated_task_count=1,
    )
    with pytest.raises(PlanValidationError):
        validator.validate(bad_plan)
