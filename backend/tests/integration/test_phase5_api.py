"""End-to-end integration tests for Phase 5 Evidence, Claims, Conflicts, Reports & APIs."""

import asyncio
from pathlib import Path
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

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

_TEST_TAVILY_KEY = "tvly-phase5-secret-token-xyz"


class ScriptedPhase5LLM(LLMProvider):
    """Multi-mode scripted LLM driving conflict preservation, invalid cite failure, or slow cancel."""

    def __init__(
        self,
        *,
        always_fail_report_validation: bool = False,
        slow_on_claims: bool = False,
    ) -> None:
        self.always_fail_report_validation = always_fail_report_validation
        self.slow_on_claims = slow_on_claims
        self.report_generation_calls = 0

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return "mock-gemini-p5"

    async def generate_structured(
        self, request: StructuredGenerationRequest, response_schema: type
    ):
        if response_schema is LLMClassificationPayload:
            return LLMResponse[LLMClassificationPayload](
                parsed=LLMClassificationPayload(
                    intent=IntentCategory.RESEARCH,
                    confidence=0.97,
                    reason_code="RESEARCH_INTENT",
                    requires_clarification=False,
                    user_response="Eligible for deep research.",
                    research_allowed=True,
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=5.0,
            )

        if response_schema is LLMResearchPlanPayload:
            return LLMResponse[LLMResearchPlanPayload](
                parsed=LLMResearchPlanPayload(
                    objective="Compare AsyncIO and ThreadPool benchmarks",
                    summary="Search web docs, extract content, and run Phase 5 validation.",
                    tasks=[
                        LLMResearchTaskPayload(
                            task_id="search_step",
                            title="Search benchmark studies",
                            description="Query Tavily for benchmarks",
                            task_type=TaskType.WEB_SEARCH,
                            assigned_tool="web_search",
                            dependencies=[],
                            input_parameters=[{"key": "queries", "value": "python asyncio benchmark"}],
                            expected_output="Ranked search URLs",
                        ),
                        LLMResearchTaskPayload(
                            task_id="extract_step",
                            title="Extract full pages",
                            description="Fetch readable benchmark passages",
                            task_type=TaskType.CONTENT_EXTRACTION,
                            assigned_tool="content_extract",
                            dependencies=["search_step"],
                            input_parameters=[
                                {"key": "use_execution_sources", "value": True},
                                {"key": "max_urls", "value": 5},
                            ],
                            expected_output="Clean extracted texts",
                        ),
                    ],
                    execution_strategy=ExecutionStrategy.DAG_PARALLEL,
                    estimated_complexity=ComplexityLevel.MEDIUM,
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=8.0,
            )

        if response_schema is LLMEvidenceSelectionPayload:
            return LLMResponse[LLMEvidenceSelectionPayload](
                parsed=LLMEvidenceSelectionPayload(selected_passages=[]),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=3.0,
            )

        if response_schema is LLMClaimExtractionPayload:
            if self.slow_on_claims:
                await asyncio.sleep(1.5)
            return LLMResponse[LLMClaimExtractionPayload](
                parsed=LLMClaimExtractionPayload(
                    claims=[
                        LLMExtractedClaimItem(
                            claim_text="Async runtime throughput latency differed across two independent studies.",
                            claim_category=ClaimCategory.QUANTITATIVE,
                            importance=ClaimImportance.HIGH,
                            evidence_links=[
                                LLMClaimEvidenceRef(
                                    evidence_ref="EV_1",
                                    stance=ClaimRelationStance.SUPPORTS,
                                    relevance_score=0.92,
                                    rationale_summary="Primary benchmark supports low latency metric.",
                                ),
                                LLMClaimEvidenceRef(
                                    evidence_ref="EV_2",
                                    stance=ClaimRelationStance.CONTRADICTS,
                                    relevance_score=0.88,
                                    rationale_summary="Second benchmark measured substantially higher tail latency.",
                                ),
                            ],
                        ),
                        LLMExtractedClaimItem(
                            claim_text="Unbacked speculative prediction lacking source evidence.",
                            claim_category=ClaimCategory.FACTUAL,
                            importance=ClaimImportance.LOW,
                            evidence_links=[],
                        ),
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
                latency_ms=4.0,
            )

        if response_schema is LLMReportSynthesisPayload:
            self.report_generation_calls += 1
            bad_or_good_ev = ["EV_999"] if self.always_fail_report_validation else ["EV_1", "EV_2"]
            return LLMResponse[LLMReportSynthesisPayload](
                parsed=LLMReportSynthesisPayload(
                    title="AsyncIO vs ThreadPool Evidence Report",
                    executive_summary=(
                        "Retrieved evidence shows direct disagreement on runtime latency across benchmark sources."
                    ),
                    research_objectives=["Compare AsyncIO and ThreadPool latencies using verified sources"],
                    research_methodology="Multi-query search, SSRF-safe extraction, and deterministic citation checking.",
                    key_findings=[
                        LLMReportFindingItem(
                            statement="Benchmark studies diverge directly on runtime latency (120 ms vs 850 ms).",
                            claim_refs=["CL_1"],
                            evidence_refs=bad_or_good_ev,
                            support_status=ClaimSupportStatus.CONTRADICTED,
                        )
                    ],
                    detailed_analysis=[
                        LLMReportSectionItem(
                            heading="Observed Measurements & Conflicting Figures",
                            content="Source 1 reported 120 ms overhead while Source 2 reported 850 ms overhead.",
                            claim_refs=["CL_1"],
                            evidence_refs=bad_or_good_ev,
                            is_interpretation=False,
                        ),
                        LLMReportSectionItem(
                            heading="Recommended Benchmarking Next Steps",
                            content="Standardize workload concurrency profiles before choosing runtime parameters.",
                            claim_refs=[],
                            evidence_refs=[],
                            is_interpretation=True,
                        ),
                    ],
                    comparison_table=LLMReportComparisonTable(
                        caption="Observed Benchmark Latency Figures",
                        columns=["Source", "Reported Latency"],
                        rows=[["a-bench.org", "120 ms"], ["b-bench.org", "850 ms"]],
                        evidence_refs=bad_or_good_ev,
                    ),
                    evidence_limitations=["One speculative claim had no supporting source excerpts."],
                    conclusion="Unresolved measurement discrepancy requires controlled head-to-head testing.",
                    further_research_suggestions=["Reproduce both runs on identical hardware"],
                ),
                provider=self.provider_name,
                model=self.model_name,
                latency_ms=15.0,
            )

        raise AssertionError(f"Unexpected schema requested: {response_schema}")


def _create_phase5_app(
    tmp_path: Path,
    *,
    llm_provider: LLMProvider | None = None,
    empty_sources: bool = False,
):
    db_file = tmp_path / "phase5_api.db"
    settings = Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{db_file}",
        GEMINI_ENABLED=True,
        GEMINI_API_KEY="gemini-test-key",
        GEMINI_MODEL="mock-gemini-p5",
        TAVILY_ENABLED=True,
        TAVILY_API_KEY=_TEST_TAVILY_KEY,
        REPORT_MAX_REPAIR_ATTEMPTS=1,
        LOG_LEVEL="WARNING",
    )

    def tavily_handler(_request: httpx.Request) -> httpx.Response:
        if empty_sources:
            return httpx.Response(200, json={"results": []})
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Bench A Official Docs",
                        "url": "https://a-bench.org/study",
                        "content": "Benchmark latency study details.",
                        "score": 0.92,
                        "published_date": "2026-03-01T00:00:00Z",
                    },
                    {
                        "title": "Bench B Lab Report",
                        "url": "https://b-bench.org/report",
                        "content": "Conflicting benchmark latency report.",
                        "score": 0.90,
                        "published_date": "2026-03-02T00:00:00Z",
                    },
                ]
            },
        )

    tavily_client = httpx.AsyncClient(transport=httpx.MockTransport(tavily_handler))
    mock_search = TavilySearchProvider(api_key=_TEST_TAVILY_KEY, http_client=tavily_client)

    validator = SSRFURLValidator()

    async def public_dns(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    resolver = SafeDNSResolver(url_validator=validator, lookup_fn=public_dns)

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
        llm_provider=llm_provider or ScriptedPhase5LLM(),
        search_provider=mock_search,
        content_extractor=mock_extractor,
    )
    Base.metadata.create_all(app.state.db_manager.engine)
    return app


