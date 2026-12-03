"""End-to-end FastAPI integration tests for Phase 4 search, extraction, and source APIs."""

from pathlib import Path
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx

from app.classification.schemas import IntentCategory, LLMClassificationPayload
from app.core.config import Settings
from app.evidence.schemas import (
    ClaimCategory,
    ClaimImportance,
    ClaimRelationStance,
    ClaimSupportStatus,
    LLMClaimEvidenceRef,
    LLMClaimExtractionPayload,
    LLMConflictAnalysisPayload,
    LLMEvidenceSelectionPayload,
    LLMExtractedClaimItem,
    LLMReportFindingItem,
    LLMReportSectionItem,
    LLMReportSynthesisPayload,
)
from app.extraction import ResolvedTarget, SSRFURLValidator, SafeContentExtractor, SafeDNSResolver
from app.llm.base import LLMProvider
from app.llm.schemas import LLMResponse, StructuredGenerationRequest, TokenUsage
from app.main import create_app
from app.persistence.database import Base
from app.planning.schemas import (
    ComplexityLevel,
    ExecutionStrategy,
    LLMResearchPlanPayload,
    LLMResearchTaskPayload,
    TaskType,
)
from app.search import TavilySearchProvider

_FAKE_TAVILY_KEY = "tvly-super-secret-integration-key-999"


