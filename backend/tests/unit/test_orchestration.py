"""Unit tests for state machines, scheduling, concurrency, retries, budgets, and cancellation."""

import asyncio
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel
import pytest

from app.orchestration.cancellation import CancellationToken
from app.orchestration.exceptions import InvalidStateTransitionError
from app.orchestration.orchestrator import TaskOrchestrator
from app.orchestration.policies import OrchestrationLimits
from app.orchestration.schemas import (
    ExecutionEventType,
    ExecutionPersistencePort,
    ExecutionStatus,
)
from app.orchestration.state_machine import ExecutionStateMachine, TaskStateMachine
from app.planning.dependency_graph import TaskDependencyGraph
from app.planning.planner import PlannedExecutionArtifact, ResearchPlanner
from app.planning.schemas import ResearchPlan, ResearchTask, TaskStatus, TaskType
from app.planning.validator import PlanValidator
from app.tools.base import BaseTool
from app.tools.calculator import CalculatorTool
from app.tools.exceptions import ToolExecutionError
from app.tools.registry import ToolRegistry


class InMemoryExecutionStore(ExecutionPersistencePort):
    def __init__(self) -> None:
        self.execution_statuses: list[ExecutionStatus] = []
        self.events: list[dict[str, Any]] = []
        self.task_updates: list[tuple[str, TaskStatus]] = []
        self.saved_plans: list[ResearchPlan] = []

    async def transition_execution_status(
        self,
        execution_id: UUID,
        *,
        expected_from: ExecutionStatus,
        to_status: ExecutionStatus,
        error_code: str | None = None,
        error_summary: str | None = None,
        execution_metadata_patch: dict[str, Any] | None = None,
    ) -> None:
        self.execution_statuses.append(to_status)

    async def save_validated_plan(
        self,
        execution_id: UUID,
        plan: ResearchPlan,
        *,
        validation_status: str = "VALIDATED",
    ) -> None:
        self.saved_plans.append(plan)

    async def update_task_state(
        self,
        plan_id: UUID,
        task_id: str,
        *,
        status: TaskStatus,
        attempt_count: int | None = None,
        result_json: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_summary: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        self.task_updates.append((task_id, status))

    async def record_event(
        self,
        execution_id: UUID,
        *,
        event_type: ExecutionEventType,
        status: str,
        task_id: str | None = None,
        tool_name: str | None = None,
        input_summary: str | None = None,
        output_summary: str | None = None,
        duration_ms: float | None = None,
        error_code: str | None = None,
    ) -> None:
        self.events.append(
            {
                "event_type": event_type,
                "status": status,
                "task_id": task_id,
                "tool_name": tool_name,
                "error_code": error_code,
            }
        )

    async def get_top_source_urls(
        self,
        execution_id: UUID,
        *,
        limit: int = 5,
    ) -> list[str]:
        return []

    async def persist_search_sources(
        self,
        execution_id: UUID,
        sources: list[dict[str, Any]],
    ) -> int:
        return len(sources)

    async def persist_extraction_results(
        self,
        execution_id: UUID,
        items: list[dict[str, Any]],
    ) -> int:
        return len(items)

    async def has_execution_sources(self, execution_id: UUID) -> bool:
        return False

    async def claim_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        execution_deadline_at: datetime | None = None,
        force_if_expired: bool = True,
    ) -> bool:
        return True

    async def update_execution_heartbeat(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        current_stage: str | None = None,
        current_task_id: str | None = None,
        clear_current_task: bool = False,
    ) -> bool:
        return True

    async def release_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str | None = None,
    ) -> None:
        return None

    async def record_execution_checkpoint(
        self,
        execution_id: UUID,
        *,
        stage: str,
        checkpoint_data: dict[str, Any],
        current_task_id: str | None = None,
        record_event: bool = False,
        summary: str | None = None,
    ) -> None:
        return None

    async def is_cancellation_requested(self, execution_id: UUID) -> bool:
        return False

    async def get_execution_with_plan_for_resume(
        self,
        execution_id: UUID,
    ) -> tuple[Any, ResearchPlan | None, dict[str, Any]]:
        raise NotImplementedError


class ProbeIn(BaseModel):
    mode: str = "ok"
    label: str = "x"


class ProbeOut(BaseModel):
    label: str
    call_index: int


