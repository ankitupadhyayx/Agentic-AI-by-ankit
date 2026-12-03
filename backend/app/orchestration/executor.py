"""Single-task executor enforcing semaphores, tool budgets, bounded retries, and timeouts."""

import asyncio
from datetime import datetime, timezone
import time
from typing import Any
from uuid import UUID

from app.observability.tracing import start_span
from app.orchestration.cancellation import CancellationToken
from app.orchestration.exceptions import ExecutionBudgetExceededError
from app.orchestration.policies import OrchestrationLimits, ToolBudgetTracker
from app.orchestration.schemas import (
    ExecutionEventType,
    ExecutionPersistencePort,
    TaskOutcome,
)
from app.orchestration.state_machine import TaskStateMachine
from app.planning.schemas import ResearchTask, TaskStatus
from app.tools.exceptions import ToolError, ToolTimeoutError
from app.tools.registry import ToolRegistry


class TaskExecutor:
    """Executes an individual READY task with bounded concurrency, retries, and timeouts."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        limits: OrchestrationLimits,
        budget_tracker: ToolBudgetTracker,
        semaphore: asyncio.Semaphore,
        store: ExecutionPersistencePort,
        metrics_recorder: Any | None = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._limits = limits
        self._budget_tracker = budget_tracker
        self._semaphore = semaphore
        self._store = store
        self._metrics_recorder = metrics_recorder

    async def execute_task(
        self,
        *,
        execution_id: UUID,
        plan_id: UUID,
        task: ResearchTask,
        machine: TaskStateMachine,
        cancellation_token: CancellationToken,
    ) -> TaskOutcome:
        """Acquire concurrency slot and run task to a terminal TaskOutcome."""
        async with self._semaphore:
            if cancellation_token.is_shutdown_drain:
                raise asyncio.CancelledError("Execution draining for graceful shutdown.")
            if cancellation_token.is_cancelled:
                machine.transition(TaskStatus.CANCELLED, reason="Cancelled before task start.")
                await self._store.update_task_state(
                    plan_id,
                    task.task_id,
                    status=TaskStatus.CANCELLED,
                    completed_at=datetime.now(timezone.utc),
                )
                return TaskOutcome(task_id=task.task_id, status=TaskStatus.CANCELLED)

            started_at = datetime.now(timezone.utc)
            machine.transition(TaskStatus.RUNNING, reason="Task acquired execution slot.")
            await self._store.update_task_state(
                plan_id,
                task.task_id,
                status=TaskStatus.RUNNING,
                started_at=started_at,
            )
            await self._store.record_event(
                execution_id,
                event_type=ExecutionEventType.TASK_STARTED,
                status=TaskStatus.RUNNING.value,
                task_id=task.task_id,
                tool_name=task.assigned_tool,
            )

            try:
                if task.assigned_tool is None:
                    return await self._execute_analytical_task(
                        execution_id=execution_id,
                        plan_id=plan_id,
                        task=task,
                        machine=machine,
                        started_at=started_at,
                    )

                return await self._execute_tool_task(
                    execution_id=execution_id,
                    plan_id=plan_id,
                    task=task,
                    machine=machine,
                    cancellation_token=cancellation_token,
                    started_at=started_at,
                )
            except asyncio.CancelledError:
                if (
                    not machine.is_terminal
                    and not cancellation_token.is_shutdown_drain
                ):
                    machine.transition(TaskStatus.CANCELLED, reason="Task cancelled mid-execution.")
                    await self._store.update_task_state(
                        plan_id,
                        task.task_id,
                        status=TaskStatus.CANCELLED,
                        completed_at=datetime.now(timezone.utc),
                    )
                raise

    async def _execute_analytical_task(
        self,
        *,
        execution_id: UUID,
        plan_id: UUID,
        task: ResearchTask,
        machine: TaskStateMachine,
        started_at: datetime,
    ) -> TaskOutcome:
        result_payload: dict[str, Any] = {
            "task_type": task.task_type.value,
            "summary": (
                f"Analytical task '{task.title}' validated and staged; "
                "external search/synthesis tools are scheduled in Phases 4-5."
            ),
            "expected_output": task.expected_output,
        }
        completed_at = datetime.now(timezone.utc)
        machine.transition(TaskStatus.SUCCEEDED, reason="Analytical task completed.")
        await self._store.update_task_state(
            plan_id,
            task.task_id,
            status=TaskStatus.SUCCEEDED,
            attempt_count=1,
            result_json=result_payload,
            completed_at=completed_at,
        )
        await self._store.record_event(
            execution_id,
            event_type=ExecutionEventType.TASK_COMPLETED,
            status=TaskStatus.SUCCEEDED.value,
            task_id=task.task_id,
            output_summary=result_payload["summary"][:400],
        )
        return TaskOutcome(
            task_id=task.task_id,
            status=TaskStatus.SUCCEEDED,
            attempt_count=1,
            result=result_payload,
            started_at=started_at,
            completed_at=completed_at,
        )

    async def _execute_tool_task(
        self,
        *,
        execution_id: UUID,
        plan_id: UUID,
        task: ResearchTask,
        machine: TaskStateMachine,
        cancellation_token: CancellationToken,
        started_at: datetime,
    ) -> TaskOutcome:
        assert task.assigned_tool is not None
        effective_timeout = min(task.timeout_seconds, self._limits.max_task_timeout_seconds)
        effective_retries = min(task.max_retries, self._limits.max_task_retries)
        max_attempts = effective_retries + 1

        effective_params = dict(task.input_parameters)
        if (
            task.assigned_tool == "content_extract"
            and effective_params.get("use_execution_sources")
            and not effective_params.get("urls")
            and not effective_params.get("url")
        ):
            raw_max = effective_params.get("max_urls", 5)
            try:
                max_urls = max(1, min(10, int(raw_max)))
            except (TypeError, ValueError):
                max_urls = 5
            effective_params["urls"] = await self._store.get_top_source_urls(
                execution_id,
                limit=max_urls,
            )

        last_error_code = "TOOL_EXECUTION_ERROR"
        last_error_summary = "Tool execution failed."
        attempts_run = 0

        for attempt in range(1, max_attempts + 1):
            if cancellation_token.is_shutdown_drain:
                raise asyncio.CancelledError("Execution draining for graceful shutdown.")
            if cancellation_token.is_cancelled:
                machine.transition(TaskStatus.CANCELLED, reason="Cancelled before tool attempt.")
                completed_at = datetime.now(timezone.utc)
                await self._store.update_task_state(
                    plan_id,
                    task.task_id,
                    status=TaskStatus.CANCELLED,
                    attempt_count=attempts_run,
                    completed_at=completed_at,
                )
                return TaskOutcome(
                    task_id=task.task_id,
                    status=TaskStatus.CANCELLED,
                    attempt_count=attempts_run,
                    started_at=started_at,
                    completed_at=completed_at,
                )

            try:
                await self._budget_tracker.reserve_call(task.assigned_tool)
            except ExecutionBudgetExceededError as exc:
                last_error_code = exc.code
                last_error_summary = exc.message
                if self._metrics_recorder is not None and hasattr(
                    self._metrics_recorder, "record_tool_execution"
                ):
                    self._metrics_recorder.record_tool_execution(
                        tool_name=task.assigned_tool,
                        succeeded=False,
                    )
                break

            attempts_run = attempt
            call_start = time.perf_counter()
            await self._store.record_event(
                execution_id,
                event_type=ExecutionEventType.TOOL_STARTED,
                status="RUNNING",
                task_id=task.task_id,
                tool_name=task.assigned_tool,
                input_summary=self._summarize_dict(effective_params),
            )

            try:
                with start_span(
                    f"tool.{task.assigned_tool}",
                    attributes={"task_id": task.task_id, "attempt": attempt},
                ):
                    output_model = await asyncio.wait_for(
                        self._tool_registry.execute_tool(
                            task.assigned_tool,
                            effective_params,
                            timeout_override=effective_timeout,
                        ),
                        timeout=effective_timeout,
                    )
                duration_ms = round((time.perf_counter() - call_start) * 1000, 2)
                if self._metrics_recorder is not None and hasattr(
                    self._metrics_recorder, "record_tool_execution"
                ):
                    self._metrics_recorder.record_tool_execution(
                        tool_name=task.assigned_tool,
                        succeeded=True,
                    )
                output_dict = output_model.model_dump(mode="json")
                if task.assigned_tool == "content_extract" and self._metrics_recorder is not None:
                    failed_extracts = int(output_dict.get("failed_count", 0) or 0)
                    if failed_extracts > 0 and hasattr(
                        self._metrics_recorder, "record_extraction_failure"
                    ):
                        self._metrics_recorder.record_extraction_failure(count=failed_extracts)
                if task.assigned_tool == "web_search":
                    persisted_count = await self._store.persist_search_sources(
                        execution_id,
                        output_dict.get("sources", []),
                    )
                    await self._store.record_event(
                        execution_id,
                        event_type=ExecutionEventType.SOURCES_DISCOVERED,
                        status="SUCCEEDED",
                        task_id=task.task_id,
                        tool_name=task.assigned_tool,
                        output_summary=(
                            f"Persisted {persisted_count} unique sources "
                            f"(duplicates_merged={output_dict.get('duplicate_count', 0)})"
                        )[:400],
                        duration_ms=duration_ms,
                    )
                elif task.assigned_tool == "content_extract":
                    updated_count = await self._store.persist_extraction_results(
                        execution_id,
                        output_dict.get("items", []),
                    )
                    await self._store.record_event(
                        execution_id,
                        event_type=ExecutionEventType.CONTENT_EXTRACTED,
                        status="SUCCEEDED",
                        task_id=task.task_id,
                        tool_name=task.assigned_tool,
                        output_summary=(
                            f"Updated {updated_count} source records "
                            f"(extracted={output_dict.get('extracted_count', 0)}, "
                            f"failed={output_dict.get('failed_count', 0)})"
                        )[:400],
                        duration_ms=duration_ms,
                    )

                await self._store.record_event(
                    execution_id,
                    event_type=ExecutionEventType.TOOL_COMPLETED,
                    status="SUCCEEDED",
                    task_id=task.task_id,
                    tool_name=task.assigned_tool,
                    output_summary=self._summarize_dict(output_dict),
                    duration_ms=duration_ms,
                )
                completed_at = datetime.now(timezone.utc)
                machine.transition(TaskStatus.SUCCEEDED, reason="Tool invocation succeeded.")
                await self._store.update_task_state(
                    plan_id,
                    task.task_id,
                    status=TaskStatus.SUCCEEDED,
                    attempt_count=attempts_run,
                    result_json=output_dict,
                    completed_at=completed_at,
                )
                await self._store.record_event(
                    execution_id,
                    event_type=ExecutionEventType.TASK_COMPLETED,
                    status=TaskStatus.SUCCEEDED.value,
                    task_id=task.task_id,
                    tool_name=task.assigned_tool,
                    duration_ms=duration_ms,
                )
                return TaskOutcome(
                    task_id=task.task_id,
                    status=TaskStatus.SUCCEEDED,
                    attempt_count=attempts_run,
                    result=output_dict,
                    started_at=started_at,
                    completed_at=completed_at,
                )
            except (asyncio.TimeoutError, TimeoutError) as exc:
                duration_ms = round((time.perf_counter() - call_start) * 1000, 2)
                timeout_err = ToolTimeoutError(task.assigned_tool, effective_timeout)
                last_error_code = timeout_err.code
                last_error_summary = timeout_err.message
                if self._metrics_recorder is not None and hasattr(
                    self._metrics_recorder, "record_tool_execution"
                ):
                    self._metrics_recorder.record_tool_execution(
                        tool_name=task.assigned_tool,
                        succeeded=False,
                    )
                await self._store.record_event(
                    execution_id,
                    event_type=ExecutionEventType.TOOL_FAILED,
                    status="FAILED",
                    task_id=task.task_id,
                    tool_name=task.assigned_tool,
                    output_summary=last_error_summary[:400],
                    duration_ms=duration_ms,
                    error_code=last_error_code,
                )
                if attempt < max_attempts and not cancellation_token.is_cancelled:
                    if self._limits.task_retry_backoff_seconds > 0:
                        await asyncio.sleep(
                            self._limits.task_retry_backoff_seconds * (2 ** (attempt - 1))
                        )
                    continue
                break
            except ToolError as exc:
                duration_ms = round((time.perf_counter() - call_start) * 1000, 2)
                last_error_code = exc.code
                last_error_summary = exc.message
                if self._metrics_recorder is not None and hasattr(
                    self._metrics_recorder, "record_tool_execution"
                ):
                    self._metrics_recorder.record_tool_execution(
                        tool_name=task.assigned_tool,
                        succeeded=False,
                    )
                await self._store.record_event(
                    execution_id,
                    event_type=ExecutionEventType.TOOL_FAILED,
                    status="FAILED",
                    task_id=task.task_id,
                    tool_name=task.assigned_tool,
                    output_summary=last_error_summary[:400],
                    duration_ms=duration_ms,
                    error_code=last_error_code,
                )
                if exc.retryable and attempt < max_attempts and not cancellation_token.is_cancelled:
                    if self._limits.task_retry_backoff_seconds > 0:
                        await asyncio.sleep(
                            self._limits.task_retry_backoff_seconds * (2 ** (attempt - 1))
                        )
                    continue
                break

        completed_at = datetime.now(timezone.utc)
        machine.transition(TaskStatus.FAILED, reason=last_error_summary)
        await self._store.update_task_state(
            plan_id,
            task.task_id,
            status=TaskStatus.FAILED,
            attempt_count=attempts_run,
            error_code=last_error_code,
            error_summary=last_error_summary[:900],
            completed_at=completed_at,
        )
        await self._store.record_event(
            execution_id,
            event_type=ExecutionEventType.TASK_FAILED,
            status=TaskStatus.FAILED.value,
            task_id=task.task_id,
            tool_name=task.assigned_tool,
            output_summary=last_error_summary[:400],
            error_code=last_error_code,
        )
        return TaskOutcome(
            task_id=task.task_id,
            status=TaskStatus.FAILED,
            attempt_count=attempts_run,
            error_code=last_error_code,
            error_summary=last_error_summary,
            started_at=started_at,
            completed_at=completed_at,
        )

    @staticmethod
    def _summarize_dict(payload: dict[str, Any]) -> str:
        text = str(payload)
        return text[:397] + "..." if len(text) > 400 else text