def _wait_terminal(client: TestClient, execution_id: str, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/research/{execution_id}", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"}:
            return data
        time.sleep(0.05)
    raise AssertionError("Execution did not reach terminal status in time.")


def test_phase5_e2e_evidence_claims_conflicts_idempotent_reports_and_security(
    tmp_path: Path,
) -> None:
    llm = ScriptedPhase5LLM()
    app = _create_phase5_app(tmp_path, llm_provider=llm)
    owner_headers = {"X-Session-Token": "phase5-secret-session"}

    with TestClient(app) as client:
        start = client.post(
            "/api/v1/research",
            json={"message": "Compare AsyncIO and ThreadPool benchmarks"},
            headers=owner_headers,
        )
        assert start.status_code == 202
        exec_id = start.json()["execution_id"]

        terminal = _wait_terminal(client, exec_id, owner_headers)
        assert terminal["status"] == "COMPLETED"

        # Events must include full Phase 5 audit milestones
        events_resp = client.get(f"/api/v1/research/{exec_id}/events?limit=100", headers=owner_headers)
        assert events_resp.status_code == 200
        ev_types = {e["event_type"] for e in events_resp.json()["events"]}
        assert {
            "EVIDENCE_COLLECTED",
            "CLAIMS_EXTRACTED",
            "CITATIONS_VALIDATED",
            "CONFLICTS_DETECTED",
            "REPORT_GENERATED",
        }.issubset(ev_types)

        # GET /evidence and /evidence/{evidence_id}
        ev_list_resp = client.get(f"/api/v1/research/{exec_id}/evidence", headers=owner_headers)
        assert ev_list_resp.status_code == 200
        ev_list = ev_list_resp.json()["evidence"]
        assert len(ev_list) == 2
        ev_id = ev_list[0]["evidence_id"]

        ev_detail_resp = client.get(f"/api/v1/research/{exec_id}/evidence/{ev_id}", headers=owner_headers)
        assert ev_detail_resp.status_code == 200
        assert ev_detail_resp.json()["evidence"]["char_start"] is not None

        # GET /claims
        claims_resp = client.get(f"/api/v1/research/{exec_id}/claims", headers=owner_headers)
        assert claims_resp.status_code == 200
        claims = claims_resp.json()["claims"]
        assert len(claims) == 2
        assert any(c["support_status"] == "UNSUPPORTED" for c in claims)
        assert any(c["support_status"] == "CONTRADICTED" for c in claims)

        # GET /conflicts
        conflicts_resp = client.get(f"/api/v1/research/{exec_id}/conflicts", headers=owner_headers)
        assert conflicts_resp.status_code == 200
        conflicts = conflicts_resp.json()["conflicts"]
        assert len(conflicts) >= 1
        assert all(c["resolution_status"] == "UNRESOLVED" for c in conflicts)

        # GET /research/{id}/report
        rep_resp = client.get(f"/api/v1/research/{exec_id}/report", headers=owner_headers)
        assert rep_resp.status_code == 200
        rep_data = rep_resp.json()
        report_id = rep_data["report_id"]
        assert rep_data["report"]["status"] == "COMPLETED_WITH_LIMITATIONS"
        assert rep_data["report"]["validation_passed"] is True
        assert rep_data["citation_summary"]["all_valid"] is True
        assert "## Conflicting Information" in rep_data["report"]["markdown_content"]
        assert "## Observed Benchmark Latency Figures" in rep_data["report"]["markdown_content"]
        assert _TEST_TAVILY_KEY not in rep_resp.text

        # GET /reports/{report_id}
        by_id_resp = client.get(f"/api/v1/reports/{report_id}", headers=owner_headers)
        assert by_id_resp.status_code == 200
        assert by_id_resp.json()["report_id"] == report_id

        # Snapshot before regeneration reflects initial pipeline pass cleanly
        snap_before_regen = app.state.metrics_recorder.snapshot()
        assert snap_before_regen.evidence_passages_collected == 2
        assert snap_before_regen.claims_extracted == 2
        assert snap_before_regen.reports_generated == 1

        # Idempotent POST /research/{id}/report returns same report_id without new LLM call!
        calls_before = llm.report_generation_calls
        idem_resp = client.post(f"/api/v1/research/{exec_id}/report", headers=owner_headers)
        assert idem_resp.status_code == 200
        assert idem_resp.json()["report_id"] == report_id
        assert idem_resp.json()["created"] is False
        assert llm.report_generation_calls == calls_before

        # Explicit regenerate=True runs synthesis cleanly while keeping single active report
        regen_resp = client.post(
            f"/api/v1/research/{exec_id}/report",
            json={"regenerate": True},
            headers=owner_headers,
        )
        assert regen_resp.status_code == 200
        assert regen_resp.json()["report_id"] == report_id
        assert regen_resp.json()["created"] is True
        assert llm.report_generation_calls == calls_before + 1

        # Ownership enforcement across all Phase 5 routes
        for protected_path in (
            f"/api/v1/research/{exec_id}/evidence",
            f"/api/v1/research/{exec_id}/evidence/{ev_id}",
            f"/api/v1/research/{exec_id}/claims",
            f"/api/v1/research/{exec_id}/conflicts",
            f"/api/v1/research/{exec_id}/report",
            f"/api/v1/reports/{report_id}",
        ):
            assert client.get(protected_path).status_code == 403
            assert (
                client.get(protected_path, headers={"X-Session-Token": "wrong"}).status_code
                == 403
            )

        assert client.post(f"/api/v1/research/{exec_id}/report").status_code == 403
        assert (
            client.get(
                f"/api/v1/research/{exec_id}/evidence/{uuid4()}",
                headers=owner_headers,
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/reports/{uuid4()}",
                headers=owner_headers,
            ).status_code
            == 404
        )

        # Verify observability metrics updated after explicit regeneration
        snap = app.state.metrics_recorder.snapshot()
        assert snap.evidence_passages_collected == 4
        assert snap.claims_extracted == 4
        assert snap.reports_generated == 2


