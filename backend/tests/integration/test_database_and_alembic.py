"""Integration tests for SQLAlchemy models, Alembic migrations, transactions, and recovery."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError

from app.evidence.schemas import (
    CitationValidationItem,
    CitationValidationStatus,
    ClaimCategory,
    ClaimEvidenceLinkSchema,
    ClaimImportance,
    ClaimRelationStance,
    ClaimSupportStatus,
    ConflictCategory,
    ConflictResolutionStatus,
    ConflictSeverity,
    CoverageMetricsSummary,
    EvidenceRecordSchema,
    EvidenceType,
    ReportStatus,
    ResearchClaimSchema,
    ResearchConflictSchema,
    ResearchReportSchema,
)
from app.orchestration.exceptions import InvalidStateTransitionError
from app.orchestration.schemas import ExecutionEventType, ExecutionStatus
from app.persistence.database import Base, DatabaseManager
from app.persistence.event_service import ExecutionEventService
from app.persistence.models import (
    EvidenceRecord,
    ResearchExecution,
    ResearchPlanRecord,
    ResearchReportRecord,
    ResearchSession,
    ResearchSourceRecord,
    ResearchTaskRecord,
)
from app.persistence.repositories import ResearchRepository, hash_canonical_url
from app.planning.schemas import ResearchPlan, ResearchTask, TaskStatus, TaskType


@pytest.fixture
def sqlite_db(tmp_path: Path) -> DatabaseManager:
    db_path = tmp_path / "test_phase3.db"
    manager = DatabaseManager(f"sqlite+pysqlite:///{db_path}")

    @event.listens_for(manager.engine, "connect")
    def enable_sqlite_fk(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(manager.engine)
    try:
        yield manager
    finally:
        manager.dispose()


def test_alembic_upgrade_and_downgrade_on_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "alembic_verify.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{db_file}")

    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        backend_dir = Path(__file__).resolve().parents[2]
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        command.upgrade(cfg, "head")
        check_mgr = DatabaseManager(f"sqlite+pysqlite:///{db_file}")
        try:
            tables = set(inspect(check_mgr.engine).get_table_names())
            assert {
                "research_sessions",
                "research_executions",
                "research_plans",
                "research_tasks",
                "tool_execution_events",
                "research_sources",
                "evidence_records",
                "research_claims",
                "claim_evidence",
                "research_conflicts",
                "research_reports",
                "report_citations",
            }.issubset(tables)
        finally:
            check_mgr.dispose()

        command.downgrade(cfg, "base")
        check_mgr2 = DatabaseManager(f"sqlite+pysqlite:///{db_file}")
        try:
            tables_after = set(inspect(check_mgr2.engine).get_table_names())
            assert "research_executions" not in tables_after
            assert "research_sources" not in tables_after
            assert "evidence_records" not in tables_after
            assert "research_reports" not in tables_after
        finally:
            check_mgr2.dispose()
    finally:
        get_settings.cache_clear()


def test_persistence_crud_ordered_events_redaction_and_rollback(
    sqlite_db: DatabaseManager,
) -> None:
    event_svc = ExecutionEventService(sqlite_db)
    repo = ResearchRepository(sqlite_db, event_svc)

    session_obj, exec_obj = repo.create_session_and_execution(
        original_objective="Compute ROI",
        normalized_objective="Compute ROI",
        owner_token="secret-owner-token",
    )
    assert session_obj.owner_token_hash != "secret-owner-token"

    repo.transition_execution_status(
        exec_obj.id,
        expected_from=ExecutionStatus.PENDING,
        to_status=ExecutionStatus.PLANNING,
    )

    plan = ResearchPlan(
        objective="Compute ROI",
        summary="Calculate ROI",
        tasks=[
            ResearchTask(
                task_id="t1",
                title="Calc",
                description="Calculate ratio",
                task_type=TaskType.CALCULATION,
                assigned_tool="calculator",
                input_parameters={"expression": "150 / 100"},
                expected_output="1.5",
            )
        ],
        estimated_task_count=1,
    )
    repo.save_validated_plan(exec_obj.id, plan)
    repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.READY)
    repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.RUNNING)
    repo.update_task_state(
        plan.plan_id,
        "t1",
        status=TaskStatus.SUCCEEDED,
        attempt_count=1,
        result_json={"result": 1.5},
    )

    # Verify sensitive pattern redaction in events and monotonic sequence ordering.
    event_svc.record_event(
        exec_obj.id,
        event_type=ExecutionEventType.TOOL_COMPLETED,
        status="SUCCEEDED",
        task_id="t1",
        tool_name="calculator",
        output_summary="Done with api_key=leak123 AIzaSyFakeGoogleKey123456789",
        duration_ms=2.5,
    )
    events, total = event_svc.list_events(exec_obj.id, limit=10, offset=0)
    assert total == 2
    assert [e.sequence_number for e in events] == [1, 2]
    assert "leak123" not in (events[1].output_summary or "")
    assert "AIzaSyFakeGoogleKey" not in (events[1].output_summary or "")

    # Invalid execution transition raises InvalidStateTransitionError.
    with pytest.raises(InvalidStateTransitionError):
        repo.transition_execution_status(
            exec_obj.id,
            expected_from=ExecutionStatus.PLANNING,
            to_status=ExecutionStatus.COMPLETED,
        )

    # Foreign-key violation triggers transaction rollback cleanly.
    with pytest.raises(IntegrityError):
        with sqlite_db.session_scope() as s:
            s.add(
                ResearchExecution(
                    session_id=uuid4(),
                    status=ExecutionStatus.PENDING.value,
                    original_objective="orphan",
                    normalized_objective="orphan",
                    execution_metadata={},
                    version=1,
                )
            )
    with sqlite_db.session_scope() as s:
        count = s.execute(text("SELECT COUNT(*) FROM research_executions")).scalar_one()
        assert count == 1


def test_interrupted_execution_recovery_marks_stale_runs_failed_or_partial(
    sqlite_db: DatabaseManager,
) -> None:
    event_svc = ExecutionEventService(sqlite_db)
    repo = ResearchRepository(sqlite_db, event_svc)

    # Case 1: Stale execution in PLANNING with 0 succeeded tasks -> FAILED.
    _, exec_planning = repo.create_session_and_execution(
        original_objective="Interrupted planning",
        normalized_objective="Interrupted planning",
    )
    repo.transition_execution_status(
        exec_planning.id,
        expected_from=ExecutionStatus.PENDING,
        to_status=ExecutionStatus.PLANNING,
    )

    # Case 2: Stale execution in RUNNING with 1 SUCCEEDED task and 1 RUNNING task -> PARTIAL.
    _, exec_running = repo.create_session_and_execution(
        original_objective="Interrupted running",
        normalized_objective="Interrupted running",
    )
    repo.transition_execution_status(
        exec_running.id,
        expected_from=ExecutionStatus.PENDING,
        to_status=ExecutionStatus.PLANNING,
    )
    plan = ResearchPlan(
        objective="Interrupted running",
        summary="Two tasks",
        tasks=[
            ResearchTask(
                task_id="done_task",
                title="Completed before crash",
                description="Succeeded",
                task_type=TaskType.ANALYSIS,
                expected_output="ok",
            ),
            ResearchTask(
                task_id="crashed_task",
                title="Running during crash",
                description="Interrupted",
                task_type=TaskType.ANALYSIS,
                expected_output="ok",
            ),
        ],
        estimated_task_count=2,
    )
    repo.save_validated_plan(exec_running.id, plan)
    repo.transition_execution_status(
        exec_running.id,
        expected_from=ExecutionStatus.PLANNING,
        to_status=ExecutionStatus.RUNNING,
    )
    repo.update_task_state(plan.plan_id, "done_task", status=TaskStatus.READY)
    repo.update_task_state(plan.plan_id, "done_task", status=TaskStatus.RUNNING)
    repo.update_task_state(plan.plan_id, "done_task", status=TaskStatus.SUCCEEDED)
    repo.update_task_state(plan.plan_id, "crashed_task", status=TaskStatus.READY)
    repo.update_task_state(plan.plan_id, "crashed_task", status=TaskStatus.RUNNING)

    recovered = repo.recover_interrupted_executions(active_execution_ids=set())
    assert set(recovered) == {exec_planning.id, exec_running.id}

    after_plan = repo.get_execution_for_caller(exec_planning.id)
    assert after_plan.status == ExecutionStatus.FAILED.value
    assert after_plan.error_code == "PROCESS_INTERRUPTED"

    after_run = repo.get_execution_for_caller(exec_running.id, load_plans=True)
    assert after_run.status == ExecutionStatus.PARTIAL.value
    assert after_run.error_code == "PROCESS_INTERRUPTED"
    tasks_by_id = {t.task_id: t for t in after_run.plans[0].tasks}
    assert tasks_by_id["done_task"].status == TaskStatus.SUCCEEDED.value
    assert tasks_by_id["crashed_task"].status == TaskStatus.FAILED.value


def test_research_source_persistence_dedup_extraction_and_preservation(
    sqlite_db: DatabaseManager,
) -> None:
    event_svc = ExecutionEventService(sqlite_db)
    repo = ResearchRepository(sqlite_db, event_svc)

    _, execution = repo.create_session_and_execution(
        original_objective="Persist sources test",
        normalized_objective="Persist sources test",
        owner_token="source-owner-token",
    )

    touched = repo.persist_search_sources(
        execution.id,
        [
            {
                "source_id": str(uuid4()),
                "title": "Primary Docs",
                "url": "https://docs.python.org/3/library/asyncio.html?utm_source=test",
                "canonical_url": "https://docs.python.org/3/library/asyncio.html",
                "domain": "docs.python.org",
                "provider": "tavily",
                "snippet": "Short snippet.",
                "relevance_score": 0.70,
                "freshness_score": 0.80,
                "quality_score": 0.90,
                "diversity_score": 1.0,
                "final_score": 0.82,
                "discovered_by_queries": ["python asyncio"],
                "metadata": {"ranking_signals": {"final_score": 0.82}},
            },
            {
                "source_id": str(uuid4()),
                "title": "Secondary Redirect Link",
                "url": "https://short.example.org/post",
                "canonical_url": "https://short.example.org/post",
                "domain": "short.example.org",
                "provider": "tavily",
                "snippet": "Secondary snippet.",
                "relevance_score": 0.55,
                "freshness_score": 0.50,
                "quality_score": 0.65,
                "diversity_score": 1.0,
                "final_score": 0.57,
                "discovered_by_queries": ["async overview"],
            },
        ],
    )
    assert touched == 2

    # Second search wave upserts matching canonical URL without duplicate rows
    repo.persist_search_sources(
        execution.id,
        [
            {
                "source_id": str(uuid4()),
                "title": "Primary Docs",
                "url": "https://docs.python.org/3/library/asyncio.html#tasks",
                "canonical_url": "https://docs.python.org/3/library/asyncio.html",
                "domain": "docs.python.org",
                "provider": "tavily",
                "snippet": "Much richer snippet discovered by second query.",
                "relevance_score": 0.90,
                "freshness_score": 0.85,
                "quality_score": 0.90,
                "diversity_score": 1.0,
                "final_score": 0.89,
                "discovered_by_queries": ["asyncio taskgroup"],
            }
        ],
    )

    top_urls = repo.get_top_source_urls(execution.id, limit=5)
    assert top_urls == [
        "https://docs.python.org/3/library/asyncio.html",
        "https://short.example.org/post",
    ]

    # Direct DB unique index enforcement verification
    with pytest.raises(IntegrityError):
        with sqlite_db.session_scope() as session:
            session.add(
                ResearchSourceRecord(
                    execution_id=execution.id,
                    title="Dup",
                    url="https://docs.python.org/3/library/asyncio.html",
                    canonical_url="https://docs.python.org/3/library/asyncio.html",
                    canonical_url_hash=hash_canonical_url(
                        "https://docs.python.org/3/library/asyncio.html"
                    ),
                    domain="docs.python.org",
                    provider="tavily",
                )
            )

    # Persist successful extraction including redirected final URL match
    repo.persist_extraction_results(
        execution.id,
        [
            {
                "original_url": "https://short.example.org/post",
                "canonical_url": "https://publisher.example.org/full-article",
                "status": "EXTRACTED",
                "content": {
                    "original_url": "https://short.example.org/post",
                    "canonical_url": "https://publisher.example.org/full-article",
                    "final_url": "https://publisher.example.org/full-article",
                    "domain": "publisher.example.org",
                    "title": "Full Publisher Article",
                    "main_text": "Clean extracted body text from article.",
                    "author": "Staff Engineer",
                    "content_type": "text/html",
                    "redirect_count": 1,
                    "duration_ms": 12.5,
                },
            }
        ],
    )

    # Failed re-extraction must preserve previously extracted valid text!
    repo.persist_extraction_results(
        execution.id,
        [
            {
                "original_url": "https://short.example.org/post",
                "canonical_url": "https://short.example.org/post",
                "status": "FAILED",
                "error_code": "EXTRACTION_TIMEOUT",
                "error_message": "Temporary timeout on retry",
            }
        ],
    )

    sources, total = repo.list_execution_sources(
        execution.id,
        owner_token="source-owner-token",
    )
    assert total == 2
    assert sources[0].discovered_by_queries == ["python asyncio", "asyncio taskgroup"]
    assert "Much richer snippet" in sources[0].snippet

    redirected_row = next(r for r in sources if r.domain == "short.example.org")
    assert redirected_row.extraction_status == "EXTRACTED"
    assert redirected_row.extracted_text == "Clean extracted body text from article."
    assert redirected_row.final_url == "https://publisher.example.org/full-article"
    assert "last_reextraction_error" in redirected_row.metadata_json

    # Execution deletion cascades cleanly to research_sources
    with sqlite_db.session_scope() as session:
        session.execute(
            text("DELETE FROM research_executions WHERE id = :eid"),
            {"eid": execution.id.hex},
        )
    with sqlite_db.session_scope() as session:
        remaining = session.execute(
            text("SELECT count(*) FROM research_sources")
        ).scalar_one()
        assert remaining == 0


def test_phase5_evidence_claims_conflicts_and_report_cascade_persistence(
    sqlite_db: DatabaseManager,
) -> None:
    event_svc = ExecutionEventService(sqlite_db)
    repo = ResearchRepository(sqlite_db, event_svc)

    _, execution = repo.create_session_and_execution(
        original_objective="Phase 5 DB lifecycle test",
        normalized_objective="Phase 5 DB lifecycle test",
        owner_token="p5-owner",
    )

    src_id = uuid4()
    repo.persist_search_sources(
        execution.id,
        [
            {
                "source_id": str(src_id),
                "title": "PostgreSQL Docs",
                "url": "https://www.postgresql.org/docs/current/",
                "canonical_url": "https://www.postgresql.org/docs/current",
                "domain": "www.postgresql.org",
                "provider": "tavily",
                "snippet": "PostgreSQL ACID guarantees.",
                "final_score": 0.9,
            }
        ],
    )

    ev = EvidenceRecordSchema(
        evidence_id=uuid4(),
        execution_id=execution.id,
        source_id=src_id,
        source_url="https://www.postgresql.org/docs/current/",
        canonical_url="https://www.postgresql.org/docs/current",
        source_title="PostgreSQL Docs",
        domain="www.postgresql.org",
        supporting_text="PostgreSQL provides strict ACID transactional guarantees.",
        exact_quote="PostgreSQL provides strict ACID transactional guarantees.",
        quote_hash="quote-hash-1",
        retrieved_at=datetime.now(timezone.utc),
    )
    inserted_ev = repo.replace_execution_evidence(execution.id, [ev])
    assert inserted_ev == 1

    # Duplicate quote_hash on same execution violates unique index cleanly
    with pytest.raises(IntegrityError):
        with sqlite_db.session_scope() as session:
            session.add(
                EvidenceRecord(
                    execution_id=execution.id,
                    source_id=src_id,
                    source_url=ev.source_url,
                    canonical_url=ev.canonical_url,
                    source_title=ev.source_title,
                    domain=ev.domain,
                    supporting_text=ev.supporting_text,
                    exact_quote=ev.exact_quote,
                    quote_hash="quote-hash-1",
                    evidence_type=EvidenceType.TECHNICAL_FACT.value,
                    verification_status="VERIFIED",
                )
            )

    claim = ResearchClaimSchema(
        execution_id=execution.id,
        claim_text="PostgreSQL enforces strict ACID transactional guarantees.",
        claim_category=ClaimCategory.FACTUAL,
        importance=ClaimImportance.HIGH,
        evidence_ids=[ev.evidence_id],
        support_status=ClaimSupportStatus.SUPPORTED,
        confidence_score=0.9,
        confidence_label="HIGH",
    )
    link = ClaimEvidenceLinkSchema(
        execution_id=execution.id,
        claim_id=claim.claim_id,
        evidence_id=ev.evidence_id,
        source_id=src_id,
        stance=ClaimRelationStance.SUPPORTS,
        relevance_score=0.95,
        rationale_summary="Direct quote",
    )
    conflict = ResearchConflictSchema(
        execution_id=execution.id,
        claim_ids=[claim.claim_id],
        side_a_evidence_ids=[ev.evidence_id],
        side_b_evidence_ids=[ev.evidence_id],
        conflict_category=ConflictCategory.CONTEXTUAL_DIFFERENCE,
        description="Version context difference noted.",
        severity=ConflictSeverity.LOW,
        resolution_status=ConflictResolutionStatus.CONTEXTUALLY_EXPLAINED,
    )
    repo.replace_execution_claims_and_conflicts(
        execution.id,
        evidence_items=[ev],
        claims=[claim],
        claim_links=[link],
        conflicts=[conflict],
    )

    rep_schema = ResearchReportSchema(
        execution_id=execution.id,
        research_goal="Phase 5 DB lifecycle test",
        title="PG ACID Report",
        status=ReportStatus.COMPLETED,
        provider="gemini",
        model="mock-gemini",
        executive_summary="Summary",
        research_objectives=["Verify ACID"],
        research_methodology="Methodology",
        conclusion="Supported.",
        quality_summary=CoverageMetricsSummary(evidence_coverage_pct=100.0),
        markdown_content="# PG ACID Report",
    )
    bogus_ev_id = uuid4()
    saved_report = repo.save_research_report(
        execution_id=execution.id,
        report=rep_schema,
        citation_results=[
            CitationValidationItem(
                citation_key="finding:F1:valid",
                target_type="REPORT_FINDING",
                claimed_source_id=src_id,
                claimed_evidence_id=ev.evidence_id,
                claimed_claim_id=claim.claim_id,
                status=CitationValidationStatus.VALID,
                valid=True,
                message="OK",
            ),
            # Diagnostic entry for non-existent evidence UUID must persist cleanly with FK NULL!
            CitationValidationItem(
                citation_key="finding:F2:bad",
                target_type="REPORT_FINDING",
                claimed_evidence_id=bogus_ev_id,
                status=CitationValidationStatus.INVALID_EVIDENCE,
                valid=False,
                message="Bogus ID caught",
            ),
        ],
    )
    row_rep, cit_rows = repo.get_execution_report(execution.id, owner_token="p5-owner")
    assert row_rep.id == saved_report.report_id
    assert len(cit_rows) == 2
    assert any(not c.valid and c.evidence_id is None for c in cit_rows)

    # UniqueConstraint prevents duplicate research_reports rows per execution_id
    with pytest.raises(IntegrityError):
        with sqlite_db.session_scope() as session:
            session.add(
                ResearchReportRecord(
                    execution_id=execution.id,
                    title="Dup Report",
                    research_goal="Dup",
                    status=ReportStatus.COMPLETED.value,
                    provider="gemini",
                    report_json={},
                    markdown_content="# Dup",
                )
            )

    # Cascade delete execution wipes Phase 5 entities cleanly
    with sqlite_db.session_scope() as session:
        session.execute(
            text("DELETE FROM research_executions WHERE id = :eid"),
            {"eid": execution.id.hex},
        )
    with sqlite_db.session_scope() as session:
        assert session.execute(text("SELECT count(*) FROM evidence_records")).scalar_one() == 0
        assert session.execute(text("SELECT count(*) FROM research_reports")).scalar_one() == 0
        assert session.execute(text("SELECT count(*) FROM report_citations")).scalar_one() == 0


def test_phase6_alembic_upgrade_downgrade_idempotency_uniqueness_and_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "phase6_migration.db"
    db_url = f"sqlite+pysqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        backend_dir = Path(__file__).resolve().parents[2]
        alembic_cfg = Config(str(backend_dir / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        command.upgrade(alembic_cfg, "head")

        db = DatabaseManager(db_url)
        try:
            assert db.backend_name == "sqlite"
            assert db.check_health() is True
            assert db.pool_status()["backend"] == "sqlite"

            insp = inspect(db.engine)
            exec_cols = {col["name"] for col in insp.get_columns("research_executions")}
            assert {
                "worker_id",
                "lease_expires_at",
                "last_heartbeat_at",
                "execution_deadline_at",
                "current_stage",
                "current_task_id",
                "recovery_attempts",
                "max_recovery_attempts",
                "last_checkpoint_json",
                "cancellation_requested",
                "cancellation_reason",
            }.issubset(exec_cols)
            assert "idempotency_records" in insp.get_table_names()

            from app.persistence.models import IdempotencyRecord

            # Unique constraint rejects duplicate (scope_key, operation, idempotency_key)
            with db.session_scope() as session:
                session.add(
                    IdempotencyRecord(
                        scope_key="scope-a",
                        operation="research_create",
                        idempotency_key="key-1",
                        request_hash="h1",
                        status="COMPLETED",
                        response_status_code=202,
                        response_body_json={"ok": True},
                        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                    )
                )
            with pytest.raises(IntegrityError):
                with db.session_scope() as session:
                    session.add(
                        IdempotencyRecord(
                            scope_key="scope-a",
                            operation="research_create",
                            idempotency_key="key-1",
                            request_hash="h1",
                            status="IN_PROGRESS",
                            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                        )
                    )

            # Rollback on mid-transaction exception preserves clean DB state
            with pytest.raises(RuntimeError):
                with db.session_scope() as session:
                    session.add(
                        IdempotencyRecord(
                            scope_key="scope-rollback",
                            operation="research_create",
                            idempotency_key="key-rollback",
                            request_hash="h2",
                            status="IN_PROGRESS",
                            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                        )
                    )
                    raise RuntimeError("boom")
            with db.session_scope() as session:
                count_rb = session.execute(
                    text("SELECT count(*) FROM idempotency_records WHERE scope_key = 'scope-rollback'")
                ).scalar_one()
                assert count_rb == 0
        finally:
            db.dispose()

        # Verify clean downgrade to Phase 5 (0003) and re-upgrade to head
        command.downgrade(alembic_cfg, "0003_phase5_evidence_and_reports")
        check_db = DatabaseManager(db_url)
        try:
            insp_down = inspect(check_db.engine)
            assert "idempotency_records" not in insp_down.get_table_names()
            exec_cols_down = {col["name"] for col in insp_down.get_columns("research_executions")}
            assert "lease_expires_at" not in exec_cols_down
        finally:
            check_db.dispose()

        command.upgrade(alembic_cfg, "head")
        bad_db = DatabaseManager("sqlite+pysqlite:///nonexistent_dir_does_not_exist_12345/db.sqlite")
        try:
            assert bad_db.check_health() is False
        finally:
            bad_db.dispose()
    finally:
        get_settings.cache_clear()