class ScriptedPhase4LLM(LLMProvider):
    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return "mock-gemini-p4"

    async def generate_structured(
        self, request: StructuredGenerationRequest, response_schema: type
    ):
        if response_schema is LLMClassificationPayload:
            return LLMResponse[LLMClassificationPayload](
                parsed=LLMClassificationPayload(
                    intent=IntentCategory.RESEARCH,
                    confidence=0.96,
                    reason_code="RESEARCH_INTENT",
                    requires_clarification=False,
                    user_response="Eligible for live web research.",
                    research_allowed=True,
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=8.0,
                token_usage=TokenUsage(prompt_tokens=40, completion_tokens=15, total_tokens=55),
            )

        if response_schema is LLMEvidenceSelectionPayload:
            return LLMResponse[LLMEvidenceSelectionPayload](
                parsed=LLMEvidenceSelectionPayload(selected_passages=[]),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=5.0,
            )

        if response_schema is LLMClaimExtractionPayload:
            return LLMResponse[LLMClaimExtractionPayload](
                parsed=LLMClaimExtractionPayload(
                    claims=[
                        LLMExtractedClaimItem(
                            claim_text="FastAPI leverages Starlette and ASGI for high throughput async Python services.",
                            claim_category=ClaimCategory.FACTUAL,
                            importance=ClaimImportance.HIGH,
                            evidence_links=[
                                LLMClaimEvidenceRef(
                                    evidence_ref="EV_1",
                                    stance=ClaimRelationStance.SUPPORTS,
                                    relevance_score=0.92,
                                    rationale_summary="Direct statement from official documentation.",
                                )
                            ],
                        )
                    ]
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=10.0,
            )

        if response_schema is LLMConflictAnalysisPayload:
            return LLMResponse[LLMConflictAnalysisPayload](
                parsed=LLMConflictAnalysisPayload(conflicts=[]),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=5.0,
            )

        if response_schema is LLMReportSynthesisPayload:
            return LLMResponse[LLMReportSynthesisPayload](
                parsed=LLMReportSynthesisPayload(
                    title="Python Async Frameworks Performance Report",
                    executive_summary="Evidence confirms FastAPI uses Starlette and ASGI for async workloads.",
                    research_objectives=["Analyze Python async frameworks performance and architecture"],
                    research_methodology="Executed web search, SSRF-safe extraction, and evidence validation.",
                    key_findings=[
                        LLMReportFindingItem(
                            statement="FastAPI leverages Starlette and ASGI for high throughput async Python services.",
                            claim_refs=["CL_1"],
                            evidence_refs=["EV_1"],
                            support_status=ClaimSupportStatus.SUPPORTED,
                        )
                    ],
                    detailed_analysis=[
                        LLMReportSectionItem(
                            heading="Framework Architecture",
                            content="FastAPI builds upon Starlette and ASGI according to retrieved official documentation.",
                            claim_refs=["CL_1"],
                            evidence_refs=["EV_1"],
                            is_interpretation=False,
                        )
                    ],
                    evidence_limitations=["One third-party link returned HTTP 404 during extraction."],
                    conclusion="Retrieved official sources substantiate Starlette/ASGI architecture with high directness.",
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=15.0,
            )

        return LLMResponse[LLMResearchPlanPayload](
            parsed=LLMResearchPlanPayload(
                objective="Research Python async frameworks performance and architecture",
                summary="Search public web, extract top sources, and prepare synthesis",
                tasks=[
                    LLMResearchTaskPayload(
                        task_id="search_step",
                        title="Search public documentation and benchmarks",
                        description="Run multi-query web search via Tavily",
                        task_type=TaskType.WEB_SEARCH,
                        assigned_tool="web_search",
                        dependencies=[],
                        input_parameters=[
                            {
                                "key": "queries",
                                "value": "python async frameworks performance\nfastapi architecture guide",
                            },
                            {"key": "max_results_per_query", "value": 5},
                        ],
                        expected_output="Ranked deduplicated search results",
                    ),
                    LLMResearchTaskPayload(
                        task_id="extract_step",
                        title="Extract top ranked pages safely",
                        description="Fetch readable content from discovered execution URLs",
                        task_type=TaskType.CONTENT_EXTRACTION,
                        assigned_tool="content_extract",
                        dependencies=["search_step"],
                        input_parameters=[
                            {"key": "use_execution_sources", "value": True},
                            {"key": "max_urls", "value": 5},
                        ],
                        expected_output="Extracted readable article bodies",
                    ),
                    LLMResearchTaskPayload(
                        task_id="synthesize_step",
                        title="Synthesize findings",
                        description="Review extracted evidence",
                        task_type=TaskType.SYNTHESIS,
                        assigned_tool=None,
                        dependencies=["extract_step"],
                        input_parameters=[],
                        expected_output="Structured findings summary",
                    ),
                ],
                execution_strategy=ExecutionStrategy.DAG_PARALLEL,
                estimated_complexity=ComplexityLevel.MEDIUM,
            ),
            provider=self.provider_name,
            model=self.model_name,
            latency_ms=15.0,
            token_usage=TokenUsage(prompt_tokens=120, completion_tokens=70, total_tokens=190),
        )


def _create_phase4_app(tmp_path: Path):
    db_file = tmp_path / "phase4_api.db"
    settings = Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{db_file}",
        GEMINI_ENABLED=True,
        GEMINI_API_KEY="gemini-test-key",
        GEMINI_MODEL="mock-gemini-p4",
        TAVILY_ENABLED=True,
        TAVILY_API_KEY=_FAKE_TAVILY_KEY,
        LOG_LEVEL="WARNING",
    )

    def tavily_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "FastAPI Official Performance Guide",
                        "url": "https://fastapi.tiangolo.com/async/?utm_source=tavily",
                        "content": "FastAPI async frameworks performance architecture guide with ASGI benchmarks.",
                        "score": 0.94,
                        "published_date": "2026-03-10T10:00:00Z",
                    },
                    {
                        "title": "Python Docs AsyncIO Reference",
                        "url": "https://docs.python.org/3/library/asyncio.html",
                        "content": "Official Python asyncio documentation and event loop internals.",
                        "score": 0.88,
                        "published_date": "2026-02-01T00:00:00Z",
                    },
                    {
                        "title": "Unreachable Blog Post",
                        "url": "https://blog.example.org/broken-article",
                        "content": "Broken page that fails HTTP extraction.",
                        "score": 0.45,
                    },
                ]
            },
        )

    tavily_client = httpx.AsyncClient(transport=httpx.MockTransport(tavily_handler))
    mock_search_provider = TavilySearchProvider(
        api_key=_FAKE_TAVILY_KEY,
        http_client=tavily_client,
    )

    validator = SSRFURLValidator()

    async def public_dns(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    resolver = SafeDNSResolver(url_validator=validator, lookup_fn=public_dns)

    def extractor_transport(_target: ResolvedTarget) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            if host == "fastapi.tiangolo.com":
                return httpx.Response(
                    200,
                    text=(
                        "<html><head><title>FastAPI Async Guide</title>"
                        '<meta name="author" content="Tiangolo Team" />'
                        '<meta name="description" content="ASGI concurrency guide." />'
                        "<script>evil()</script></head>"
                        "<body><main><h1>FastAPI Async</h1>"
                        "<p>FastAPI leverages Starlette and ASGI for high throughput async Python services.</p>"
                        "</main></body></html>"
                    ),
                    headers={"Content-Type": "text/html"},
                )
            if host == "docs.python.org":
                return httpx.Response(
                    200,
                    text=(
                        "<html><head><title>AsyncIO Documentation</title></head>"
                        "<body><main><p>Coroutines, TaskGroups, and streams form Python asyncio.</p></main></body></html>"
                    ),
                    headers={"Content-Type": "text/html"},
                )
            return httpx.Response(404)

        return httpx.MockTransport(handle)

    mock_extractor = SafeContentExtractor(
        dns_resolver=resolver,
        transport_factory=extractor_transport,
    )

    app = create_app(
        settings=settings,
        llm_provider=ScriptedPhase4LLM(),
        search_provider=mock_search_provider,
        content_extractor=mock_extractor,
    )
    Base.metadata.create_all(app.state.db_manager.engine)
    return app


def _wait_for_completion(client: TestClient, execution_id: str, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/research/{execution_id}", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in {"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"}:
            return body
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for Phase 4 research execution completion.")


def test_phase4_e2e_search_extraction_sources_api_filtering_and_security(
    tmp_path: Path,
) -> None:
    app = _create_phase4_app(tmp_path)
    owner_headers = {"X-Session-Token": "phase4-owner-secret"}

    with TestClient(app) as client:
        start_resp = client.post(
            "/api/v1/research",
            json={"message": "Research Python async frameworks performance and architecture"},
            headers=owner_headers,
        )
        assert start_resp.status_code == 202
        exec_id = start_resp.json()["execution_id"]

        final_status = _wait_for_completion(client, exec_id, owner_headers)
        assert final_status["status"] == "COMPLETED"

        # Verify audit events recorded SOURCES_DISCOVERED and CONTENT_EXTRACTED
        events_resp = client.get(
            f"/api/v1/research/{exec_id}/events?limit=50",
            headers=owner_headers,
        )
        assert events_resp.status_code == 200
        events_payload = events_resp.json()
        event_types = {ev["event_type"] for ev in events_payload["events"]}
        assert {"SOURCES_DISCOVERED", "CONTENT_EXTRACTED"}.issubset(event_types)
        assert _FAKE_TAVILY_KEY not in events_resp.text

        # Query all sources (deduplicated across 2 queries -> 3 unique URLs!)
        sources_resp = client.get(
            f"/api/v1/research/{exec_id}/sources",
            headers=owner_headers,
        )
        assert sources_resp.status_code == 200
        assert _FAKE_TAVILY_KEY not in sources_resp.text
        sources_data = sources_resp.json()
        assert sources_data["pagination"]["total"] == 3
        items = sources_data["sources"]
        assert len(items) == 3

        # Top source was deduplicated across both queries cleanly
        top = items[0]
        assert len(top["discovered_by_queries"]) == 2
        assert top["scores"]["final_score"] >= items[1]["scores"]["final_score"]
        extracted_items = [s for s in items if s["extraction_status"] == "EXTRACTED"]
        failed_items = [s for s in items if s["extraction_status"] == "FAILED"]
        assert len(extracted_items) == 2
        assert len(failed_items) == 1

        # Filter by extraction_status & domain & pagination
        filtered_resp = client.get(
            f"/api/v1/research/{exec_id}/sources"
            "?extraction_status=EXTRACTED&domain=fastapi.tiangolo.com&limit=1&offset=0",
            headers=owner_headers,
        )
        assert filtered_resp.status_code == 200
        filtered = filtered_resp.json()
        assert filtered["pagination"]["total"] == 1
        assert filtered["sources"][0]["domain"] == "fastapi.tiangolo.com"
        assert filtered["sources"][0]["has_extracted_text"] is True

        # Fetch source detail by source_id
        detail_id = filtered["sources"][0]["source_id"]
        detail_resp = client.get(
            f"/api/v1/research/{exec_id}/sources/{detail_id}",
            headers=owner_headers,
        )
        assert detail_resp.status_code == 200
        detail = detail_resp.json()["source"]
        assert detail["extracted_title"] == "FastAPI Async Guide"
        assert detail["author"] == "Tiangolo Team"
        assert "Starlette and ASGI" in detail["extracted_text"]
        assert "evil()" not in detail["extracted_text"]

        # Ownership enforcement on source endpoints
        assert client.get(f"/api/v1/research/{exec_id}/sources").status_code == 403
        assert (
            client.get(
                f"/api/v1/research/{exec_id}/sources",
                headers={"X-Session-Token": "wrong-token"},
            ).status_code
            == 403
        )
        assert (
            client.get(f"/api/v1/research/{exec_id}/sources/{detail_id}").status_code
            == 403
        )

        # Missing source returns 404 SOURCE_NOT_FOUND
        missing_resp = client.get(
            f"/api/v1/research/{exec_id}/sources/{uuid4()}",
            headers=owner_headers,
        )
        assert missing_resp.status_code == 404
        assert missing_resp.json()["error"]["code"] == "SOURCE_NOT_FOUND"

        # Cross-execution IDOR attempt returns 404
        other_start = client.post(
            "/api/v1/research",
            json={"message": "Second independent execution"},
            headers=owner_headers,
        )
        other_exec_id = other_start.json()["execution_id"]
        _wait_for_completion(client, other_exec_id, owner_headers)
        idor_resp = client.get(
            f"/api/v1/research/{other_exec_id}/sources/{detail_id}",
            headers=owner_headers,
        )
        assert idor_resp.status_code == 404