def test_phase5_validation_failure_blocks_completed_execution_status(tmp_path: Path) -> None:
    app = _create_phase5_app(
        tmp_path,
        llm_provider=ScriptedPhase5LLM(always_fail_report_validation=True),
    )
    headers = {"X-Session-Token": "val-fail-token"}

    with TestClient(app) as client:
        start = client.post(
            "/api/v1/research",
            json={"message": "Compare AsyncIO and ThreadPool benchmarks"},
            headers=headers,
        )
        exec_id = start.json()["execution_id"]
        terminal = _wait_terminal(client, exec_id, headers)

        # Execution MUST NOT reach COMPLETED when report citation validation failed!
        assert terminal["status"] == "PARTIAL"
        assert terminal["error_code"] == "REPORT_VALIDATION_FAILED"

        rep_resp = client.get(f"/api/v1/research/{exec_id}/report", headers=headers)
        assert rep_resp.status_code == 200
        assert rep_resp.json()["report"]["status"] == "VALIDATION_FAILED"
        assert rep_resp.json()["report"]["validation_passed"] is False
        assert rep_resp.json()["citation_summary"]["all_valid"] is False

        assert app.state.metrics_recorder.snapshot().report_validation_failures >= 1


def test_phase5_insufficient_evidence_report_when_zero_sources_returned(tmp_path: Path) -> None:
    app = _create_phase5_app(tmp_path, empty_sources=True)
    headers = {"X-Session-Token": "empty-src-token"}

    with TestClient(app) as client:
        start = client.post(
            "/api/v1/research",
            json={"message": "Compare obscure zero source topic"},
            headers=headers,
        )
        exec_id = start.json()["execution_id"]
        terminal = _wait_terminal(client, exec_id, headers)
        assert terminal["status"] == "COMPLETED"

        # Manually request report for an execution that discovered 0 sources
        rep_resp = client.post(f"/api/v1/research/{exec_id}/report", headers=headers)
        assert rep_resp.status_code == 200
        rep = rep_resp.json()["report"]
        assert rep["status"] == "INSUFFICIENT_EVIDENCE"
        assert rep["references"] == []
        assert rep["quality_summary"]["evidence_coverage_pct"] == 0.0


