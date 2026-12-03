"""Bounded in-process async ExecutionManager tracking active tasks, recovery, and drain shutdown."""

import asyncio
from dataclasses import dataclass
import logging
from typing import Callable
from uuid import UUID

from app.core.exceptions import AppError
from app.orchestration.cancellation import SHUTDOWN_DRAIN_REASON, CancellationToken
from app.orchestration.orchestrator import TaskOrchestrator
from app.orchestration.recovery import ExecutionRecoveryService
from app.orchestration.schemas import (
    ExecutionEventType,
    ExecutionPersistencePort,
    ExecutionRunResult,
    ExecutionStatus,
)
from app.orchestration.state_machine import EXECUTION_TERMINAL_STATES

_logger = logging.getLogger(__name__)


class ServiceDrainingError(AppError):
    """Raised when new research submissions arrive while the server is shutting down."""

    def __init__(self) -> None:
        super().__init__(
            code="SERVICE_SHUTTING_DOWN",
            message="Service is draining for graceful shutdown and cannot accept new executions.",
            status_code=503,
            headers={"Retry-After": "5"},
        )


@dataclass(slots=True)
class ManagedExecution:
    """Tracks an active background execution task and its cooperative cancellation token."""

    execution_id: UUID
    task: asyncio.Task[ExecutionRunResult]
    cancellation_token: CancellationToken


class InProcessExecutionManager:
    """Manages bounded in-process asyncio executions with cooperative cancellation and drain shutdown."""

    def __init__(
        self,
        *,
        orchestrator: TaskOrchestrator,
        store: ExecutionPersistencePort,
        max_concurrent_executions: int = 5,
        recovery_fn: Callable[[set[UUID]], list[UUID]] | None = None,
        recovery_service: ExecutionRecoveryService | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._store = store
        self._semaphore = asyncio.Semaphore(max_concurrent_executions)
        self._recovery_fn = recovery_fn
        self._recovery_service = recovery_service
        self._active: dict[UUID, ManagedExecution] = {}
        self._draining = False

    @property
    def active_count(self) -> int:
        return len(self._active)

    @property
    def is_draining(self) -> bool:
        return self._draining

    def begin_drain(self) -> None:
        """Enter graceful drain mode so health readiness degrades and new runs are rejected."""
        self._draining = True

    def get_active_ids(self) -> set[UUID]:
        return set(self._active.keys())

    def submit_execution(
        self,
        *,
        execution_id: UUID,
        objective: str,
    ) -> ManagedExecution:
        """Schedule a bounded background execution task and track it in the registry."""
        if self._draining:
            raise ServiceDrainingError()
        if execution_id in self._active:
            return self._active[execution_id]

        token = CancellationToken()

        async def _runner() -> ExecutionRunResult:
            async with self._semaphore:
                return await self._orchestrator.run(
                    execution_id=execution_id,
                    objective=objective,
                    cancellation_token=token,
                )

        task = asyncio.create_task(_runner(), name=f"research-exec-{execution_id}")
        managed = ManagedExecution(
            execution_id=execution_id,
            task=task,
            cancellation_token=token,
        )
        self._active[execution_id] = managed
        task.add_done_callback(lambda t, eid=execution_id: self._on_task_done(eid, t))
        return managed

    def submit_resume_execution(self, *, execution_id: UUID) -> ManagedExecution:
        """Schedule a recovered execution for checkpoint-aware resumption."""
        if self._draining:
            raise ServiceDrainingError()
        if execution_id in self._active:
            return self._active[execution_id]

        token = CancellationToken()

        async def _runner() -> ExecutionRunResult:
            async with self._semaphore:
                return await self._orchestrator.resume(
                    execution_id=execution_id,
                    cancellation_token=token,
                )

        task = asyncio.create_task(_runner(), name=f"research-resume-{execution_id}")
        managed = ManagedExecution(
            execution_id=execution_id,
            task=task,
            cancellation_token=token,
        )
        self._active[execution_id] = managed
        task.add_done_callback(lambda t, eid=execution_id: self._on_task_done(eid, t))
        return managed

    def _on_task_done(self, execution_id: UUID, task: asyncio.Task[ExecutionRunResult]) -> None:
        self._active.pop(execution_id, None)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            _logger.exception(
                "Unhandled exception in background execution task",
                exc_info=exc,
                extra={"execution_id": str(execution_id)},
            )

    async def cancel_execution(
        self,
        execution_id: UUID,
        *,
        current_db_status: ExecutionStatus,
        reason: str = "Cancellation requested via API.",
    ) -> tuple[ExecutionStatus, bool, bool]:
        """Request cooperative cancellation idempotently."""
        if current_db_status in EXECUTION_TERMINAL_STATES:
            return current_db_status, False, True

        managed = self._active.get(execution_id)
        if managed is not None:
            newly_cancelled = managed.cancellation_token.cancel(reason)
            if newly_cancelled:
                await self._store.record_event(
                    execution_id,
                    event_type=ExecutionEventType.EXECUTION_CANCEL_REQUESTED,
                    status=current_db_status.value,
                    output_summary=reason,
                )
            return current_db_status, True, False

        await self._store.transition_execution_status(
            execution_id,
            expected_from=current_db_status,
            to_status=ExecutionStatus.CANCELLED,
            error_code="EXECUTION_CANCELLED",
            error_summary=reason,
        )
        await self._store.record_event(
            execution_id,
            event_type=ExecutionEventType.EXECUTION_CANCELLED,
            status=ExecutionStatus.CANCELLED.value,
            output_summary=reason,
        )
        return ExecutionStatus.CANCELLED, True, False

    async def wait_for_execution(
        self, execution_id: UUID, *, timeout: float | None = None
    ) -> ExecutionRunResult | None:
        """Await an active tracked execution (helpful in deterministic tests)."""
        managed = self._active.get(execution_id)
        if managed is None:
            return None
        return await asyncio.wait_for(managed.task, timeout=timeout)

    def recover_interrupted_on_startup(self, *, auto_resume: bool = True) -> list[UUID]:
        """Run policy-driven recovery on startup and resume eligible executions."""
        active_ids = self.get_active_ids()
        if self._recovery_service is not None:
            report = self._recovery_service.recover_interrupted_executions(
                active_execution_ids=active_ids
            )
            if auto_resume and report.resumable_execution_ids:
                try:
                    asyncio.get_running_loop()
                    has_loop = True
                except RuntimeError:
                    has_loop = False
                if has_loop:
                    for exec_id in report.resumable_execution_ids:
                        self.submit_resume_execution(execution_id=exec_id)
            return report.touched_ids

        if self._recovery_fn is None:
            return []
        recovered = self._recovery_fn(active_ids)
        if recovered:
            _logger.warning(
                "Recovered interrupted executions on startup",
                extra={"completed_tasks": len(recovered)},
            )
        return recovered

    async def shutdown(
        self,
        *,
        timeout_seconds: float = 5.0,
        drain_for_resume: bool = True,
    ) -> None:
        """Enter drain mode, pause/checkpoint in-flight runs cleanly, and wait for completion."""
        self.begin_drain()
        if not self._active:
            return

        active_items = list(self._active.values())
        drain_reason = SHUTDOWN_DRAIN_REASON if drain_for_resume else "Server shutting down."
        for managed in active_items:
            managed.cancellation_token.cancel(drain_reason)

        tasks = [managed.task for managed in active_items]
        done, pending = await asyncio.wait(tasks, timeout=max(0.1, timeout_seconds))
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if not task.cancelled():
                _ = task.exception()
        self._active.clear()
