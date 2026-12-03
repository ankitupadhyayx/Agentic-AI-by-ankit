"""Policy-driven startup/stale execution recovery with lease and retryability checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import os
import socket
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from app.orchestration.schemas import ExecutionStatus
from app.planning.schemas import TaskStatus

if TYPE_CHECKING:
    from app.persistence.models import ResearchExecution, ResearchTaskRecord
    from app.persistence.repositories import ResearchRepository

_logger = logging.getLogger(__name__)

DEFAULT_RETRYABLE_TOOLS: frozenset[str] = frozenset(
    {
        "web_search",
        "content_extract",
        "calculator",
        "analytical",
    }
)


def build_worker_id(prefix: str = "worker") -> str:
    """Create a stable unique worker identifier for execution leases."""
    host = socket.gethostname()[:32] or "host"
    return f"{prefix}-{host}-{os.getpid()}-{uuid4().hex[:8]}"


@dataclass(slots=True)
class RecoveryReport:
    """Summary of policy decisions made during execution recovery."""

    resumable_execution_ids: list[UUID] = field(default_factory=list)
    resumed_objectives: dict[UUID, str] = field(default_factory=dict)
    finalized_partial_ids: list[UUID] = field(default_factory=list)
    finalized_failed_ids: list[UUID] = field(default_factory=list)
    cancelled_ids: list[UUID] = field(default_factory=list)
    expired_ids: list[UUID] = field(default_factory=list)
    skipped_active_lease_ids: list[UUID] = field(default_factory=list)
    skipped_in_memory_ids: list[UUID] = field(default_factory=list)

    @property
    def touched_ids(self) -> list[UUID]:
        return [
            *self.resumable_execution_ids,
            *self.finalized_partial_ids,
            *self.finalized_failed_ids,
            *self.cancelled_ids,
            *self.expired_ids,
        ]


class ExecutionRecoveryService:
    """Evaluates interrupted/stale executions and recovers or terminates them safely."""

    def __init__(
        self,
        repository: ResearchRepository,
        *,
        worker_id: str | None = None,
        lease_seconds: int = 45,
        stale_threshold_seconds: int = 90,
        max_task_retries: int = 1,
        retryable_tools: frozenset[str] = DEFAULT_RETRYABLE_TOOLS,
        metrics_recorder: Any | None = None,
    ) -> None:
        self._repository = repository
        self._worker_id = worker_id or build_worker_id()
        self._lease_seconds = max(5, lease_seconds)
        self._stale_threshold_seconds = max(10, stale_threshold_seconds)
        self._max_task_retries = max(0, max_task_retries)
        self._retryable_tools = retryable_tools
        self._metrics_recorder = metrics_recorder

    @property
    def worker_id(self) -> str:
        return self._worker_id

    def is_task_retryable(self, task: ResearchTaskRecord) -> bool:
        """Return whether an interrupted RUNNING task is safe to retry on recovery."""
        params = task.input_parameters or {}
        if params.get("non_retryable") is True or params.get("retryable") is False:
            return False
        if task.attempt_count > self._max_task_retries:
            return False
        tool_key = task.assigned_tool or "analytical"
        return tool_key in self._retryable_tools

    @staticmethod
    def _count_succeeded_tasks(execution: ResearchExecution) -> int:
        count = 0
        for plan in execution.plans:
            for task in plan.tasks:
                if task.status == TaskStatus.SUCCEEDED.value:
                    count += 1
        return count

    @staticmethod
    def _has_active_external_lease(
        execution: ResearchExecution,
        *,
        worker_id: str,
        now: datetime,
        stale_threshold_seconds: int,
    ) -> bool:
        if not execution.worker_id or execution.worker_id == worker_id:
            return False
        if execution.lease_expires_at is not None:
            return execution.lease_expires_at > now
        if execution.last_heartbeat_at is not None:
            stale_cutoff = now - timedelta(seconds=stale_threshold_seconds)
            return execution.last_heartbeat_at > stale_cutoff
        return False

    def _record_recovery_metric(self, outcome: str) -> None:
        if self._metrics_recorder is None:
            return
        increment = getattr(self._metrics_recorder, "record_recovery_outcome", None)
        if callable(increment):
            increment(outcome)

    def recover_interrupted_executions(
        self,
        *,
        active_execution_ids: set[UUID] | None = None,
        now: datetime | None = None,
    ) -> RecoveryReport:
        """Inspect non-terminal executions and apply explicit recovery, lease, and cap policies."""
        current_time = now or datetime.now(timezone.utc)
        active_ids = active_execution_ids or set()
        report = RecoveryReport()

        candidates = self._repository.list_interrupted_executions_with_details()
        for execution in candidates:
            if execution.id in active_ids:
                report.skipped_in_memory_ids.append(execution.id)
                continue

            if self._has_active_external_lease(
                execution,
                worker_id=self._worker_id,
                now=current_time,
                stale_threshold_seconds=self._stale_threshold_seconds,
            ):
                report.skipped_active_lease_ids.append(execution.id)
                continue

            succeeded_count = self._count_succeeded_tasks(execution)

            # 1. Respect persisted cancellation requests immediately.
            if execution.cancellation_requested:
                ok = self._repository.finalize_unrecoverable_execution(
                    execution.id,
                    to_status=ExecutionStatus.CANCELLED,
                    error_code="EXECUTION_CANCELLED",
                    error_summary=execution.cancellation_reason
                    or "Execution cancelled prior to recovery.",
                    mark_stale_tasks_failed=True,
                )
                if ok:
                    report.cancelled_ids.append(execution.id)
                    self._record_recovery_metric("cancelled")
                continue

            # 2. Respect persisted execution deadlines before attempting recovery.
            if (
                execution.execution_deadline_at is not None
                and execution.execution_deadline_at <= current_time
            ):
                target = ExecutionStatus.PARTIAL if succeeded_count > 0 else ExecutionStatus.FAILED
                ok = self._repository.finalize_unrecoverable_execution(
                    execution.id,
                    to_status=target,
                    error_code="EXECUTION_EXPIRED",
                    error_summary="Execution deadline expired before recovery could resume.",
                    mark_stale_tasks_failed=True,
                )
                if ok:
                    report.expired_ids.append(execution.id)
                    if target == ExecutionStatus.PARTIAL:
                        report.finalized_partial_ids.append(execution.id)
                    else:
                        report.finalized_failed_ids.append(execution.id)
                    self._record_recovery_metric("expired")
                continue

            # 3. Enforce bounded recovery attempt limit to prevent endless crash loops.
            if execution.recovery_attempts >= execution.max_recovery_attempts:
                target = ExecutionStatus.PARTIAL if succeeded_count > 0 else ExecutionStatus.FAILED
                ok = self._repository.finalize_unrecoverable_execution(
                    execution.id,
                    to_status=target,
                    error_code="RECOVERY_LIMIT_EXCEEDED",
                    error_summary=(
                        f"Exceeded maximum recovery attempts ({execution.max_recovery_attempts})."
                    ),
                    mark_stale_tasks_failed=True,
                )
                if ok:
                    if target == ExecutionStatus.PARTIAL:
                        report.finalized_partial_ids.append(execution.id)
                    else:
                        report.finalized_failed_ids.append(execution.id)
                    self._record_recovery_metric("limit_exceeded")
                continue

            # 4. Stage-specific recovery policy.
            status = ExecutionStatus(execution.status)
            if status in {ExecutionStatus.PENDING, ExecutionStatus.PLANNING}:
                target_status = (
                    ExecutionStatus.RUNNING
                    if execution.plans and status == ExecutionStatus.PLANNING
                    else None
                )
                prepared = self._repository.prepare_execution_for_recovery(
                    execution.id,
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                    target_status=target_status,
                    recovery_note=(
                        f"Recovered interrupted execution in {status.value} stage "
                        "for deterministic resumption."
                    ),
                )
                if prepared:
                    report.resumable_execution_ids.append(execution.id)
                    report.resumed_objectives[execution.id] = execution.normalized_objective
                    self._record_recovery_metric("resumed")
                continue

            if status == ExecutionStatus.VALIDATING:
                prepared = self._repository.prepare_execution_for_recovery(
                    execution.id,
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                    recovery_note="Recovered execution in VALIDATING stage for finalization.",
                )
                if prepared:
                    report.resumable_execution_ids.append(execution.id)
                    report.resumed_objectives[execution.id] = execution.normalized_objective
                    self._record_recovery_metric("resumed")
                continue

            # status == ExecutionStatus.RUNNING
            if not execution.plans:
                ok = self._repository.finalize_unrecoverable_execution(
                    execution.id,
                    to_status=ExecutionStatus.FAILED,
                    error_code="PLAN_MISSING",
                    error_summary="Interrupted RUNNING execution had no persisted research plan.",
                    mark_stale_tasks_failed=True,
                )
                if ok:
                    report.finalized_failed_ids.append(execution.id)
                    self._record_recovery_metric("failed")
                continue

            latest_plan = sorted(execution.plans, key=lambda rec: rec.created_at)[-1]
            running_tasks = [
                task for task in latest_plan.tasks if task.status == TaskStatus.RUNNING.value
            ]
            non_retryable_running = [
                task.task_id for task in running_tasks if not self.is_task_retryable(task)
            ]
            if non_retryable_running:
                target = ExecutionStatus.PARTIAL if succeeded_count > 0 else ExecutionStatus.FAILED
                ok = self._repository.finalize_unrecoverable_execution(
                    execution.id,
                    to_status=target,
                    error_code="NON_RETRYABLE_TASK_INTERRUPTED",
                    error_summary=(
                        "Non-retryable running task(s) interrupted mid-execution: "
                        + ", ".join(non_retryable_running[:5])
                    ),
                    mark_stale_tasks_failed=True,
                )
                if ok:
                    if target == ExecutionStatus.PARTIAL:
                        report.finalized_partial_ids.append(execution.id)
                    else:
                        report.finalized_failed_ids.append(execution.id)
                    self._record_recovery_metric("non_retryable")
                continue

            reset_ids = [task.task_id for task in running_tasks]
            prepared = self._repository.prepare_execution_for_recovery(
                execution.id,
                worker_id=self._worker_id,
                lease_seconds=self._lease_seconds,
                reset_task_ids=reset_ids,
                recovery_note=(
                    f"Recovered RUNNING execution; skipped {succeeded_count} succeeded task(s) "
                    f"and reset {len(reset_ids)} interrupted task(s)."
                ),
            )
            if prepared:
                report.resumable_execution_ids.append(execution.id)
                report.resumed_objectives[execution.id] = execution.normalized_objective
                self._record_recovery_metric("resumed")

        if report.touched_ids:
            _logger.warning(
                "Startup/stale execution recovery processed interrupted runs",
                extra={
                    "operation": "execution_recovery",
                    "recovery_attempts": len(report.resumable_execution_ids),
                    "completed_tasks": len(report.resumable_execution_ids),
                    "failed_tasks": len(report.finalized_failed_ids)
                    + len(report.finalized_partial_ids),
                },
            )
        return report