def test_phase5_cancellation_during_evidence_stage_marks_cancelled(tmp_path: Path) -> None:
    app = _create_phase5_app(
        tmp_path,
        llm_provider=ScriptedPhase5LLM(slow_on_claims=True),
    )
    headers = {"X-Session-Token": "cancel-p5-token"}

    with TestClient(app) as client:
        start = client.post(
            "/api/v1/research",
            json={"message": "Compare AsyncIO and ThreadPool benchmarks"},
            headers=headers,
        )
        exec_id = start.json()["execution_id"]

        # Wait until EVIDENCE_COLLECTED event shows up (meaning Stage 3 running ClaimExtractor sleep)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            ev_resp = client.get(f"/api/v1/research/{exec_id}/events", headers=headers)
            types = {e["event_type"] for e in ev_resp.json()["events"]}
            if "EVIDENCE_COLLECTED" in types:
                break
            time.sleep(0.03)

        cancel_resp = client.post(f"/api/v1/research/{exec_id}/cancel", headers=headers)
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["cancellation_requested"] is True

        terminal = _wait_terminal(client, exec_id, headers)
        assert terminal["status"] == "CANCELLED"
        # Evidence persisted before cancellation remains cleanly stored
        ev_list = client.get(f"/api/v1/research/{exec_id}/evidence", headers=headers)
        assert len(ev_list.json()["evidence"]) == 2


def test_phase5_database_failure_preserves_partial_evidence_and_marks_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import OperationalError

    app = _create_phase5_app(tmp_path)
    headers = {"X-Session-Token": "db-fail-token"}

    def failing_save_report(*args, **kwargs):
        raise OperationalError("INSERT", {}, Exception("Simulated DB write failure"))

    monkeypatch.setattr(app.state.research_repository, "save_research_report", failing_save_report)

    with TestClient(app) as client:
        start = client.post(
            "/api/v1/research",
            json={"message": "Compare AsyncIO and ThreadPool benchmarks"},
            headers=headers,
        )
        exec_id = start.json()["execution_id"]
        terminal = _wait_terminal(client, exec_id, headers)

        assert terminal["status"] == "PARTIAL"
        assert terminal["error_code"] == "DATABASE_ERROR"
        # Earlier stages (sources, evidence, claims, conflicts) are still preserved safely!
        assert len(client.get(f"/api/v1/research/{exec_id}/evidence", headers=headers).json()["evidence"]) == 2
        assert len(client.get(f"/api/v1/research/{exec_id}/claims", headers=headers).json()["claims"]) == 2
        assert client.get(f"/api/v1/research/{exec_id}/report", headers=headers).status_code == 404