class ProbeTool(BaseTool[ProbeIn, ProbeOut]):
    def __init__(self, *, delay: float = 0.0, timeout: float = 1.0) -> None:
        self._delay = delay
        self._timeout = timeout
        self.active_now = 0
        self.max_concurrent_observed = 0
        self.calls_per_label: dict[str, int] = {}
        self.execution_order: list[str] = []

    @property
    def name(self) -> str:
        return "probe"

    @property
    def description(self) -> str:
        return "Deterministic test probe tool."

    @property
    def input_description(self) -> str:
        return '{"mode": "ok|fail_once|fail_always|sleep"}'

    @property
    def output_description(self) -> str:
        return '{"label": str, "call_index": int}'

    @property
    def input_schema(self) -> type[ProbeIn]:
        return ProbeIn

    @property
    def output_schema(self) -> type[ProbeOut]:
        return ProbeOut

    @property
    def timeout_seconds(self) -> float:
        return self._timeout

    async def _execute(self, parsed_input: ProbeIn) -> ProbeOut:
        self.active_now += 1
        self.max_concurrent_observed = max(self.max_concurrent_observed, self.active_now)
        count = self.calls_per_label.get(parsed_input.label, 0) + 1
        self.calls_per_label[parsed_input.label] = count
        self.execution_order.append(parsed_input.label)
        try:
            if parsed_input.mode == "sleep" or self._delay > 0:
                await asyncio.sleep(self._delay or 0.3)
            if parsed_input.mode == "fail_always":
                raise ToolExecutionError(self.name, "Permanent failure.", retryable=False)
            if parsed_input.mode == "fail_once" and count == 1:
                raise ToolExecutionError(self.name, "Transient failure.", retryable=True)
            return ProbeOut(label=parsed_input.label, call_index=count)
        finally:
            self.active_now -= 1


def _artifact_from_tasks(tasks: list[ResearchTask]) -> PlannedExecutionArtifact:
    plan = ResearchPlan(
        objective="Test orchestration",
        summary="Test plan",
        tasks=tasks,
        estimated_task_count=len(tasks),
    )
    graph = TaskDependencyGraph(tasks)
    return PlannedExecutionArtifact(
        plan=plan,
        graph=graph,
        provider_name="gemini",
        model_name="mock-model",
        latency_ms=10.0,
        planning_attempts=1,
        token_usage={},
    )


def _dummy_orchestrator(
    registry: ToolRegistry,
    store: InMemoryExecutionStore,
    limits: OrchestrationLimits | None = None,
) -> TaskOrchestrator:
    planner = ResearchPlanner(
        llm_provider=None,
        tool_registry=registry,
        validator=PlanValidator(tool_registry=registry),
    )
    return TaskOrchestrator(
        planner=planner,
        tool_registry=registry,
        store=store,
        limits=limits or OrchestrationLimits(),
    )


def test_execution_and_task_state_machines_enforce_valid_transitions() -> None:
    exec_sm = ExecutionStateMachine(ExecutionStatus.PENDING)
    assert exec_sm.transition(ExecutionStatus.PLANNING) == ExecutionStatus.PLANNING
    assert exec_sm.transition(ExecutionStatus.RUNNING) == ExecutionStatus.RUNNING
    assert exec_sm.transition(ExecutionStatus.VALIDATING) == ExecutionStatus.VALIDATING
    assert exec_sm.transition(ExecutionStatus.COMPLETED) == ExecutionStatus.COMPLETED
    assert exec_sm.is_terminal is True
    assert len(exec_sm.history) == 4

    with pytest.raises(InvalidStateTransitionError):
        exec_sm.transition(ExecutionStatus.RUNNING)

    task_sm = TaskStateMachine("t1")
    assert task_sm.transition(TaskStatus.READY) == TaskStatus.READY
    assert task_sm.transition(TaskStatus.RUNNING) == TaskStatus.RUNNING
    assert task_sm.transition(TaskStatus.SUCCEEDED) == TaskStatus.SUCCEEDED
    with pytest.raises(InvalidStateTransitionError):
        task_sm.transition(TaskStatus.FAILED)


