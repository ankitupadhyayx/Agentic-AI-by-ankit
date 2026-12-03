"""Integration tests for Phase 6 recovery, checkpoints, leases, idempotency, and shutdown drain."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

from app.classification.schemas import IntentCategory
from app.core.config import Settings
from app.llm.base import LLMProvider
from app.llm.schemas import LLMResponse, StructuredGenerationRequest, TokenUsage
from app.main import create_app
from app.orchestration.cancellation import CancellationToken
from app.orchestration.orchestrator import TaskOrchestrator
from app.orchestration.policies import OrchestrationLimits
from app.orchestration.recovery import ExecutionRecoveryService
from app.orchestration.schemas import ExecutionEventType, ExecutionStatus
from app.persistence.database import Base, DatabaseManager
from app.persistence.event_service import ExecutionEventService
from app.persistence.idempotency import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
    IdempotencyService,
    compute_request_hash,
)
from app.persistence.models import ResearchExecution
from app.persistence.repositories import ResearchRepository, SqlAlchemyExecutionStore
from app.planning.dependency_graph import TaskDependencyGraph
from app.planning.planner import PlannedExecutionArtifact, ResearchPlanner
from app.planning.schemas import ResearchPlan, ResearchTask, TaskStatus, TaskType
from app.planning.validator import PlanValidator
from app.tools.base import BaseTool
from app.tools.registry import ToolRegistry


class CountingIn(BaseModel):
    step: str = "x"


class CountingOut(BaseModel):
    step: str
    runs: int


class CountingTool(BaseTool[CountingIn, CountingOut]):
    def __init__(self) -> None:
        self.calls: dict[str, int] = {}

    @property
    def name(self) -> str:
        return "calculator"

    @property
    def description(self) -> str:
        return "Deterministic counting probe tool."

    @property
    def input_description(self) -> str:
        return '{"step": str}'

    @property
    def output_description(self) -> str:
        return '{"step": str, "runs": int}'

    @property
    def input_schema(self) -> type[CountingIn]:
        return CountingIn

    @property
    def output_schema(self) -> type[CountingOut]:
        return CountingOut

    async def _execute(self, parsed_input: CountingIn) -> CountingOut:
        count = self.calls.get(parsed_input.step, 0) + 1
        self.calls[parsed_input.step] = count
        return CountingOut(step=parsed_input.step, runs=count)


class StubPlannerLLM(LLMProvider):
    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return "gemini-mock"

    async def generate_structured(
        self, request: StructuredGenerationRequest, response_schema: type[BaseModel]
    ) -> LLMResponse:
        raise AssertionError("Not expected when plan already persisted.")

    async def close(self) -> None:
        return None


def _build_file_db(tmp_path) -> tuple[DatabaseManager, ResearchRepository, ExecutionEventService, SqlAlchemyExecutionStore]:
    db_path = tmp_path / "phase6_recovery.db"
    db = DatabaseManager(f"sqlite+pysqlite:///{db_path.as_posix()}")
    Base.metadata.create_all(db.engine)
    events = ExecutionEventService(db)
    repo = ResearchRepository(db, events)
    store = SqlAlchemyExecutionStore(repo, events)
    return db, repo, events, store


@pytest.mark.asyncio
async def test_recovery_resumes_pending_and_retryable_tasks_without_repeating_succeeded(tmp_path) -> None:
    db, repo, events, store = _build_file_db(tmp_path)
    try:
        counting_tool = CountingTool()
        registry = ToolRegistry()
        registry.register(counting_tool)
        planner = ResearchPlanner(
            llm_provider=StubPlannerLLM(),
            tool_registry=registry,
            validator=PlanValidator(tool_registry=registry),
        )
        orchestrator = TaskOrchestrator(
            planner=planner,
            tool_registry=registry,
            store=store,
            limits=OrchestrationLimits(max_task_retries=1, task_retry_backoff_seconds=0.0),
            worker_id="worker-recovery",
        )

        _, exec_row = repo.create_session_and_execution(
            original_objective="Verify crash resumption",
            normalized_objective="Verify crash resumption",
            max_recovery_attempts=2,
        )
        repo.transition_execution_status(
            exec_row.id,
            expected_from=ExecutionStatus.PENDING,
            to_status=ExecutionStatus.PLANNING,
        )
        t1 = ResearchTask(
            task_id="t1",
            title="Already completed task",
            description="Completed before crash",
            task_type=TaskType.ANALYSIS,
            assigned_tool="calculator",
            dependencies=[],
            input_parameters={"step": "step1"},
            expected_output="Done",
        )
        t2 = ResearchTask(
            task_id="t2",
            title="Interrupted retryable task",
            description="Was RUNNING during crash",
            task_type=TaskType.ANALYSIS,
            assigned_tool="calculator",
            dependencies=["t1"],
            input_parameters={"step": "step2"},
            expected_output="Done",
        )
        t3 = ResearchTask(
            task_id="t3",
            title="Pending downstream task",
            description="Depends on t2",
            task_type=TaskType.ANALYSIS,
            assigned_tool="calculator",
            dependencies=["t2"],
            input_parameters={"step": "step3"},
            expected_output="Done",
        )
        plan = ResearchPlan(
            objective="Verify crash resumption",
            summary="Three step plan",
            tasks=[t1, t2, t3],
            estimated_task_count=3,
        )
        repo.save_validated_plan(exec_row.id, plan)
        repo.transition_execution_status(
            exec_row.id,
            expected_from=ExecutionStatus.PLANNING,
            to_status=ExecutionStatus.RUNNING,
        )
        repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.READY)
        repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.RUNNING)
        repo.update_task_state(
            plan.plan_id,
            "t1",
            status=TaskStatus.SUCCEEDED,
            attempt_count=1,
            result_json={"step": "step1", "runs": 1},
        )
        repo.update_task_state(plan.plan_id, "t2", status=TaskStatus.READY)
        repo.update_task_state(
            plan.plan_id,
            "t2",
            status=TaskStatus.RUNNING,
            attempt_count=0,
        )

        recovery = ExecutionRecoveryService(repo, worker_id="worker-recovery", lease_seconds=30)
        report = recovery.recover_interrupted_executions(active_execution_ids=set())
        assert exec_row.id in report.resumable_execution_ids

        resumed = await orchestrator.resume(
            execution_id=exec_row.id,
            cancellation_token=CancellationToken(),
        )
        assert resumed.final_status == ExecutionStatus.COMPLETED
        # Completed task t1 MUST NEVER re-run; only t2 and t3 run!
        assert counting_tool.calls == {"step2": 1, "step3": 1}

        updated_exec = repo.get_execution_for_caller(exec_row.id, load_plans=True)
        assert updated_exec.status == ExecutionStatus.COMPLETED.value
        assert updated_exec.recovery_attempts == 1
        assert updated_exec.worker_id is None
        event_rows, _ = events.list_events(exec_row.id, limit=50)
        assert any(e.event_type == ExecutionEventType.EXECUTION_RECOVERED.value for e in event_rows)
    finally:
        db.dispose()


@pytest.mark.asyncio
async def test_recovery_policies_active_lease_expiry_cap_cancel_non_retryable_and_validating(tmp_path) -> None:
    db, repo, _events, store = _build_file_db(tmp_path)
    try:
        now = datetime.now(timezone.utc)
        registry = ToolRegistry()
        registry.register(CountingTool())
        planner = ResearchPlanner(
            llm_provider=StubPlannerLLM(),
            tool_registry=registry,
            validator=PlanValidator(tool_registry=registry),
        )
        orchestrator = TaskOrchestrator(
            planner=planner,
            tool_registry=registry,
            store=store,
            worker_id="worker-new",
            auto_run_evidence_pipeline=False,
        )

        def _seed_running_exec(
            *,
            worker_id: str | None = None,
            lease_expires_at: datetime | None = None,
            deadline_at: datetime | None = None,
            recovery_attempts: int = 0,
            max_recovery_attempts: int = 2,
            cancellation_requested: bool = False,
            task_status: TaskStatus = TaskStatus.RUNNING,
            task_params: dict | None = None,
            exec_status: ExecutionStatus = ExecutionStatus.RUNNING,
        ):
            _, e = repo.create_session_and_execution(
                original_objective="Policy test",
                normalized_objective="Policy test",
                execution_deadline_at=deadline_at,
                max_recovery_attempts=max_recovery_attempts,
            )
            repo.transition_execution_status(
                e.id, expected_from=ExecutionStatus.PENDING, to_status=ExecutionStatus.PLANNING
            )
            task = ResearchTask(
                task_id="t1",
                title="Probe",
                description="Probe task",
                task_type=TaskType.ANALYSIS,
                assigned_tool="calculator",
                dependencies=[],
                input_parameters=task_params or {"step": "s"},
                expected_output="out",
            )
            plan = ResearchPlan(objective="Policy test", summary="Policy test plan", tasks=[task], estimated_task_count=1)
            repo.save_validated_plan(e.id, plan)
            repo.transition_execution_status(
                e.id, expected_from=ExecutionStatus.PLANNING, to_status=ExecutionStatus.RUNNING
            )
            repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.READY)
            if task_status in {TaskStatus.RUNNING, TaskStatus.SUCCEEDED}:
                repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.RUNNING)
            if task_status == TaskStatus.SUCCEEDED:
                repo.update_task_state(plan.plan_id, "t1", status=TaskStatus.SUCCEEDED)
            if exec_status == ExecutionStatus.VALIDATING:
                repo.transition_execution_status(
                    e.id, expected_from=ExecutionStatus.RUNNING, to_status=ExecutionStatus.VALIDATING
                )
            with db.session_scope() as session:
                row = session.get(ResearchExecution, e.id)
                assert row is not None
                row.worker_id = worker_id
                row.lease_expires_at = lease_expires_at
                row.recovery_attempts = recovery_attempts
                row.cancellation_requested = cancellation_requested
            return e.id

        # 1. Active external lease -> skipped
        active_lease_id = _seed_running_exec(
            worker_id="other-live-worker",
            lease_expires_at=now + timedelta(minutes=5),
        )
        # 2. Expired external lease -> recovered
        expired_lease_id = _seed_running_exec(
            worker_id="dead-worker",
            lease_expires_at=now - timedelta(seconds=10),
        )
        # 3. Recovery cap exhausted -> FAILED
        capped_id = _seed_running_exec(recovery_attempts=2, max_recovery_attempts=2)
        # 4. Deadline expired -> FAILED
        expired_exec_id = _seed_running_exec(deadline_at=now - timedelta(seconds=5))
        # 5. Cancelled -> CANCELLED
        cancelled_id = _seed_running_exec(cancellation_requested=True)
        # 6. Non-retryable running task -> FAILED
        non_retryable_id = _seed_running_exec(task_params={"step": "s", "non_retryable": True})
        # 7. VALIDATING checkpoint -> resumes finalization cleanly
        validating_id = _seed_running_exec(
            exec_status=ExecutionStatus.VALIDATING,
            task_status=TaskStatus.SUCCEEDED,
        )

        recovery = ExecutionRecoveryService(repo, worker_id="worker-new", lease_seconds=30)
        report = recovery.recover_interrupted_executions(active_execution_ids=set(), now=now)

        assert active_lease_id in report.skipped_active_lease_ids
        assert expired_lease_id in report.resumable_execution_ids
        assert capped_id in report.finalized_failed_ids
        assert expired_exec_id in report.expired_ids
        assert cancelled_id in report.cancelled_ids
        assert non_retryable_id in report.finalized_failed_ids
        assert validating_id in report.resumable_execution_ids

        assert repo.get_execution_for_caller(capped_id).error_code == "RECOVERY_LIMIT_EXCEEDED"
        assert repo.get_execution_for_caller(expired_exec_id).error_code == "EXECUTION_EXPIRED"
        assert repo.get_execution_for_caller(cancelled_id).status == ExecutionStatus.CANCELLED.value
        assert repo.get_execution_for_caller(non_retryable_id).error_code == "NON_RETRYABLE_TASK_INTERRUPTED"

        val_res = await orchestrator.resume(
            execution_id=validating_id,
            cancellation_token=CancellationToken(),
        )
        assert val_res.final_status == ExecutionStatus.COMPLETED
    finally:
        db.dispose()


def test_idempotency_api_replay_conflict_race_expiry_reports_and_drain_shutdown(tmp_path) -> None:
    db_file = tmp_path / "phase6_api_idem.db"
    settings = Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{db_file.as_posix()}",
        GEMINI_ENABLED=False,
        TAVILY_ENABLED=False,
        RATE_LIMIT_REQUESTS=50,
        RATE_LIMIT_RESEARCH_REQUESTS=50,
        RATE_LIMIT_REPORT_REQUESTS=50,
        IDEMPOTENCY_TTL_SECONDS=60,
        LOG_LEVEL="WARNING",
    )
    app = create_app(settings=settings)
    Base.metadata.create_all(app.state.db_manager.engine)
    with TestClient(app) as client:
        # Invalid key format rejected cleanly
        bad_key = client.post(
            "/api/v1/research",
            json={"message": "Compare PostgreSQL vacuum strategies"},
            headers={"Idempotency-Key": "invalid key with spaces!!"},
        )
        assert bad_key.status_code == 400
        assert bad_key.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

        # 1. First create with Idempotency-Key creates execution
        payload = {"message": "Compare PostgreSQL MVCC and vacuum tuning strategies"}
        r1 = client.post(
            "/api/v1/research",
            json=payload,
            headers={"Idempotency-Key": "create-req-001", "X-Session-Token": "user-a"},
        )
        assert r1.status_code == 202
        exec_id = r1.json()["execution_id"]

        # 2. Replay with identical key and payload returns cached response
        r2 = client.post(
            "/api/v1/research",
            json=payload,
            headers={"Idempotency-Key": "create-req-001", "X-Session-Token": "user-a"},
        )
        assert r2.status_code == 202
        assert r2.headers.get("x-idempotent-replay") == "true"
        assert r2.json()["execution_id"] == exec_id

        # 3. Same key + different payload -> 409 IDEMPOTENCY_KEY_CONFLICT
        r_conflict = client.post(
            "/api/v1/research",
            json={"message": "Different research objective altogether"},
            headers={"Idempotency-Key": "create-req-001", "X-Session-Token": "user-a"},
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

        # 4. Same key under different user scope succeeds independently
        r_other_user = client.post(
            "/api/v1/research",
            json={"message": "Different research objective altogether"},
            headers={"Idempotency-Key": "create-req-001", "X-Session-Token": "user-b"},
        )
        assert r_other_user.status_code == 202
        assert r_other_user.json()["execution_id"] != exec_id

        # 5. Concurrent in-progress claim raises IdempotencyInProgressError (409)
        idem: IdempotencyService = app.state.idempotency_service
        claim = idem.begin(
            scope_key="manual-scope",
            operation="research_create",
            idempotency_key="inflight-1",
            request_hash=compute_request_hash({"m": 1}),
        )
        assert claim.mode == "NEW"
        with pytest.raises(IdempotencyInProgressError):
            idem.begin(
                scope_key="manual-scope",
                operation="research_create",
                idempotency_key="inflight-1",
                request_hash=compute_request_hash({"m": 1}),
            )
        with pytest.raises(IdempotencyConflictError):
            idem.begin(
                scope_key="manual-scope",
                operation="research_create",
                idempotency_key="inflight-1",
                request_hash=compute_request_hash({"m": 2}),
            )

        # 6. Drain mode rejects new submissions with 503 SERVICE_SHUTTING_DOWN & readiness 503
        app.state.execution_manager.begin_drain()
        assert client.get("/api/v1/health/ready").status_code == 503
        draining_resp = client.post(
            "/api/v1/research",
            json={"message": "Compare FastAPI vs Litestar under high load"},
        )
        assert draining_resp.status_code == 503
        assert draining_resp.json()["error"]["code"] == "SERVICE_SHUTTING_DOWN"


def test_report_generation_idempotency_replay_conflict_and_expiration(tmp_path) -> None:
    from app.evidence.schemas import CoverageMetricsSummary, ReportStatus, ResearchReportSchema

    db_file = tmp_path / "phase6_report_idem.db"
    settings = Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL=f"sqlite+pysqlite:///{db_file.as_posix()}",
        GEMINI_ENABLED=False,
        TAVILY_ENABLED=False,
        RATE_LIMIT_REQUESTS=50,
        RATE_LIMIT_REPORT_REQUESTS=50,
        IDEMPOTENCY_TTL_SECONDS=60,
        LOG_LEVEL="WARNING",
    )
    app = create_app(settings=settings)
    Base.metadata.create_all(app.state.db_manager.engine)
    with TestClient(app) as client:
        repo: ResearchRepository = app.state.research_repository
        _, execution = repo.create_session_and_execution(
            original_objective="Report idempotency check",
            normalized_objective="Report idempotency check",
            owner_token="rep-owner",
        )
        repo.transition_execution_status(
            execution.id, expected_from=ExecutionStatus.PENDING, to_status=ExecutionStatus.PLANNING
        )
        repo.transition_execution_status(
            execution.id, expected_from=ExecutionStatus.PLANNING, to_status=ExecutionStatus.RUNNING
        )
        repo.transition_execution_status(
            execution.id, expected_from=ExecutionStatus.RUNNING, to_status=ExecutionStatus.VALIDATING
        )
        repo.transition_execution_status(
            execution.id, expected_from=ExecutionStatus.VALIDATING, to_status=ExecutionStatus.COMPLETED
        )

        class FakePipelineResult:
            created_new_report = True

        pipeline_calls = 0

        async def fake_run_full_pipeline(**kwargs):
            nonlocal pipeline_calls
            pipeline_calls += 1
            rep_schema = ResearchReportSchema(
                execution_id=execution.id,
                research_goal="Report idempotency check",
                title="Deterministic Test Report",
                status=ReportStatus.COMPLETED,
                provider="gemini",
                model="mock-model",
                executive_summary="Clean summary.",
                research_objectives=["Verify report idempotency"],
                research_methodology="Deterministic fixture",
                conclusion="Verified.",
                quality_summary=CoverageMetricsSummary(evidence_coverage_pct=100.0),
                markdown_content="# Deterministic Test Report\nClean summary.",
            )
            repo.save_research_report(
                execution_id=execution.id,
                report=rep_schema,
                citation_results=[],
            )
            return FakePipelineResult()

        app.state.evidence_service.run_full_pipeline = fake_run_full_pipeline

        r1 = client.post(
            f"/api/v1/research/{execution.id}/report",
            json={"regenerate": False},
            headers={"Idempotency-Key": "rep-key-1", "X-Session-Token": "rep-owner"},
        )
        assert r1.status_code == 200
        report_id = r1.json()["report_id"]
        assert pipeline_calls == 1

        # Replay returns cached report without invoking evidence_service again
        r2 = client.post(
            f"/api/v1/research/{execution.id}/report",
            json={"regenerate": False},
            headers={"Idempotency-Key": "rep-key-1", "X-Session-Token": "rep-owner"},
        )
        assert r2.status_code == 200
        assert r2.headers.get("x-idempotent-replay") == "true"
        assert r2.json()["report_id"] == report_id
        assert pipeline_calls == 1

        # Same key with regenerate=True conflicts (409)
        r_conflict = client.post(
            f"/api/v1/research/{execution.id}/report",
            json={"regenerate": True},
            headers={"Idempotency-Key": "rep-key-1", "X-Session-Token": "rep-owner"},
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

        # Purge expired records reclaims ledger cleanly
        idem: IdempotencyService = app.state.idempotency_service
        purged = idem.purge_expired(now=datetime.now(timezone.utc) + timedelta(hours=2))
        assert purged >= 1


@pytest.mark.asyncio
async def test_graceful_shutdown_drain_checkpoints_and_resumes_cleanly(tmp_path) -> None:
    import asyncio
    from app.orchestration.execution_manager import InProcessExecutionManager

    db, repo, events, store = _build_file_db(tmp_path)
    try:
        completed_steps: list[str] = []
        started_step2 = asyncio.Event()

        class SlowSecondStepTool(BaseTool[CountingIn, CountingOut]):
            @property
            def name(self) -> str:
                return "calculator"

            @property
            def description(self) -> str:
                return "Slow step 2 probe"

            @property
            def input_description(self) -> str:
                return '{"step": str}'

            @property
            def output_description(self) -> str:
                return '{"step": str, "runs": int}'

            @property
            def input_schema(self) -> type[CountingIn]:
                return CountingIn

            @property
            def output_schema(self) -> type[CountingOut]:
                return CountingOut

            async def _execute(self, parsed_input: CountingIn) -> CountingOut:
                if parsed_input.step == "step2":
                    started_step2.set()
                    await asyncio.sleep(5.0)
                completed_steps.append(parsed_input.step)
                return CountingOut(step=parsed_input.step, runs=1)

        registry1 = ToolRegistry()
        registry1.register(SlowSecondStepTool())
        planner1 = ResearchPlanner(
            llm_provider=StubPlannerLLM(),
            tool_registry=registry1,
            validator=PlanValidator(tool_registry=registry1),
        )
        t1 = ResearchTask(
            task_id="t1",
            title="Step 1",
            description="Step 1",
            task_type=TaskType.ANALYSIS,
            assigned_tool="calculator",
            dependencies=[],
            input_parameters={"step": "step1"},
            expected_output="ok",
        )
        t2 = ResearchTask(
            task_id="t2",
            title="Step 2",
            description="Step 2",
            task_type=TaskType.ANALYSIS,
            assigned_tool="calculator",
            dependencies=["t1"],
            input_parameters={"step": "step2"},
            expected_output="ok",
        )
        plan = ResearchPlan(objective="Drain resume", summary="Drain test", tasks=[t1, t2], estimated_task_count=2)
        artifact = PlannedExecutionArtifact(
            plan=plan,
            graph=TaskDependencyGraph(plan.tasks),
            provider_name="gemini",
            model_name="mock-model",
            latency_ms=1.0,
            planning_attempts=1,
            token_usage={},
        )

        async def _pre_planned(_obj: str):
            return artifact

        planner1.create_plan = _pre_planned  # type: ignore[method-assign]

        orch1 = TaskOrchestrator(
            planner=planner1,
            tool_registry=registry1,
            store=store,
            worker_id="worker-1",
            heartbeat_interval_seconds=0.1,
            auto_run_evidence_pipeline=False,
        )
        mgr1 = InProcessExecutionManager(orchestrator=orch1, store=store)

        _, exec_row = repo.create_session_and_execution(
            original_objective="Drain resume",
            normalized_objective="Drain resume",
            max_recovery_attempts=2,
        )
        mgr1.submit_execution(execution_id=exec_row.id, objective="Drain resume")
        await asyncio.wait_for(started_step2.wait(), timeout=3.0)

        # Shutdown drain checkpoints cleanly WITHOUT marking CANCELLED!
        await mgr1.shutdown(timeout_seconds=1.5, drain_for_resume=True)
        mid_row = repo.get_execution_for_caller(exec_row.id)
        assert mid_row.status == ExecutionStatus.RUNNING.value
        assert mid_row.worker_id is None
        assert completed_steps == ["step1"]

        # New worker boots up, recovers checkpoint, and resumes without re-running step1
        fast_tool = CountingTool()
        registry2 = ToolRegistry()
        registry2.register(fast_tool)
        planner2 = ResearchPlanner(
            llm_provider=StubPlannerLLM(),
            tool_registry=registry2,
            validator=PlanValidator(tool_registry=registry2),
        )
        orch2 = TaskOrchestrator(
            planner=planner2,
            tool_registry=registry2,
            store=store,
            worker_id="worker-2",
            auto_run_evidence_pipeline=False,
        )
        recovery = ExecutionRecoveryService(repo, worker_id="worker-2")
        mgr2 = InProcessExecutionManager(
            orchestrator=orch2,
            store=store,
            recovery_service=recovery,
        )
        recovered_ids = mgr2.recover_interrupted_on_startup(auto_resume=True)
        assert exec_row.id in recovered_ids
        res = await mgr2.wait_for_execution(exec_row.id, timeout=5.0)
        assert res is not None and res.final_status == ExecutionStatus.COMPLETED
        assert fast_tool.calls == {"step2": 1}
    finally:
        db.dispose()
