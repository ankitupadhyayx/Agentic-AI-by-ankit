"""Deterministic local FastAPI backend server for Phase 7 Playwright E2E verification.

Replaces external Gemini/Tavily network calls with deterministic scripted adapters
while exercising real FastAPI routing, Pydantic contracts, SQLAlchemy persistence,
TaskOrchestrator, citation verification, report synthesis, history, and CORS headers.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile

import httpx
import uvicorn

# Ensure backend/ is importable when run from frontend/ or repo root
REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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
    LLMReportComparisonTable,
    LLMReportFindingItem,
    LLMReportSectionItem,
    LLMReportSynthesisPayload,
)
from app.extraction import ResolvedTarget, SSRFURLValidator, SafeContentExtractor, SafeDNSResolver
from app.llm.base import LLMProvider
from app.llm.schemas import LLMResponse, StructuredGenerationRequest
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

_MOCK_TAVILY_KEY = "tvly-e2e-deterministic-key"


class DeterministicE2ELLM(LLMProvider):
    """Scripted structured LLM driving full E2E planning, extraction, claims, and report generation."""

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return "mock-gemini-e2e"

    async def generate_structured(
        self, request: StructuredGenerationRequest, response_schema: type
    ):
        if response_schema is LLMClassificationPayload:
            return LLMResponse[LLMClassificationPayload](
                parsed=LLMClassificationPayload(
                    intent=IntentCategory.RESEARCH,
                    confidence=0.98,
                    reason_code="RESEARCH_INTENT",
                    requires_clarification=False,
                    user_response="Validated research objective.",
                    research_allowed=True,
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=4.0,
            )

        if response_schema is LLMResearchPlanPayload:
            return LLMResponse[LLMResearchPlanPayload](
                parsed=LLMResearchPlanPayload(
                    objective="Compare Python AsyncIO and ThreadPool benchmarks",
                    summary="Execute web search followed by verified source content extraction.",
                    tasks=[
                        LLMResearchTaskPayload(
                            task_id="search_step",
                            title="Search benchmark studies",
                            description="Query deterministic Tavily adapter for AsyncIO studies",
                            task_type=TaskType.WEB_SEARCH,
                            assigned_tool="web_search",
                            dependencies=[],
                            input_parameters=[{"key": "queries", "value": "python asyncio benchmark"}],
                            expected_output="Ranked search URLs",
                        ),
                        LLMResearchTaskPayload(
                            task_id="extract_step",
                            title="Extract benchmark sources",
                            description="Extract clean readable source text for evidence quotes",
                            task_type=TaskType.CONTENT_EXTRACTION,
                            assigned_tool="content_extract",
                            dependencies=["search_step"],
                            input_parameters=[
                                {"key": "use_execution_sources", "value": True},
                                {"key": "max_urls", "value": 4},
                            ],
                            expected_output="Extracted source passages",
                        ),
                    ],
                    execution_strategy=ExecutionStrategy.DAG_PARALLEL,
                    estimated_complexity=ComplexityLevel.MEDIUM,
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=6.0,
            )

        if response_schema is LLMEvidenceSelectionPayload:
            return LLMResponse[LLMEvidenceSelectionPayload](
                parsed=LLMEvidenceSelectionPayload(selected_passages=[]),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=2.0,
            )

        if response_schema is LLMClaimExtractionPayload:
            return LLMResponse[LLMClaimExtractionPayload](
                parsed=LLMClaimExtractionPayload(
                    claims=[
                        LLMExtractedClaimItem(
                            claim_text="Measured Python worker queue p99 latency differs across runtime setups (120 ms vs 850 ms).",
                            claim_category=ClaimCategory.QUANTITATIVE,
                            importance=ClaimImportance.HIGH,
                            evidence_links=[
                                LLMClaimEvidenceRef(
                                    evidence_ref="EV_1",
                                    stance=ClaimRelationStance.SUPPORTS,
                                    relevance_score=0.95,
                                    rationale_summary="Primary study measured 120 ms queue latency.",
                                ),
                                LLMClaimEvidenceRef(
                                    evidence_ref="EV_2",
                                    stance=ClaimRelationStance.CONTRADICTS,
                                    relevance_score=0.89,
                                    rationale_summary="Secondary lab study recorded 850 ms queue latency.",
                                ),
                            ],
                        )
                    ]
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=5.0,
            )

        if response_schema is LLMConflictAnalysisPayload:
            return LLMResponse[LLMConflictAnalysisPayload](
                parsed=LLMConflictAnalysisPayload(conflicts=[]),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=3.0,
            )

        if response_schema is LLMReportSynthesisPayload:
            return LLMResponse[LLMReportSynthesisPayload](
                parsed=LLMReportSynthesisPayload(
                    title="Python AsyncIO vs ThreadPool Latency Evidence Report",
                    executive_summary=(
                        "Evidence retrieved from two authoritative studies highlights a clear latency divergence (120 ms vs 850 ms)."
                    ),
                    research_objectives=["Compare AsyncIO and ThreadPool tail latencies"],
                    research_methodology="Controlled multi-query search, SSRF-safe extraction, and citation validation.",
                    key_findings=[
                        LLMReportFindingItem(
                            statement="Benchmark studies diverge sharply on queue latency (120 ms vs 850 ms).",
                            claim_refs=["CL_1"],
                            evidence_refs=["EV_1", "EV_2"],
                            support_status=ClaimSupportStatus.CONTRADICTED,
                        )
                    ],
                    detailed_analysis=[
                        LLMReportSectionItem(
                            heading="Observed Measurements",
                            content="Bench A recorded 120 ms overhead while Bench B recorded 850 ms overhead.",
                            claim_refs=["CL_1"],
                            evidence_refs=["EV_1", "EV_2"],
                            is_interpretation=False,
                        )
                    ],
                    comparison_table=LLMReportComparisonTable(
                        caption="Observed Benchmark Latency Figures",
                        columns=["Study", "Queue Latency"],
                        rows=[["a-bench.org", "120 ms"], ["b-bench.org", "850 ms"]],
                        evidence_refs=["EV_1", "EV_2"],
                    ),
                    evidence_limitations=["Concurrency profiles differ across the two benchmarks."],
                    conclusion="Workload concurrency must be standardized before choosing runtime defaults.",
                    further_research_suggestions=["Benchmark identical RPS profiles locally."],
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=7.0,
            )

        raise RuntimeError(f"Unexpected schema requested in E2E server: {response_schema}")


def build_e2e_app(db_path: Path):
    settings = Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{db_path.as_posix()}",
        GEMINI_ENABLED=True,
        GEMINI_API_KEY="gemini-e2e-placeholder",
        GEMINI_MODEL="mock-gemini-e2e",
        TAVILY_ENABLED=True,
        TAVILY_API_KEY=_MOCK_TAVILY_KEY,
        AUTH_SIGNING_SECRET="phase7-e2e-signing-secret-1234567890",
        DIAGNOSTICS_API_KEY="phase7-e2e-operator-key",
        REPORT_MAX_REPAIR_ATTEMPTS=1,
        LOG_LEVEL="WARNING",
    )

    def tavily_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Bench A Official Docs",
                        "url": "https://a-bench.org/study",
                        "content": "Benchmark queue latency study details.",
                        "score": 0.94,
                        "published_date": "2026-03-01T00:00:00Z",
                    },
                    {
                        "title": "Bench B Lab Report",
                        "url": "https://b-bench.org/report",
                        "content": "Alternative queue latency benchmark report.",
                        "score": 0.90,
                        "published_date": "2026-03-02T00:00:00Z",
                    },
                ]
            },
        )

    mock_search = TavilySearchProvider(
        api_key=_MOCK_TAVILY_KEY,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(tavily_handler)),
    )

    async def public_dns(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    resolver = SafeDNSResolver(url_validator=SSRFURLValidator(), lookup_fn=public_dns)

    def ext_transport(_target: ResolvedTarget) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            if request.url.host == "a-bench.org":
                return httpx.Response(
                    200,
                    text=(
                        "<html><head><title>Bench A Docs</title></head>"
                        "<body><main><p>Python benchmark queue latency measured 120 ms in standard runtime workers.</p>"
                        "</main></body></html>"
                    ),
                    headers={"Content-Type": "text/html"},
                )
            return httpx.Response(
                200,
                text=(
                    "<html><head><title>Bench B Lab</title></head>"
                    "<body><main><p>Python benchmark queue latency measured 850 ms in standard runtime workers.</p>"
                    "</main></body></html>"
                ),
                headers={"Content-Type": "text/html"},
            )

        return httpx.MockTransport(handle)

    mock_extractor = SafeContentExtractor(dns_resolver=resolver, transport_factory=ext_transport)

    app = create_app(
        settings=settings,
        llm_provider=DeterministicE2ELLM(),
        search_provider=mock_search,
        content_extractor=mock_extractor,
    )
    Base.metadata.create_all(app.state.db_manager.engine)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Start deterministic E2E ResearchPilot backend.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8017)
    parser.add_argument("--db-path", default=None)
    args = parser.parse_args()

    if args.db_path:
        db_file = Path(args.db_path)
    else:
        tmp_dir = Path(tempfile.mkdtemp(prefix="rp_e2e_"))
        db_file = tmp_dir / "e2e.db"

    app = build_e2e_app(db_file)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