async def test_parallel_concurrency_and_dependency_ordering() -> None:
    probe = ProbeTool(delay=0.05)
    reg = ToolRegistry()
    reg.register(probe)
    reg.register(CalculatorTool())
    store = InMemoryExecutionStore()
    orch = _dummy_orchestrator(
        reg, store, limits=OrchestrationLimits(max_parallel_tasks=2)
    )

    tasks = [
        ResearchTask(
            task_id=f"p{i}",
            title=f"Parallel {i}",
            description="Run parallel probe",
            task_type=TaskType.ANALYSIS,
            assigned_tool="probe",
            input_parameters={"mode": "ok", "label": f"p{i}"},
            expected_output="ok",
        )
        for i in range(4)
    ] + [
        ResearchTask(
            task_id="final_calc",
            title="Dependent Calc",
            description="Runs after p0..p3",
            task_type=TaskType.CALCULATION,
            assigned_tool="calculator",
            dependencies=["p0", "p1", "p2", "p3"],
            input_parameters={"expression": "10 + 5"},
            expected_output="15",
        )
    ]

    result = await orch.run(
        execution_id=uuid4(),
        objective="Parallel + dependency check",
        cancellation_token=CancellationToken(),
        pre_planned=_artifact_from_tasks(tasks),
    )

    assert result.final_status == ExecutionStatus.COMPLETED
    assert probe.max_concurrent_observed <= 2
    assert all(count == 1 for count in probe.calls_per_label.values())
    assert result.task_outcomes["final_calc"].result["result"] == 15.0


async def test_partial_execution_blocks_failed_dependents_and_preserves_independent() -> None:
    probe = ProbeTool()
    reg = ToolRegistry()
    reg.register(probe)
    store = InMemoryExecutionStore()
    orch = _dummy_orchestrator(reg, store)

    tasks = [
        ResearchTask(
            task_id="bad_root",
            title="Failing root",
            description="Always fails",
            task_type=TaskType.ANALYSIS,
            assigned_tool="probe",
            input_parameters={"mode": "fail_always", "label": "bad_root"},
            expected_output="none",
        ),
        ResearchTask(
            task_id="blocked_child",
            title="Blocked downstream",
            description="Depends on bad_root",
            task_type=TaskType.ANALYSIS,
            assigned_tool="probe",
            dependencies=["bad_root"],
            input_parameters={"mode": "ok", "label": "blocked_child"},
            expected_output="none",
        ),
        ResearchTask(
            task_id="good_indep",
            title="Independent task",
            description="Should succeed despite bad_root failure",
            task_type=TaskType.ANALYSIS,
            assigned_tool="probe",
            input_parameters={"mode": "ok", "label": "good_indep"},
            expected_output="ok",
        ),
    ]

    result = await orch.run(
        execution_id=uuid4(),
        objective="Partial failure test",
        cancellation_token=CancellationToken(),
        pre_planned=_artifact_from_tasks(tasks),
    )

    assert result.final_status == ExecutionStatus.PARTIAL
    assert result.task_outcomes["bad_root"].status == TaskStatus.FAILED
    assert result.task_outcomes["blocked_child"].status == TaskStatus.BLOCKED
    assert result.task_outcomes["good_indep"].status == TaskStatus.SUCCEEDED
    assert "blocked_child" not in probe.calls_per_label


