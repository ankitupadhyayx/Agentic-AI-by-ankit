"""TaskOrchestrator driving PLANNING -> RUNNING -> VALIDATING -> terminal states."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import AppError
from app.observability.tracing import start_span
from app.orchestration.cancellation import CancellationToken
from app.orchestration.executor import TaskExecutor
from app.orchestration.policies import (
    DependencyFailurePolicy,
    OrchestrationLimits,
    ToolBudgetTracker,
)
from app.orchestration.recovery import build_worker_id
from app.orchestration.scheduler import DependencyAwareScheduler
from app.orchestration.schemas import (
    ExecutionEventType,
    ExecutionPersistencePort,
    ExecutionRunResult,
    ExecutionStatus,
    TaskOutcome,
)
from app.orchestration.state_machine import EXECUTION_TERMINAL_STATES, ExecutionStateMachine
from app.planning.dependency_graph import TaskDependencyGraph
from app.planning.exceptions import PlanValidationError
from app.planning.planner import PlannedExecutionArtifact, ResearchPlanner
from app.planning.schemas import ResearchPlan, ResearchTask, TaskStatus
from app.tools.registry import ToolRegistry

_logger = logging.getLogger(__name__)


class EvidencePipelinePort(Protocol):
    """Port allowing TaskOrchestrator to run Phase 5 intelligence cleanly."""

    async def run_full_pipeline(
        self,
        *,
        execution_id: UUID,
        objective: str,
        plan_summary: str | None = None,
        cancellation_token: CancellationToken | None = None,
        regenerate_report: bool = False,
    ) -> Any: ...


class TaskOrchestrator:
    """Coordinates planning, validation, DAG execution, heartbeats, checkpoints, and recovery."""

    def __init__(
        self,
        *,
        planner: ResearchPlanner,
        tool_registry: ToolRegistry,
        store: ExecutionPersistencePort,
        limits: OrchestrationLimits | None = None,
        failure_policy: DependencyFailurePolicy = DependencyFailurePolicy.BLOCK_DEPENDENTS,
        evidence_service: EvidencePipelinePort | None = None,
        auto_run_evidence_pipeline: bool = True,
        worker_id: str | None = None,
        lease_seconds: int = 45,
        heartbeat_interval_seconds: float = 15.0,
        metrics_recorder: Any | None = None,
    ) -> None:
        self._planner = planner
        self._tool_registry = tool_registry
        self._store = store
        self._limits = limits or OrchestrationLimits()
        self._failure_policy = failure_policy
        self._evidence_service = evidence_service
        self._auto_run_evidence_pipeline = auto_run_evidence_pipeline
        self._worker_id = worker_id or build_worker_id("orch")
        self._lease_seconds = max(5, lease_seconds)
        self._heartbeat_interval_seconds = max(0.05, heartbeat_interval_seconds)
        self._metrics_recorder = metrics_recorder

    def _record_execution_metric(
        self,
        *,
        status: ExecutionStatus,
        duration_ms: float | None = None,
        recovery_resumed: bool = False,
    ) -> None:
        if self._metrics_recorder is None:
            return
        recorder = getattr(self._metrics_recorder, "record_execution_outcome", None)
        if callable(recorder):
            recorder(
                status=status.value,
                duration_ms=duration_ms,
                recovery_resumed=recovery_resumed,
            )

    async def _heartbeat_loop(
        self,
        execution_id: UUID,
        cancellation_token: CancellationToken,
        stage_ref: dict[str, str | None],
    ) -> None:
        """Periodically renew DB worker lease and propagate persisted cancellations."""
        while not cancellation_token.is_cancelled:
            try:
                await asyncio.sleep(self._heartbeat_interval_seconds)
            except asyncio.CancelledError:
                return
            if cancellation_token.is_cancelled:
                return
            try:
                if await self._store.is_cancellation_requested(execution_id):
                    cancellation_token.cancel("Cancellation persisted in database.")
                    return
                await self._store.update_execution_heartbeat(
                    execution_id,
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                    current_stage=stage_ref.get("stage"),
                    current_task_id=stage_ref.get("task_id"),
                    clear_current_task=stage_ref.get("task_id") is None,
                )
            except asyncio.CancelledError:
                return
            except Exception as exc:
                _logger.debug(
                    "Non-fatal heartbeat refresh error",
                    extra={"execution_id": str(execution_id), "error_category": type(exc).__name__},
                )

    @staticmethod
    async def _stop_heartbeat(task: asyncio.Task[None] | None) -> None:
        if task is None:
            return
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _safe_checkpoint(
        self,
        execution_id: UUID,
        *,
        stage: str,
        checkpoint_data: dict[str, Any],
        current_task_id: str | None = None,
        record_event: bool = False,
        summary: str | None = None,
    ) -> None:
        try:
            await self._store.record_execution_checkpoint(
                execution_id,
                stage=stage,
                checkpoint_data=checkpoint_data,
                current_task_id=current_task_id,
                record_event=record_event,
                summary=summary,
            )
        except Exception as exc:
            _logger.debug(
                "Checkpoint persistence skipped",
                extra={"execution_id": str(execution_id), "error_category": type(exc).__name__},
            )

    async def run(
        self,
        *,
        execution_id: UUID,
        objective: str,
        cancellation_token: CancellationToken,
        pre_planned: PlannedExecutionArtifact | None = None,
    ) -> ExecutionRunResult:
        """Execute full research lifecycle from PENDING through terminal completion."""
        now = datetime.now(timezone.utc)
        deadline_at = now + timedelta(seconds=self._limits.max_execution_duration_seconds)
        await self._store.claim_execution_lease(
            execution_id,
            worker_id=self._worker_id,
            lease_seconds=self._lease_seconds,
            execution_deadline_at=deadline_at,
        )

        exec_sm = ExecutionStateMachine(ExecutionStatus.PENDING)
        outcomes: dict[str, TaskOutcome] = {}
        budget_tracker = ToolBudgetTracker(self._limits.max_total_tool_calls)
        stage_ref: dict[str, str | None] = {"stage": "PENDING", "task_id": None}
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(execution_id, cancellation_token, stage_ref),
            name=f"heartbeat-{execution_id}",
        )
        run_started_perf = asyncio.get_running_loop().time()

        try:
            if cancellation_token.is_shutdown_drain:
                return await self._handle_shutdown_drain(
                    execution_id=execution_id,
                    exec_sm=exec_sm,
                    outcomes=outcomes,
                    scheduler=None,
                    tool_calls_used=0,
                    stage=stage_ref["stage"] or "PENDING",
                )
            if cancellation_token.is_cancelled or await self._store.is_cancellation_requested(execution_id):
                cancellation_token.cancel("Cancelled before planning.")
                return await self._finalize_cancelled(
                    execution_id=execution_id,
                    exec_sm=exec_sm,
                    outcomes=outcomes,
                    scheduler=None,
                    plan_id=None,
                    tool_calls_used=0,
                )

            # --- Stage 1: Planning ---
            artifact, planning_early_result = await self._execute_planning_stage(
                execution_id=execution_id,
                objective=objective,
                exec_sm=exec_sm,
                outcomes=outcomes,
                cancellation_token=cancellation_token,
                stage_ref=stage_ref,
                pre_planned=pre_planned,
            )
            if planning_early_result is not None:
                return planning_early_result
            assert artifact is not None

            plan = artifact.plan
            graph = artifact.graph
            exec_sm.transition(ExecutionStatus.RUNNING, reason="Plan validated; dispatching tasks.")
            stage_ref["stage"] = ExecutionStatus.RUNNING.value
            await self._store.transition_execution_status(
                execution_id,
                expected_from=ExecutionStatus.PLANNING,
                to_status=ExecutionStatus.RUNNING,
                execution_metadata_patch={
                    "plan_id": str(plan.plan_id),
                    "planning_provider": artifact.provider_name,
                    "planning_model": artifact.model_name,
                    "planning_attempts": artifact.planning_attempts,
                    "planning_token_usage": artifact.token_usage,
                },
            )
            await self._safe_checkpoint(
                execution_id,
                stage=ExecutionStatus.RUNNING.value,
                checkpoint_data={
                    "plan_id": str(plan.plan_id),
                    "completed_tasks": 0,
                    "tool_calls_used": 0,
                },
                record_event=True,
                summary=f"Checkpoint saved at RUNNING start for plan {plan.plan_id}.",
            )

            scheduler = DependencyAwareScheduler(
                plan=plan,
                graph=graph,
                failure_policy=self._failure_policy,
            )
            result = await self._run_dag_and_finalize(
                execution_id=execution_id,
                plan=plan,
                exec_sm=exec_sm,
                scheduler=scheduler,
                outcomes=outcomes,
                budget_tracker=budget_tracker,
                cancellation_token=cancellation_token,
                stage_ref=stage_ref,
                remaining_seconds=float(self._limits.max_execution_duration_seconds),
            )
            elapsed_ms = (asyncio.get_running_loop().time() - run_started_perf) * 1000.0
            if result.final_status in EXECUTION_TERMINAL_STATES:
                self._record_execution_metric(status=result.final_status, duration_ms=elapsed_ms)
            return result
        finally:
            await self._stop_heartbeat(heartbeat_task)
            await self._store.release_execution_lease(execution_id, worker_id=self._worker_id)

    async def resume(
        self,
        *,
        execution_id: UUID,
        cancellation_token: CancellationToken,
    ) -> ExecutionRunResult:
        """Resume an interrupted execution from its latest checkpoint without repeating SUCCEEDED tasks."""
        execution_row, saved_plan, task_records = await self._store.get_execution_with_plan_for_resume(
            execution_id
        )
        current_status = ExecutionStatus(execution_row.status)
        if current_status in EXECUTION_TERMINAL_STATES:
            return ExecutionRunResult(
                execution_id=execution_id,
                final_status=current_status,
                task_outcomes={},
                tool_calls_used=int((execution_row.execution_metadata or {}).get("tool_calls_used", 0)),
                error_code=execution_row.error_code,
                error_summary=execution_row.error_summary,
            )

        now = datetime.now(timezone.utc)
        deadline_at = execution_row.execution_deadline_at or (
            now + timedelta(seconds=self._limits.max_execution_duration_seconds)
        )
        remaining_seconds = max(0.0, (deadline_at - now).total_seconds())
        await self._store.claim_execution_lease(
            execution_id,
            worker_id=self._worker_id,
            lease_seconds=self._lease_seconds,
            execution_deadline_at=deadline_at,
        )

        exec_sm = ExecutionStateMachine(current_status)
        checkpoint = dict(execution_row.last_checkpoint_json or {})
        prior_tool_calls = int(checkpoint.get("tool_calls_used", 0))
        budget_tracker = ToolBudgetTracker(
            self._limits.max_total_tool_calls,
            initial_calls_used=prior_tool_calls,
        )
        outcomes: dict[str, TaskOutcome] = {}
        stage_ref: dict[str, str | None] = {"stage": current_status.value, "task_id": None}
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(execution_id, cancellation_token, stage_ref),
            name=f"heartbeat-resume-{execution_id}",
        )
        run_started_perf = asyncio.get_running_loop().time()

        try:
            if execution_row.cancellation_requested or cancellation_token.is_cancelled:
                if not cancellation_token.is_shutdown_drain:
                    cancellation_token.cancel(
                        execution_row.cancellation_reason or "Cancelled prior to resumption."
                    )
                    return await self._finalize_cancelled(
                        execution_id=execution_id,
                        exec_sm=exec_sm,
                        outcomes=outcomes,
                        scheduler=None,
                        plan_id=saved_plan.plan_id if saved_plan else None,
                        tool_calls_used=budget_tracker.calls_used,
                    )

            if current_status in {ExecutionStatus.PENDING, ExecutionStatus.PLANNING}:
                if saved_plan is None:
                    artifact, early_result = await self._execute_planning_stage(
                        execution_id=execution_id,
                        objective=execution_row.normalized_objective,
                        exec_sm=exec_sm,
                        outcomes=outcomes,
                        cancellation_token=cancellation_token,
                        stage_ref=stage_ref,
                        pre_planned=None,
                    )
                    if early_result is not None:
                        return early_result
                    assert artifact is not None
                    saved_plan = artifact.plan
                    graph = artifact.graph
                    exec_sm.transition(ExecutionStatus.RUNNING, reason="Plan validated on recovery.")
                    await self._store.transition_execution_status(
                        execution_id,
                        expected_from=ExecutionStatus.PLANNING,
                        to_status=ExecutionStatus.RUNNING,
                        execution_metadata_patch={
                            "plan_id": str(saved_plan.plan_id),
                            "resumed_from_recovery": True,
                        },
                    )
                else:
                    if exec_sm.state == ExecutionStatus.PENDING:
                        exec_sm.transition(ExecutionStatus.PLANNING, reason="Advancing recovered plan.")
                        await self._store.transition_execution_status(
                            execution_id,
                            expected_from=ExecutionStatus.PENDING,
                            to_status=ExecutionStatus.PLANNING,
                        )
                    exec_sm.transition(ExecutionStatus.RUNNING, reason="Resuming saved plan.")
                    await self._store.transition_execution_status(
                        execution_id,
                        expected_from=ExecutionStatus.PLANNING,
                        to_status=ExecutionStatus.RUNNING,
                        execution_metadata_patch={"resumed_from_recovery": True},
                    )
                    graph = TaskDependencyGraph(saved_plan.tasks)
            else:
                assert saved_plan is not None
                graph = TaskDependencyGraph(saved_plan.tasks)

            hydrated_plan = self._hydrate_plan_from_records(saved_plan, task_records, outcomes)
            scheduler = DependencyAwareScheduler(
                plan=hydrated_plan,
                graph=graph,
                failure_policy=self._failure_policy,
            )

            if exec_sm.state == ExecutionStatus.VALIDATING:
                stage_ref["stage"] = ExecutionStatus.VALIDATING.value
                result = await self._execute_validating_and_finalize(
                    execution_id=execution_id,
                    plan=hydrated_plan,
                    exec_sm=exec_sm,
                    scheduler=scheduler,
                    outcomes=outcomes,
                    budget_tracker=budget_tracker,
                    cancellation_token=cancellation_token,
                    stage_ref=stage_ref,
                )
            else:
                stage_ref["stage"] = ExecutionStatus.RUNNING.value
                result = await self._run_dag_and_finalize(
                    execution_id=execution_id,
                    plan=hydrated_plan,
                    exec_sm=exec_sm,
                    scheduler=scheduler,
                    outcomes=outcomes,
                    budget_tracker=budget_tracker,
                    cancellation_token=cancellation_token,
                    stage_ref=stage_ref,
                    remaining_seconds=remaining_seconds,
                )

            elapsed_ms = (asyncio.get_running_loop().time() - run_started_perf) * 1000.0
            if result.final_status in EXECUTION_TERMINAL_STATES:
                self._record_execution_metric(
                    status=result.final_status,
                    duration_ms=elapsed_ms,
                    recovery_resumed=True,
                )
            return result
        finally:
            await self._stop_heartbeat(heartbeat_task)
            await self._store.release_execution_lease(execution_id, worker_id=self._worker_id)

    @staticmethod
    def _hydrate_plan_from_records(
        plan: ResearchPlan,
        task_records: dict[str, Any],
        outcomes: dict[str, TaskOutcome],
    ) -> ResearchPlan:
        """Populate persisted task states onto plan copy and pre-fill terminal TaskOutcomes."""
        cloned_tasks: list[ResearchTask] = []
        for task in plan.tasks:
            record = task_records.get(task.task_id)
            if record is not None:
                persisted_status = TaskStatus(record.status)
                cloned_task = task.model_copy(update={"status": persisted_status})
                if persisted_status in {
                    TaskStatus.SUCCEEDED,
                    TaskStatus.FAILED,
                    TaskStatus.BLOCKED,
                    TaskStatus.SKIPPED,
                    TaskStatus.CANCELLED,
                }:
                    outcomes[task.task_id] = TaskOutcome(
                        task_id=task.task_id,
                        status=persisted_status,
                        attempt_count=int(getattr(record, "attempt_count", 0) or 0),
                        result=getattr(record, "result_json", None),
                        error_code=getattr(record, "error_code", None),
                        error_summary=getattr(record, "error_summary", None),
                        started_at=getattr(record, "started_at", None),
                        completed_at=getattr(record, "completed_at", None),
                    )
            else:
                cloned_task = task.model_copy()
            cloned_tasks.append(cloned_task)
        return plan.model_copy(update={"tasks": cloned_tasks})

    async def _execute_planning_stage(
        self,
        *,
        execution_id: UUID,
        objective: str,
        exec_sm: ExecutionStateMachine,
        outcomes: dict[str, TaskOutcome],
        cancellation_token: CancellationToken,
        stage_ref: dict[str, str | None],
        pre_planned: PlannedExecutionArtifact | None,
    ) -> tuple[PlannedExecutionArtifact | None, ExecutionRunResult | None]:
        if exec_sm.state == ExecutionStatus.PENDING:
            exec_sm.transition(ExecutionStatus.PLANNING, reason="Starting research planning.")
            await self._store.transition_execution_status(
                execution_id,
                expected_from=ExecutionStatus.PENDING,
                to_status=ExecutionStatus.PLANNING,
            )
        stage_ref["stage"] = ExecutionStatus.PLANNING.value
        await self._store.record_event(
            execution_id,
            event_type=ExecutionEventType.PLANNING_STARTED,
            status=ExecutionStatus.PLANNING.value,
        )
        await self._safe_checkpoint(
            execution_id,
            stage=ExecutionStatus.PLANNING.value,
            checkpoint_data={"phase": "planning_started"},
        )

        try:
            artifact = (
                pre_planned
                if pre_planned is not None
                else await self._planner.create_plan(objective)
            )
        except asyncio.CancelledError:
            if cancellation_token.is_shutdown_drain:
                drain_result = await self._handle_shutdown_drain(
                    execution_id=execution_id,
                    exec_sm=exec_sm,
                    outcomes=outcomes,
                    scheduler=None,
                    tool_calls_used=0,
                    stage=ExecutionStatus.PLANNING.value,
                )
                return None, drain_result
            await self._finalize_cancelled(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=None,
                plan_id=None,
                tool_calls_used=0,
            )
            raise
        except AppError as exc:
            if isinstance(exc, PlanValidationError):
                await self._store.record_event(
                    execution_id,
                    event_type=ExecutionEventType.PLAN_REJECTED,
                    status="FAILED",
                    output_summary=exc.message[:400],
                    error_code=exc.code,
                )
            exec_sm.transition(ExecutionStatus.FAILED, reason=exc.message)
            await self._store.transition_execution_status(
                execution_id,
                expected_from=ExecutionStatus.PLANNING,
                to_status=ExecutionStatus.FAILED,
                error_code=exc.code,
                error_summary=exc.message[:900],
            )
            await self._store.record_event(
                execution_id,
                event_type=ExecutionEventType.EXECUTION_FAILED,
                status=ExecutionStatus.FAILED.value,
                output_summary=exc.message[:400],
                error_code=exc.code,
            )
            return None, ExecutionRunResult(
                execution_id=execution_id,
                final_status=ExecutionStatus.FAILED,
                task_outcomes=outcomes,
                tool_calls_used=0,
                error_code=exc.code,
                error_summary=exc.message,
            )

        if cancellation_token.is_shutdown_drain:
            return None, await self._handle_shutdown_drain(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=None,
                tool_calls_used=0,
                stage=ExecutionStatus.PLANNING.value,
            )
        if cancellation_token.is_cancelled:
            return None, await self._finalize_cancelled(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=None,
                plan_id=None,
                tool_calls_used=0,
            )

        plan = artifact.plan
        graph: TaskDependencyGraph = artifact.graph
        await self._store.record_event(
            execution_id,
            event_type=ExecutionEventType.PLANNING_COMPLETED,
            status="SUCCEEDED",
            output_summary=f"Generated {len(plan.tasks)} tasks.",
            duration_ms=artifact.latency_ms,
        )
        await self._store.save_validated_plan(
            execution_id,
            plan,
            validation_status="VALIDATED",
        )
        await self._store.record_event(
            execution_id,
            event_type=ExecutionEventType.PLAN_VALIDATED,
            status="SUCCEEDED",
            output_summary=f"Plan {plan.plan_id} validated (depth={graph.max_depth()}).",
        )
        await self._safe_checkpoint(
            execution_id,
            stage="PLAN_READY",
            checkpoint_data={"plan_id": str(plan.plan_id), "task_count": len(plan.tasks)},
        )
        return artifact, None

    async def _run_dag_and_finalize(
        self,
        *,
        execution_id: UUID,
        plan: ResearchPlan,
        exec_sm: ExecutionStateMachine,
        scheduler: DependencyAwareScheduler,
        outcomes: dict[str, TaskOutcome],
        budget_tracker: ToolBudgetTracker,
        cancellation_token: CancellationToken,
        stage_ref: dict[str, str | None],
        remaining_seconds: float,
    ) -> ExecutionRunResult:
        semaphore = asyncio.Semaphore(self._limits.max_parallel_tasks)
        executor = TaskExecutor(
            tool_registry=self._tool_registry,
            limits=self._limits,
            budget_tracker=budget_tracker,
            semaphore=semaphore,
            store=self._store,
            metrics_recorder=self._metrics_recorder,
        )

        active_workers: dict[str, asyncio.Task[TaskOutcome]] = {}
        cancel_waiter = asyncio.create_task(cancellation_token.wait())
        loop = asyncio.get_running_loop()
        execution_deadline = loop.time() + max(0.0, remaining_seconds)
        timed_out = remaining_seconds <= 0

        try:
            while not scheduler.all_terminal() and not timed_out:
                if cancellation_token.is_cancelled:
                    break
                if await self._store.is_cancellation_requested(execution_id):
                    cancellation_token.cancel("Cancellation persisted in database.")
                    break

                blocked = scheduler.propagate_blocked_tasks()
                for task_id, blocked_status in blocked:
                    now = datetime.now(timezone.utc)
                    outcomes[task_id] = TaskOutcome(
                        task_id=task_id,
                        status=blocked_status,
                        error_code="DEPENDENCY_FAILED",
                        error_summary="Upstream prerequisite task did not succeed.",
                        completed_at=now,
                    )
                    await self._store.update_task_state(
                        plan.plan_id,
                        task_id,
                        status=blocked_status,
                        error_code="DEPENDENCY_FAILED",
                        error_summary="Upstream prerequisite task did not succeed.",
                        completed_at=now,
                    )
                    await self._store.record_event(
                        execution_id,
                        event_type=ExecutionEventType.TASK_BLOCKED,
                        status=blocked_status.value,
                        task_id=task_id,
                        error_code="DEPENDENCY_FAILED",
                    )

                if scheduler.all_terminal():
                    break

                ready_tasks = scheduler.acquire_ready_tasks()
                for task in ready_tasks:
                    await self._store.update_task_state(
                        plan.plan_id,
                        task.task_id,
                        status=TaskStatus.READY,
                    )
                    await self._store.record_event(
                        execution_id,
                        event_type=ExecutionEventType.TASK_READY,
                        status=TaskStatus.READY.value,
                        task_id=task.task_id,
                        tool_name=task.assigned_tool,
                    )
                    stage_ref["task_id"] = task.task_id
                    worker = asyncio.create_task(
                        executor.execute_task(
                            execution_id=execution_id,
                            plan_id=plan.plan_id,
                            task=task,
                            machine=scheduler.get_machine(task.task_id),
                            cancellation_token=cancellation_token,
                        ),
                        name=f"exec-{execution_id}-task-{task.task_id}",
                    )
                    active_workers[task.task_id] = worker

                if not active_workers:
                    break

                remaining = execution_deadline - loop.time()
                if remaining <= 0:
                    timed_out = True
                    break

                wait_set: set[asyncio.Task[Any]] = set(active_workers.values()) | {cancel_waiter}
                done, _ = await asyncio.wait(
                    wait_set,
                    timeout=remaining,
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if not done:
                    timed_out = True
                    break

                if cancel_waiter in done or cancellation_token.is_cancelled:
                    break

                finished_ids = [
                    task_id for task_id, task_obj in active_workers.items() if task_obj in done
                ]
                for task_id in finished_ids:
                    worker = active_workers.pop(task_id)
                    outcome = await worker
                    outcomes[task_id] = outcome
                    await self._safe_checkpoint(
                        execution_id,
                        stage=ExecutionStatus.RUNNING.value,
                        current_task_id=task_id,
                        checkpoint_data={
                            "plan_id": str(plan.plan_id),
                            "last_completed_task_id": task_id,
                            "completed_tasks": scheduler.succeeded_count(),
                            "failed_tasks": scheduler.failed_or_blocked_count(),
                            "tool_calls_used": budget_tracker.calls_used,
                        },
                    )
                stage_ref["task_id"] = next(iter(active_workers), None)

            if active_workers:
                for worker in active_workers.values():
                    worker.cancel()
                await asyncio.gather(*active_workers.values(), return_exceptions=True)

        except asyncio.CancelledError:
            for worker in active_workers.values():
                worker.cancel()
            if active_workers:
                await asyncio.gather(*active_workers.values(), return_exceptions=True)
            if cancellation_token.is_shutdown_drain:
                return await self._handle_shutdown_drain(
                    execution_id=execution_id,
                    exec_sm=exec_sm,
                    outcomes=outcomes,
                    scheduler=scheduler,
                    tool_calls_used=budget_tracker.calls_used,
                    stage=ExecutionStatus.RUNNING.value,
                )
            await self._finalize_cancelled(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=scheduler,
                plan_id=plan.plan_id,
                tool_calls_used=budget_tracker.calls_used,
            )
            raise
        finally:
            if not cancel_waiter.done():
                cancel_waiter.cancel()
                await asyncio.gather(cancel_waiter, return_exceptions=True)

        if cancellation_token.is_shutdown_drain:
            return await self._handle_shutdown_drain(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=scheduler,
                tool_calls_used=budget_tracker.calls_used,
                stage=ExecutionStatus.RUNNING.value,
            )

        if cancellation_token.is_cancelled:
            return await self._finalize_cancelled(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=scheduler,
                plan_id=plan.plan_id,
                tool_calls_used=budget_tracker.calls_used,
            )

        if timed_out:
            return await self._finalize_timed_out(
                execution_id=execution_id,
                exec_sm=exec_sm,
                outcomes=outcomes,
                scheduler=scheduler,
                plan_id=plan.plan_id,
                tool_calls_used=budget_tracker.calls_used,
            )

        exec_sm.transition(ExecutionStatus.VALIDATING, reason="All tasks reached terminal state.")
        stage_ref["stage"] = ExecutionStatus.VALIDATING.value
        stage_ref["task_id"] = None
        await self._store.transition_execution_status(
            execution_id,
            expected_from=ExecutionStatus.RUNNING,
            to_status=ExecutionStatus.VALIDATING,
        )
        await self._safe_checkpoint(
            execution_id,
            stage=ExecutionStatus.VALIDATING.value,
            checkpoint_data={
                "plan_id": str(plan.plan_id),
                "completed_tasks": scheduler.succeeded_count(),
                "failed_tasks": scheduler.failed_or_blocked_count(),
                "tool_calls_used": budget_tracker.calls_used,
            },
            record_event=True,
            summary="All planned tasks completed; entering VALIDATING stage.",
        )

        return await self._execute_validating_and_finalize(
            execution_id=execution_id,
            plan=plan,
            exec_sm=exec_sm,
            scheduler=scheduler,
            outcomes=outcomes,
            budget_tracker=budget_tracker,
            cancellation_token=cancellation_token,
            stage_ref=stage_ref,
        )

    async def _execute_validating_and_finalize(
        self,
        *,
        execution_id: UUID,
        plan: ResearchPlan,
        exec_sm: ExecutionStateMachine,
        scheduler: DependencyAwareScheduler,
        outcomes: dict[str, TaskOutcome],
        budget_tracker: ToolBudgetTracker,
        cancellation_token: CancellationToken,
        stage_ref: dict[str, str | None],
    ) -> ExecutionRunResult:
        succeeded = scheduler.succeeded_count()
        failed_or_blocked = scheduler.failed_or_blocked_count()

        report_meta: dict[str, Any] = {}
        evidence_failure_code: str | None = None
        evidence_failure_summary: str | None = None
        if (
            self._evidence_service is not None
            and self._auto_run_evidence_pipeline
            and succeeded > 0
            and await self._store.has_execution_sources(execution_id)
        ):
            stage_ref["stage"] = "EVIDENCE_COLLECTION"
            await self._safe_checkpoint(
                execution_id,
                stage="EVIDENCE_COLLECTION",
                checkpoint_data={
                    "plan_id": str(plan.plan_id),
                    "completed_tasks": succeeded,
                    "tool_calls_used": budget_tracker.calls_used,
                },
            )
            try:
                p5_res = await self._evidence_service.run_full_pipeline(
                    execution_id=execution_id,
                    objective=plan.objective,
                    plan_summary=plan.summary,
                    cancellation_token=cancellation_token,
                    regenerate_report=False,
                )
                report_meta = {
                    "report_id": str(p5_res.report.report_id),
                    "report_status": p5_res.report.status.value,
                    "report_validation_passed": p5_res.report.validation_passed,
                    "evidence_count": len(p5_res.evidence_items),
                    "claim_count": len(p5_res.claims),
                    "conflict_count": len(p5_res.conflicts),
                    "evidence_coverage_pct": p5_res.coverage.evidence_coverage_pct,
                }
                if not p5_res.report.validation_passed:
                    evidence_failure_code = "REPORT_VALIDATION_FAILED"
                    evidence_failure_summary = (
                        "Generated research report failed citation integrity validation."
                    )
            except asyncio.CancelledError:
                if cancellation_token.is_shutdown_drain:
                    return await self._handle_shutdown_drain(
                        execution_id=execution_id,
                        exec_sm=exec_sm,
                        outcomes=outcomes,
                        scheduler=scheduler,
                        tool_calls_used=budget_tracker.calls_used,
                        stage=ExecutionStatus.VALIDATING.value,
                    )
                await self._finalize_cancelled(
                    execution_id=execution_id,
                    exec_sm=exec_sm,
                    outcomes=outcomes,
                    scheduler=scheduler,
                    plan_id=plan.plan_id,
                    tool_calls_used=budget_tracker.calls_used,
                )
                raise
            except Exception as exc:
                if isinstance(exc, AppError):
                    evidence_failure_code = exc.code
                    evidence_failure_summary = exc.message[:500]
                elif isinstance(exc, SQLAlchemyError):
                    evidence_failure_code = "DATABASE_ERROR"
                    evidence_failure_summary = (
                        "Database persistence error during evidence or report processing."
                    )
                else:
                    evidence_failure_code = "EVIDENCE_PROCESSING_FAILED"
                    evidence_failure_summary = "Unexpected failure during evidence or report processing."
                _logger.warning(
                    "Evidence intelligence pipeline failed during validation",
                    extra={
                        "execution_id": str(execution_id),
                        "failure_code": evidence_failure_code,
                    },
                )

        if evidence_failure_code is not None:
            final_status = ExecutionStatus.PARTIAL
            event_type = ExecutionEventType.EXECUTION_PARTIAL
            err_code = evidence_failure_code
            err_summary = evidence_failure_summary
        elif failed_or_blocked == 0 and succeeded == len(plan.tasks):
            final_status = ExecutionStatus.COMPLETED
            event_type = ExecutionEventType.EXECUTION_COMPLETED
            err_code = None
            err_summary = None
        elif succeeded > 0:
            final_status = ExecutionStatus.PARTIAL
            event_type = ExecutionEventType.EXECUTION_PARTIAL
            err_code = "PARTIAL_TASK_FAILURE"
            err_summary = f"{succeeded} task(s) succeeded, {failed_or_blocked} task(s) failed or blocked."
        else:
            final_status = ExecutionStatus.FAILED
            event_type = ExecutionEventType.EXECUTION_FAILED
            err_code = "ALL_TASKS_FAILED"
            err_summary = "All planned tasks failed."

        stage_ref["stage"] = "FINALIZING"
        await self._safe_checkpoint(
            execution_id,
            stage=final_status.value,
            checkpoint_data={
                "plan_id": str(plan.plan_id),
                "completed_tasks": succeeded,
                "failed_tasks": failed_or_blocked,
                "tool_calls_used": budget_tracker.calls_used,
                **report_meta,
            },
        )
        exec_sm.transition(final_status, reason=err_summary or "All tasks succeeded.")
        await self._store.transition_execution_status(
            execution_id,
            expected_from=ExecutionStatus.VALIDATING,
            to_status=final_status,
            error_code=err_code,
            error_summary=err_summary,
            execution_metadata_patch={
                "tool_calls_used": budget_tracker.calls_used,
                "completed_tasks": succeeded,
                "failed_or_blocked_tasks": failed_or_blocked,
                **report_meta,
            },
        )
        await self._store.record_event(
            execution_id,
            event_type=event_type,
            status=final_status.value,
            output_summary=err_summary or f"Completed {succeeded}/{len(plan.tasks)} tasks.",
            error_code=err_code,
        )
        _logger.info(
            "Research execution finished",
            extra={
                "execution_id": str(execution_id),
                "plan_id": str(plan.plan_id),
                "execution_state": final_status.value,
                "completed_tasks": succeeded,
                "failed_tasks": failed_or_blocked,
                "tool_calls": budget_tracker.calls_used,
                "failure_code": err_code,
            },
        )
        return ExecutionRunResult(
            execution_id=execution_id,
            final_status=final_status,
            task_outcomes=outcomes,
            tool_calls_used=budget_tracker.calls_used,
            error_code=err_code,
            error_summary=err_summary,
        )

    async def _handle_shutdown_drain(
        self,
        *,
        execution_id: UUID,
        exec_sm: ExecutionStateMachine,
        outcomes: dict[str, TaskOutcome],
        scheduler: DependencyAwareScheduler | None,
        tool_calls_used: int,
        stage: str,
    ) -> ExecutionRunResult:
        """Persist non-terminal checkpoint during graceful server drain so startup recovery resumes it."""
        await self._safe_checkpoint(
            execution_id,
            stage=stage,
            checkpoint_data={
                "paused_by_shutdown": True,
                "completed_tasks": scheduler.succeeded_count() if scheduler else 0,
                "tool_calls_used": tool_calls_used,
            },
            record_event=True,
            summary=f"Execution paused cleanly at stage {stage} during graceful server drain.",
        )
        return ExecutionRunResult(
            execution_id=execution_id,
            final_status=exec_sm.state,
            task_outcomes=outcomes,
            tool_calls_used=tool_calls_used,
            error_code="SHUTDOWN_DRAIN",
            error_summary="Execution paused cleanly during graceful server shutdown.",
        )

    async def _finalize_cancelled(
        self,
        *,
        execution_id: UUID,
        exec_sm: ExecutionStateMachine,
        outcomes: dict[str, TaskOutcome],
        scheduler: DependencyAwareScheduler | None,
        plan_id: UUID | None,
        tool_calls_used: int,
    ) -> ExecutionRunResult:
        if scheduler is not None and plan_id is not None:
            now = datetime.now(timezone.utc)
            for task_id in scheduler.mark_unfinished_cancelled():
                outcomes[task_id] = TaskOutcome(
                    task_id=task_id,
                    status=TaskStatus.CANCELLED,
                    completed_at=now,
                )
                await self._store.update_task_state(
                    plan_id,
                    task_id,
                    status=TaskStatus.CANCELLED,
                    completed_at=now,
                )
            for task_id in scheduler._graph.topological_order():
                if task_id not in outcomes and scheduler.status_of(task_id) == TaskStatus.CANCELLED:
                    outcomes[task_id] = TaskOutcome(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        completed_at=now,
                    )

        prev_state = exec_sm.state
        if not exec_sm.is_terminal:
            exec_sm.transition(ExecutionStatus.CANCELLED, reason="Execution cancelled.")
            await self._store.transition_execution_status(
                execution_id,
                expected_from=prev_state,
                to_status=ExecutionStatus.CANCELLED,
                error_code="EXECUTION_CANCELLED",
                error_summary="Execution was cancelled.",
                execution_metadata_patch={"tool_calls_used": tool_calls_used},
            )
            await self._store.record_event(
                execution_id,
                event_type=ExecutionEventType.EXECUTION_CANCELLED,
                status=ExecutionStatus.CANCELLED.value,
                output_summary="Execution cancelled cooperatively.",
            )
        return ExecutionRunResult(
            execution_id=execution_id,
            final_status=ExecutionStatus.CANCELLED,
            task_outcomes=outcomes,
            tool_calls_used=tool_calls_used,
            error_code="EXECUTION_CANCELLED",
            error_summary="Execution was cancelled.",
        )

    async def _finalize_timed_out(
        self,
        *,
        execution_id: UUID,
        exec_sm: ExecutionStateMachine,
        outcomes: dict[str, TaskOutcome],
        scheduler: DependencyAwareScheduler,
        plan_id: UUID,
        tool_calls_used: int,
    ) -> ExecutionRunResult:
        now = datetime.now(timezone.utc)
        for task_id in scheduler.mark_unfinished_cancelled():
            outcomes[task_id] = TaskOutcome(
                task_id=task_id,
                status=TaskStatus.CANCELLED,
                error_code="EXECUTION_TIMEOUT",
                error_summary="Task stopped because overall execution duration expired.",
                completed_at=now,
            )
            await self._store.update_task_state(
                plan_id,
                task_id,
                status=TaskStatus.CANCELLED,
                error_code="EXECUTION_TIMEOUT",
                error_summary="Task stopped because overall execution duration expired.",
                completed_at=now,
            )

        succeeded = scheduler.succeeded_count()
        final_status = ExecutionStatus.PARTIAL if succeeded > 0 else ExecutionStatus.FAILED
        event_type = (
            ExecutionEventType.EXECUTION_PARTIAL
            if succeeded > 0
            else ExecutionEventType.EXECUTION_FAILED
        )
        summary = (
            f"Execution timed out after {self._limits.max_execution_duration_seconds}s "
            f"({succeeded} task(s) succeeded)."
        )
        prev_state = exec_sm.state
        exec_sm.transition(final_status, reason=summary)
        await self._store.transition_execution_status(
            execution_id,
            expected_from=prev_state,
            to_status=final_status,
            error_code="EXECUTION_TIMEOUT",
            error_summary=summary,
            execution_metadata_patch={"tool_calls_used": tool_calls_used},
        )
        await self._store.record_event(
            execution_id,
            event_type=event_type,
            status=final_status.value,
            output_summary=summary[:400],
            error_code="EXECUTION_TIMEOUT",
        )
        return ExecutionRunResult(
            execution_id=execution_id,
            final_status=final_status,
            task_outcomes=outcomes,
            tool_calls_used=tool_calls_used,
            error_code="EXECUTION_TIMEOUT",
            error_summary=summary,
        )
