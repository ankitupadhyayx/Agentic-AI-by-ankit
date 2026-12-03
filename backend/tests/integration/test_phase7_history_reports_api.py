"""Integration tests for Phase 7 minimal backend list, history, and limits endpoints."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.evidence.schemas import CoverageMetricsSummary, ReportStatus, ResearchReportSchema
from app.main import create_app
from app.orchestration.schemas import ExecutionStatus
from app.persistence.database import Base
from app.persistence.repositories import ResearchRepository


def test_history_saved_reports_pagination_scoping_and_gateway_limits(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{(tmp_path / 'p7_api.db').as_posix()}",
        GEMINI_ENABLED=False,
        TAVILY_ENABLED=False,
        AUTH_SIGNING_SECRET="phase7-test-signing-secret-1234567890",
        LOG_LEVEL="WARNING",
    )
    app = create_app(settings=settings)
    Base.metadata.create_all(app.state.db_manager.engine)

    with TestClient(app) as client:
        # 1. Gateway limits returns safe non-secret limits
        limits = client.get("/api/v1/gateway/limits")
        assert limits.status_code == 200
        lbody = limits.json()
        assert lbody["min_input_length"] == 2
        assert lbody["max_input_length"] == 2000
        assert lbody["auth_tokens_enabled"] is True

        repo: ResearchRepository = app.state.research_repository

        # Seed Alice (2 executions, 1 report) and Bob (1 execution, 1 report) + anonymous
        _, alice_1 = repo.create_session_and_execution(
            original_objective="Compare PostgreSQL indexing strategies",
            normalized_objective="Compare PostgreSQL indexing strategies",
            owner_token="alice-token",
        )
        repo.transition_execution_status(
            alice_1.id, expected_from=ExecutionStatus.PENDING, to_status=ExecutionStatus.PLANNING
        )
        repo.transition_execution_status(
            alice_1.id, expected_from=ExecutionStatus.PLANNING, to_status=ExecutionStatus.RUNNING
        )
        repo.transition_execution_status(
            alice_1.id, expected_from=ExecutionStatus.RUNNING, to_status=ExecutionStatus.VALIDATING
        )
        repo.transition_execution_status(
            alice_1.id, expected_from=ExecutionStatus.VALIDATING, to_status=ExecutionStatus.COMPLETED
        )
        repo.save_research_report(
            execution_id=alice_1.id,
            report=ResearchReportSchema(
                execution_id=alice_1.id,
                research_goal="Compare PostgreSQL indexing strategies",
                title="PostgreSQL B-Tree vs GIN Analysis",
                status=ReportStatus.COMPLETED,
                provider="gemini",
                model="mock",
                executive_summary="Summary text.",
                research_objectives=["Compare B-Tree and GIN"],
                research_methodology="Benchmarks.",
                conclusion="Use B-Tree for equality/range and GIN for JSONB.",
                quality_summary=CoverageMetricsSummary(evidence_coverage_pct=100.0),
                markdown_content="# PostgreSQL Report",
            ),
            citation_results=[],
        )

        _, alice_2 = repo.create_session_and_execution(
            original_objective="Evaluate FastAPI dependency injection patterns",
            normalized_objective="Evaluate FastAPI dependency injection patterns",
            owner_token="alice-token",
        )

        _, bob_1 = repo.create_session_and_execution(
            original_objective="Bob private architecture review",
            normalized_objective="Bob private architecture review",
            owner_token="bob-token",
        )
        repo.save_research_report(
            execution_id=bob_1.id,
            report=ResearchReportSchema(
                execution_id=bob_1.id,
                research_goal="Bob private architecture review",
                title="Bob Private Report",
                status=ReportStatus.COMPLETED,
                provider="gemini",
                model="mock",
                executive_summary="Private.",
                research_objectives=["Confidential"],
                research_methodology="Internal.",
                conclusion="Keep isolated.",
                quality_summary=CoverageMetricsSummary(evidence_coverage_pct=80.0),
                markdown_content="# Private",
            ),
            citation_results=[],
        )

        # Alice sees only Alice's 2 executions via /research and /history
        alice_hist = client.get(
            "/api/v1/research",
            headers={"X-Session-Token": "alice-token"},
        )
        assert alice_hist.status_code == 200
        hbody = alice_hist.json()
        assert hbody["summary"]["total"] == 2
        assert hbody["summary"]["completed"] == 1
        assert hbody["summary"]["active"] == 1
        assert hbody["pagination"]["total"] == 2
        assert all("Bob" not in e["objective"] for e in hbody["executions"])

        # Search filter works on /history alias
        filtered = client.get(
            "/api/v1/history",
            params={"q": "PostgreSQL", "status": "COMPLETED"},
            headers={"X-Session-Token": "alice-token"},
        )
        assert filtered.status_code == 200
        fbody = filtered.json()
        assert len(fbody["executions"]) == 1
        assert fbody["executions"][0]["has_report"] is True
        assert fbody["executions"][0]["report_id"] is not None

        # Saved reports scoped strictly to Alice
        alice_reps = client.get(
            "/api/v1/reports",
            headers={"X-Session-Token": "alice-token"},
        )
        assert alice_reps.status_code == 200
        rbody = alice_reps.json()
        assert rbody["pagination"]["total"] == 1
        assert rbody["reports"][0]["title"] == "PostgreSQL B-Tree vs GIN Analysis"

        # Anonymous caller sees neither Alice nor Bob reports
        anon_reps = client.get("/api/v1/reports")
        assert anon_reps.status_code == 200
        assert anon_reps.json()["pagination"]["total"] == 0