async def test_retry_recovery_and_tool_budget_and_timeout() -> None:
    probe = ProbeTool()
    reg = ToolRegistry()
    reg.register(probe)
    store = InMemoryExecutionStore()

    # Transient failure retries once and succeeds.
    orch = _dummy_orchestrator(
        reg,
        store,
        limits=OrchestrationLimits(max_task_retries=1, task_retry_backoff_seconds=0.0),
    )
    res_retry = await orch.run(
        execution_id=uuid4(),
        objective="Retry test",
        cancellation_token=CancellationToken(),
        pre_planned=_artifact_from_tasks(
            [
                ResearchTask(
                    task_id="flaky",
                    title="Flaky task",
                    description="Fails once then succeeds",
                    task_type=TaskType.ANALYSIS,
                    assigned_tool="probe",
                    input_parameters={"mode": "fail_once", "label": "flaky"},
                    expected_output="ok",
                    max_retries=1,
                )
            ]
        ),
    )
    assert res_retry.final_status == ExecutionStatus.COMPLETED
    assert res_retry.task_outcomes["flaky"].attempt_count == 2

    # Total tool call budget enforcement (limit 1 across 2 tasks).
    orch_budget = _dummy_orchestrator(
        reg,
        store,
        limits=OrchestrationLimits(max_total_tool_calls=1, max_parallel_tasks=1),
    )
    res_budget = await orch_budget.run(
        execution_id=uuid4(),
        objective="Budget cap",
        cancellation_token=CancellationToken(),
        pre_planned=_artifact_from_tasks(
            [
                ResearchTask(
                    task_id="t1",
                    title="First",
                    description="Uses 1 budget slot",
                    task_type=TaskType.ANALYSIS,
                    assigned_tool="probe",
                    input_parameters={"mode": "ok", "label": "b1"},
                    expected_output="ok",
                    priority=10,
                ),
                ResearchTask(
                    task_id="t2",
                    title="Second",
                    description="Exceeds budget",
                    task_type=TaskType.ANALYSIS,
                    assigned_tool="probe",
                    input_parameters={"mode": "ok", "label": "b2"},
                    expected_output="ok",
                    priority=1,
                ),
            ]
        ),
    )
    assert res_budget.final_status == ExecutionStatus.PARTIAL
    assert res_budget.task_outcomes["t2"].error_code == "EXECUTION_BUDGET_EXCEEDED"

    # Execution overall duration timeout
    slow_probe = ProbeTool(delay=0.3, timeout=1.0)
    reg_slow = ToolRegistry()
    reg_slow.register(slow_probe)
    orch_timeout = _dummy_orchestrator(
        reg_slow,
        store,
        limits=OrchestrationLimits(max_execution_duration_seconds=0.05),
    )
    res_timeout = await orch_timeout.run(
        execution_id=uuid4(),
        objective="Overall timeout",
        cancellation_token=CancellationToken(),
        pre_planned=_artifact_from_tasks(
            [
                ResearchTask(
                    task_id="slow1",
                    title="Slow",
                    description="Sleeps past deadline",
                    task_type=TaskType.ANALYSIS,
                    assigned_tool="probe",
                    input_parameters={"mode": "sleep", "label": "slow1"},
                    expected_output="none",
                )
            ]
        ),
    )
    assert res_timeout.final_status == ExecutionStatus.FAILED
    assert res_timeout.error_code == "EXECUTION_TIMEOUT"


async def test_cooperative_cancellation_before_and_during_execution() -> None:
    slow_probe = ProbeTool(delay=0.5, timeout=2.0)
    reg = ToolRegistry()
    reg.register(slow_probe)
    store = InMemoryExecutionStore()
    orch = _dummy_orchestrator(reg, store)

    # Cancel before execution
    pre_token = CancellationToken()
    pre_token.cancel("cancelled upfront")
    res_pre = await orch.run(
        execution_id=uuid4(),
        objective="Pre-cancelled",
        cancellation_token=pre_token,
        pre_planned=_artifact_from_tasks(
            [
                ResearchTask(
                    task_id="t1",
                    title="Never runs",
                    description="Should not run",
                    task_type=TaskType.ANALYSIS,
                    assigned_tool="probe",
                    input_parameters={"mode": "ok", "label": "never"},
                    expected_output="none",
                )
            ]
        ),
    )
    assert res_pre.final_status == ExecutionStatus.CANCELLED
    assert "never" not in slow_probe.calls_per_label

    # Cancel during execution while slow task runs
    mid_token = CancellationToken()
    run_task = asyncio.create_task(
        orch.run(
            execution_id=uuid4(),
            objective="Mid-cancelled",
            cancellation_token=mid_token,
            pre_planned=_artifact_from_tasks(
                [
                    ResearchTask(
                        task_id="slow",
                        title="Running task",
                        description="Sleeps",
                        task_type=TaskType.ANALYSIS,
                        assigned_tool="probe",
                        input_parameters={"mode": "sleep", "label": "mid"},
                        expected_output="none",
                    )
                ]
            ),
        )
    )
    await asyncio.sleep(0.04)
    mid_token.cancel("User requested stop")
    res_mid = await run_task
    assert res_mid.final_status == ExecutionStatus.CANCELLED
    assert res_mid.task_outcomes["slow"].status == TaskStatus.CANCELLED
