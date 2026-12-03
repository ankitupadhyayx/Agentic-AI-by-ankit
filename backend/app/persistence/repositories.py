"""SQLAlchemy repositories and async ExecutionPersistencePort adapter."""

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.evidence.claim_extractor import compute_claim_hash
from app.evidence.exceptions import EvidenceNotFoundError, ReportNotFoundError
from app.evidence.schemas import (
    CitationValidationItem,
    CitationValidationStatus,
    CitationValidationSummary,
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
    EvidenceVerificationStatus,
    ResearchClaimSchema,
    ResearchConflictSchema,
    ResearchReportSchema,
)
from app.orchestration.exceptions import (
    ExecutionAccessDeniedError,
    ExecutionNotFoundError,
    InvalidStateTransitionError,
    SourceNotFoundError,
)
from app.orchestration.schemas import (
    ExecutionEventType,
    ExecutionPersistencePort,
    ExecutionStatus,
)
from app.orchestration.state_machine import (
    EXECUTION_TERMINAL_STATES,
    ExecutionStateMachine,
    TaskStateMachine,
)
from app.persistence.database import DatabaseManager
from app.persistence.event_service import ExecutionEventService
from app.persistence.models import (
    ClaimEvidenceRecord,
    EvidenceRecord,
    ReportCitationRecord,
    ResearchClaimRecord,
    ResearchConflictRecord,
    ResearchExecution,
    ResearchPlanRecord,
    ResearchReportRecord,
    ResearchSession,
    ResearchSourceRecord,
    ResearchTaskRecord,
)
from app.planning.schemas import ResearchPlan, TaskStatus
from app.search.normalizer import URLCanonicalizer


def hash_owner_token(raw_token: str | None) -> str | None:
    """Hash optional caller session token with SHA-256 so raw tokens are never stored."""
    if not raw_token or not raw_token.strip():
        return None
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _hashes_match(expected_hash: str | None, caller_hash: str | None) -> bool:
    """Compare stored owner token hashes in constant time to prevent timing side-channels."""
    if expected_hash is None:
        return True
    if caller_hash is None:
        return False
    return hmac.compare_digest(expected_hash, caller_hash)


_NON_TERMINAL_EXECUTION_STATUSES: tuple[str, ...] = (
    ExecutionStatus.PENDING.value,
    ExecutionStatus.PLANNING.value,
    ExecutionStatus.RUNNING.value,
    ExecutionStatus.VALIDATING.value,
)


def hash_canonical_url(canonical_url: str) -> str:
    """Hash a canonical URL to fixed 64-char SHA-256 hex digest for index uniqueness."""
    return hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()


def _parse_optional_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def _safe_domain_from_url(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").strip().lower().rstrip(".")
        return (host or "unknown")[:255]
    except ValueError:
        return "unknown"


class ResearchRepository:
    """Transactional repository managing sessions, executions, plans, tasks, and recovery."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        event_service: ExecutionEventService,
    ) -> None:
        self._db_manager = db_manager
        self._event_service = event_service

    def create_session_and_execution(
        self,
        *,
        original_objective: str,
        normalized_objective: str,
        session_identifier: str | None = None,
        owner_token: str | None = None,
        metadata_json: dict[str, Any] | None = None,
        execution_metadata: dict[str, Any] | None = None,
        execution_deadline_at: datetime | None = None,
        max_recovery_attempts: int = 2,
    ) -> tuple[ResearchSession, ResearchExecution]:
        """Create or reuse a ResearchSession, create a PENDING execution, and log EXECUTION_CREATED."""
        owner_hash = hash_owner_token(owner_token)
        title = (
            normalized_objective[:197] + "..."
            if len(normalized_objective) > 200
            else normalized_objective
        )

        with self._db_manager.session_scope() as session:
            research_session: ResearchSession | None = None
            if session_identifier:
                research_session = (
                    session.execute(
                        select(ResearchSession).where(
                            ResearchSession.session_identifier == session_identifier
                        )
                    )
                    .scalars()
                    .first()
                )
                if research_session is not None:
                    if not _hashes_match(research_session.owner_token_hash, owner_hash):
                        raise ExecutionAccessDeniedError()

            if research_session is None:
                research_session = ResearchSession(
                    title=title,
                    session_identifier=session_identifier,
                    owner_token_hash=owner_hash,
                    metadata_json=metadata_json or {},
                )
                session.add(research_session)
                session.flush()

            execution = ResearchExecution(
                session_id=research_session.id,
                status=ExecutionStatus.PENDING.value,
                original_objective=original_objective,
                normalized_objective=normalized_objective,
                execution_metadata=execution_metadata or {},
                execution_deadline_at=execution_deadline_at,
                max_recovery_attempts=max(0, max_recovery_attempts),
                current_stage="CREATED",
                version=1,
            )
            session.add(execution)
            session.flush()

            self._event_service.append_event_in_session(
                session,
                execution_id=execution.id,
                event_type=ExecutionEventType.EXECUTION_CREATED,
                status=ExecutionStatus.PENDING.value,
                output_summary="Research execution initialized.",
            )
            session.flush()
            session.refresh(research_session)
            session.refresh(execution)
            return research_session, execution

    def get_execution_for_caller(
        self,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
        load_plans: bool = False,
    ) -> ResearchExecution:
        """Retrieve an execution with session and verify optional ownership token."""
        caller_hash = hash_owner_token(owner_token)
        with self._db_manager.session_scope() as session:
            stmt = (
                select(ResearchExecution)
                .options(selectinload(ResearchExecution.session))
                .where(ResearchExecution.id == execution_id)
            )
            if load_plans:
                stmt = stmt.options(
                    selectinload(ResearchExecution.plans).selectinload(
                        ResearchPlanRecord.tasks
                    )
                )

            execution = session.execute(stmt).scalars().first()
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            expected_hash = execution.session.owner_token_hash
            if not _hashes_match(expected_hash, caller_hash):
                raise ExecutionAccessDeniedError()

            return execution

    def transition_execution_status(
        self,
        execution_id: UUID,
        *,
        expected_from: ExecutionStatus,
        to_status: ExecutionStatus,
        error_code: str | None = None,
        error_summary: str | None = None,
        execution_metadata_patch: dict[str, Any] | None = None,
    ) -> ResearchExecution:
        """Validate transition and update execution status atomically with optimistic concurrency."""
        if not ExecutionStateMachine.is_valid_transition(expected_from, to_status):
            raise InvalidStateTransitionError(
                "execution", expected_from.value, to_status.value
            )

        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            current = session.get(ResearchExecution, execution_id)
            if current is None:
                raise ExecutionNotFoundError(str(execution_id))

            if current.status != expected_from.value:
                raise InvalidStateTransitionError(
                    "execution", current.status, to_status.value
                )

            merged_meta = dict(current.execution_metadata or {})
            if execution_metadata_patch:
                merged_meta.update(execution_metadata_patch)

            values: dict[str, Any] = {
                "status": to_status.value,
                "updated_at": now,
                "execution_metadata": merged_meta,
                "version": current.version + 1,
            }
            if to_status == ExecutionStatus.PLANNING and current.started_at is None:
                values["started_at"] = now
            if to_status in EXECUTION_TERMINAL_STATES:
                values["completed_at"] = now
            if error_code is not None:
                values["error_code"] = error_code
            if error_summary is not None:
                values["error_summary"] = error_summary[:1000]

            result = session.execute(
                update(ResearchExecution)
                .where(
                    ResearchExecution.id == execution_id,
                    ResearchExecution.status == expected_from.value,
                    ResearchExecution.version == current.version,
                )
                .values(**values)
            )
            if result.rowcount != 1:
                raise InvalidStateTransitionError(
                    "execution",
                    current.status,
                    to_status.value,
                )
            session.expire(current)
            updated = session.get(ResearchExecution, execution_id)
            assert updated is not None
            return updated

    def save_validated_plan(
        self,
        execution_id: UUID,
        plan: ResearchPlan,
        *,
        validation_status: str = "VALIDATED",
    ) -> ResearchPlanRecord:
        """Persist validated ResearchPlan and its ResearchTask rows in one transaction."""
        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            plan_record = ResearchPlanRecord(
                id=plan.plan_id,
                execution_id=execution_id,
                objective=plan.objective,
                plan_json=plan.model_dump(mode="json"),
                validation_status=validation_status,
                plan_version=1,
            )
            session.add(plan_record)
            session.flush()

            for task in plan.tasks:
                session.add(
                    ResearchTaskRecord(
                        plan_id=plan_record.id,
                        task_id=task.task_id,
                        title=task.title,
                        description=task.description,
                        task_type=task.task_type.value,
                        assigned_tool=task.assigned_tool,
                        dependencies=list(task.dependencies),
                        input_parameters=dict(task.input_parameters),
                        expected_output=task.expected_output,
                        status=task.status.value,
                        attempt_count=0,
                    )
                )

            session.flush()
            session.refresh(plan_record)
            return plan_record

    def update_task_state(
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
        """Validate task transition and persist updated task fields."""
        with self._db_manager.session_scope() as session:
            record = (
                session.execute(
                    select(ResearchTaskRecord).where(
                        ResearchTaskRecord.plan_id == plan_id,
                        ResearchTaskRecord.task_id == task_id,
                    )
                )
                .scalars()
                .first()
            )
            if record is None:
                raise ExecutionNotFoundError(f"{plan_id}:{task_id}")

            current_status = TaskStatus(record.status)
            if current_status != status and not TaskStateMachine.is_valid_transition(
                current_status, status
            ):
                raise InvalidStateTransitionError(
                    f"task:{task_id}", current_status.value, status.value
                )

            record.status = status.value
            if attempt_count is not None:
                record.attempt_count = attempt_count
            if result_json is not None:
                record.result_json = result_json
            if error_code is not None:
                record.error_code = error_code
            if error_summary is not None:
                record.error_summary = error_summary[:1000]
            if started_at is not None:
                record.started_at = started_at
            if completed_at is not None:
                record.completed_at = completed_at

    def recover_interrupted_executions(
        self,
        active_execution_ids: set[UUID] | None = None,
    ) -> list[UUID]:
        """Mark executions left non-terminal across a process restart as FAILED or PARTIAL."""
        active_ids = active_execution_ids or set()
        non_terminal = [
            ExecutionStatus.PENDING.value,
            ExecutionStatus.PLANNING.value,
            ExecutionStatus.RUNNING.value,
            ExecutionStatus.VALIDATING.value,
        ]
        now = datetime.now(timezone.utc)
        recovered: list[UUID] = []

        with self._db_manager.session_scope() as session:
            stale = (
                session.execute(
                    select(ResearchExecution)
                    .options(
                        selectinload(ResearchExecution.plans).selectinload(
                            ResearchPlanRecord.tasks
                        )
                    )
                    .where(ResearchExecution.status.in_(non_terminal))
                )
                .scalars()
                .all()
            )

            for execution in stale:
                if execution.id in active_ids:
                    continue

                succeeded_count = 0
                for plan in execution.plans:
                    for task in plan.tasks:
                        if task.status == TaskStatus.SUCCEEDED.value:
                            succeeded_count += 1
                        elif task.status in {
                            TaskStatus.PENDING.value,
                            TaskStatus.READY.value,
                            TaskStatus.RUNNING.value,
                        }:
                            task.status = TaskStatus.FAILED.value
                            task.error_code = "PROCESS_INTERRUPTED"
                            task.error_summary = (
                                "Task interrupted by process restart before completion."
                            )
                            task.completed_at = now

                final_status = (
                    ExecutionStatus.PARTIAL
                    if succeeded_count > 0
                    else ExecutionStatus.FAILED
                )
                event_type = (
                    ExecutionEventType.EXECUTION_PARTIAL
                    if succeeded_count > 0
                    else ExecutionEventType.EXECUTION_FAILED
                )
                summary = "Execution interrupted by process restart before completion."

                execution.status = final_status.value
                execution.completed_at = now
                execution.updated_at = now
                execution.error_code = "PROCESS_INTERRUPTED"
                execution.error_summary = summary
                execution.version += 1

                self._event_service.append_event_in_session(
                    session,
                    execution_id=execution.id,
                    event_type=event_type,
                    status=final_status.value,
                    output_summary=summary,
                    error_code="PROCESS_INTERRUPTED",
                )
                recovered.append(execution.id)

        return recovered

    def claim_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        execution_deadline_at: datetime | None = None,
        force_if_expired: bool = True,
    ) -> bool:
        """Atomically claim or renew an execution lease if unowned, held by worker_id, or expired."""
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=max(1, lease_seconds))
        with self._db_manager.session_scope() as session:
            current = session.get(ResearchExecution, execution_id)
            if current is None:
                return False
            if current.status not in _NON_TERMINAL_EXECUTION_STATUSES:
                return False
            if (
                current.worker_id is not None
                and current.worker_id != worker_id
                and (
                    not force_if_expired
                    or (current.lease_expires_at is not None and current.lease_expires_at > now)
                )
            ):
                return False

            current.worker_id = worker_id
            current.last_heartbeat_at = now
            current.lease_expires_at = expires_at
            current.updated_at = now
            if current.execution_deadline_at is None and execution_deadline_at is not None:
                current.execution_deadline_at = execution_deadline_at
            session.flush()
            return True

    def update_execution_heartbeat(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        current_stage: str | None = None,
        current_task_id: str | None = None,
        clear_current_task: bool = False,
    ) -> bool:
        """Extend lease expiration and update live heartbeat metadata while owned by worker_id."""
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=max(1, lease_seconds))
        values: dict[str, Any] = {
            "last_heartbeat_at": now,
            "lease_expires_at": expires_at,
            "updated_at": now,
        }
        if current_stage is not None:
            values["current_stage"] = current_stage[:48]
        if clear_current_task:
            values["current_task_id"] = None
        elif current_task_id is not None:
            values["current_task_id"] = current_task_id[:64]

        with self._db_manager.session_scope() as session:
            result = session.execute(
                update(ResearchExecution)
                .where(
                    ResearchExecution.id == execution_id,
                    ResearchExecution.worker_id == worker_id,
                    ResearchExecution.status.in_(_NON_TERMINAL_EXECUTION_STATUSES),
                )
                .values(**values)
            )
            return result.rowcount == 1

    def release_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str | None = None,
    ) -> None:
        """Release worker lease fields cleanly when an execution finishes or drains."""
        now = datetime.now(timezone.utc)
        conditions = [ResearchExecution.id == execution_id]
        if worker_id is not None:
            conditions.append(ResearchExecution.worker_id == worker_id)
        with self._db_manager.session_scope() as session:
            session.execute(
                update(ResearchExecution)
                .where(*conditions)
                .values(
                    worker_id=None,
                    lease_expires_at=None,
                    current_task_id=None,
                    updated_at=now,
                )
            )

    def record_execution_checkpoint(
        self,
        execution_id: UUID,
        *,
        stage: str,
        checkpoint_data: dict[str, Any],
        current_task_id: str | None = None,
        record_event: bool = False,
        summary: str | None = None,
    ) -> None:
        """Persist stage/task resumption checkpoint atomically on ResearchExecution."""
        now = datetime.now(timezone.utc)
        payload = dict(checkpoint_data)
        payload.setdefault("stage", stage)
        payload.setdefault("recorded_at", now.isoformat())
        with self._event_service.lock_for(execution_id):
            with self._db_manager.session_scope() as session:
                current = session.get(ResearchExecution, execution_id)
                if current is None:
                    return
                current.current_stage = stage[:48]
                current.current_task_id = current_task_id[:64] if current_task_id else None
                current.last_checkpoint_json = payload
                current.updated_at = now
                if record_event:
                    self._event_service.append_event_in_session(
                        session,
                        execution_id=execution_id,
                        event_type=ExecutionEventType.EXECUTION_CHECKPOINTED,
                        status=current.status,
                        task_id=current_task_id,
                        output_summary=summary or f"Checkpoint recorded at stage {stage}.",
                    )

    def mark_cancellation_requested(
        self,
        execution_id: UUID,
        *,
        reason: str | None = None,
        owner_token: str | None = None,
        record_event: bool = True,
    ) -> ResearchExecution:
        """Persist cooperative cancellation intent for an execution after ownership verification."""
        now = datetime.now(timezone.utc)
        with self._event_service.lock_for(execution_id):
            with self._db_manager.session_scope() as session:
                execution = self._assert_execution_access(
                    session, execution_id, owner_token=owner_token
                )
                if execution.status not in _NON_TERMINAL_EXECUTION_STATUSES:
                    return execution
                already_requested = bool(execution.cancellation_requested)
                execution.cancellation_requested = True
                execution.cancellation_reason = (reason or "Cancelled by caller.")[:300]
                execution.updated_at = now
                if record_event and not already_requested:
                    self._event_service.append_event_in_session(
                        session,
                        execution_id=execution.id,
                        event_type=ExecutionEventType.EXECUTION_CANCEL_REQUESTED,
                        status=execution.status,
                        output_summary=execution.cancellation_reason,
                    )
                session.flush()
                session.refresh(execution)
                return execution

    def is_cancellation_requested(self, execution_id: UUID) -> bool:
        """Return whether durable cancellation has been requested for an execution."""
        with self._db_manager.session_scope() as session:
            flag = session.execute(
                select(ResearchExecution.cancellation_requested).where(
                    ResearchExecution.id == execution_id
                )
            ).scalar_one_or_none()
            return bool(flag)

    def list_interrupted_executions_with_details(self) -> list[ResearchExecution]:
        """Load non-terminal executions with plans and tasks for policy-driven recovery."""
        with self._db_manager.session_scope() as session:
            rows = (
                session.execute(
                    select(ResearchExecution)
                    .options(
                        selectinload(ResearchExecution.session),
                        selectinload(ResearchExecution.plans).selectinload(
                            ResearchPlanRecord.tasks
                        ),
                    )
                    .where(ResearchExecution.status.in_(_NON_TERMINAL_EXECUTION_STATUSES))
                    .order_by(ResearchExecution.created_at.asc())
                )
                .scalars()
                .all()
            )
            return list(rows)

    def prepare_execution_for_recovery(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        reset_task_ids: list[str] | None = None,
        target_status: ExecutionStatus | None = None,
        recovery_note: str | None = None,
    ) -> bool:
        """Increment recovery count, reset retryable stale tasks, claim lease, and record recovery event."""
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=max(1, lease_seconds))
        reset_set = set(reset_task_ids or [])

        with self._db_manager.session_scope() as session:
            execution = (
                session.execute(
                    select(ResearchExecution)
                    .options(
                        selectinload(ResearchExecution.plans).selectinload(
                            ResearchPlanRecord.tasks
                        )
                    )
                    .where(ResearchExecution.id == execution_id)
                )
                .scalars()
                .first()
            )
            if execution is None or execution.status not in _NON_TERMINAL_EXECUTION_STATUSES:
                return False
            if execution.recovery_attempts >= execution.max_recovery_attempts:
                return False

            if target_status is not None and target_status.value != execution.status:
                current_status = ExecutionStatus(execution.status)
                if not ExecutionStateMachine.is_valid_transition(current_status, target_status):
                    return False
                execution.status = target_status.value

            for plan in execution.plans:
                for task in plan.tasks:
                    if task.task_id in reset_set and task.status in {
                        TaskStatus.RUNNING.value,
                        TaskStatus.PENDING.value,
                    }:
                        task.status = TaskStatus.READY.value
                        task.error_code = None
                        task.error_summary = None
                        task.completed_at = None

            execution.recovery_attempts += 1
            execution.version += 1
            execution.worker_id = worker_id
            execution.last_heartbeat_at = now
            execution.lease_expires_at = expires_at
            execution.current_task_id = None
            execution.updated_at = now

            self._event_service.append_event_in_session(
                session,
                execution_id=execution.id,
                event_type=ExecutionEventType.EXECUTION_RECOVERED,
                status=execution.status,
                output_summary=recovery_note
                or f"Execution scheduled for recovery attempt {execution.recovery_attempts}.",
            )
            session.flush()
            return True

    def finalize_unrecoverable_execution(
        self,
        execution_id: UUID,
        *,
        to_status: ExecutionStatus,
        error_code: str,
        error_summary: str,
        mark_stale_tasks_failed: bool = True,
    ) -> bool:
        """Transition an interrupted, expired, cancelled, or cap-exceeded execution to a terminal state."""
        if to_status not in EXECUTION_TERMINAL_STATES:
            raise ValueError(f"to_status must be terminal, got {to_status!r}")
        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            execution = (
                session.execute(
                    select(ResearchExecution)
                    .options(
                        selectinload(ResearchExecution.plans).selectinload(
                            ResearchPlanRecord.tasks
                        )
                    )
                    .where(ResearchExecution.id == execution_id)
                )
                .scalars()
                .first()
            )
            if execution is None or execution.status not in _NON_TERMINAL_EXECUTION_STATUSES:
                return False

            current_status = ExecutionStatus(execution.status)
            if not ExecutionStateMachine.is_valid_transition(current_status, to_status):
                return False

            stale_task_target = (
                TaskStatus.CANCELLED.value
                if to_status == ExecutionStatus.CANCELLED
                else TaskStatus.FAILED.value
            )
            if mark_stale_tasks_failed:
                for plan in execution.plans:
                    for task in plan.tasks:
                        if task.status in {
                            TaskStatus.PENDING.value,
                            TaskStatus.READY.value,
                            TaskStatus.RUNNING.value,
                        }:
                            task.status = stale_task_target
                            task.error_code = error_code
                            task.error_summary = error_summary[:1000]
                            task.completed_at = now

            execution.status = to_status.value
            execution.completed_at = now
            execution.updated_at = now
            execution.worker_id = None
            execution.lease_expires_at = None
            execution.current_task_id = None
            execution.error_code = error_code
            execution.error_summary = error_summary[:1000]
            execution.version += 1

            event_type = {
                ExecutionStatus.PARTIAL: ExecutionEventType.EXECUTION_PARTIAL,
                ExecutionStatus.CANCELLED: ExecutionEventType.EXECUTION_CANCELLED,
                ExecutionStatus.FAILED: ExecutionEventType.EXECUTION_FAILED,
            }[to_status]
            self._event_service.append_event_in_session(
                session,
                execution_id=execution.id,
                event_type=event_type,
                status=to_status.value,
                output_summary=error_summary[:500],
                error_code=error_code,
            )
            session.flush()
            return True

    def get_execution_with_plan_for_resume(
        self,
        execution_id: UUID,
    ) -> tuple[ResearchExecution, ResearchPlan | None, dict[str, ResearchTaskRecord]]:
        """Load execution, saved ResearchPlan (if present), and task records for checkpoint resumption."""
        with self._db_manager.session_scope() as session:
            execution = (
                session.execute(
                    select(ResearchExecution)
                    .options(
                        selectinload(ResearchExecution.plans).selectinload(
                            ResearchPlanRecord.tasks
                        )
                    )
                    .where(ResearchExecution.id == execution_id)
                )
                .scalars()
                .first()
            )
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))
            if not execution.plans:
                return execution, None, {}
            latest_plan_record = sorted(
                execution.plans, key=lambda rec: rec.created_at
            )[-1]
            plan = ResearchPlan.model_validate(latest_plan_record.plan_json)
            task_records = {task.task_id: task for task in latest_plan_record.tasks}
            return execution, plan, task_records

    def get_top_source_urls(self, execution_id: UUID, *, limit: int = 5) -> list[str]:
        """Return top-ranked un-extracted canonical URLs for downstream content extraction."""
        bounded_limit = max(1, min(20, limit))
        with self._db_manager.session_scope() as session:
            stmt = (
                select(ResearchSourceRecord)
                .where(
                    ResearchSourceRecord.execution_id == execution_id,
                    ResearchSourceRecord.extraction_status == "NOT_EXTRACTED",
                )
                .order_by(
                    ResearchSourceRecord.final_score.desc(),
                    ResearchSourceRecord.created_at.asc(),
                )
                .limit(bounded_limit)
            )
            rows = session.execute(stmt).scalars().all()
            return [row.canonical_url or row.url for row in rows]

    def persist_search_sources(
        self,
        execution_id: UUID,
        sources: list[dict[str, Any]],
    ) -> int:
        """Upsert deduplicated ranked search sources for an execution safely."""
        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            existing_rows = (
                session.execute(
                    select(ResearchSourceRecord).where(
                        ResearchSourceRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )
            by_hash: dict[str, ResearchSourceRecord] = {
                row.canonical_url_hash: row for row in existing_rows
            }

            touched = 0
            for src in sources:
                raw_url = str(src.get("url") or "").strip()
                canonical_url = str(src.get("canonical_url") or raw_url).strip()
                if not canonical_url:
                    continue
                canonical_hash = hash_canonical_url(canonical_url)

                incoming_queries = [
                    str(q).strip()
                    for q in (src.get("discovered_by_queries") or [])
                    if str(q).strip()
                ]
                incoming_meta = dict(src.get("metadata") or {})
                if src.get("raw_score") is not None:
                    incoming_meta["raw_score"] = src.get("raw_score")
                if src.get("provider_rank") is not None:
                    incoming_meta["provider_rank"] = src.get("provider_rank")

                new_final_score = float(src.get("final_score") or 0.0)
                new_relevance = float(src.get("relevance_score") or 0.0)
                new_freshness = float(src.get("freshness_score") or 0.0)
                new_quality = float(src.get("quality_score") or 0.0)
                new_diversity = float(src.get("diversity_score") or 0.0)
                new_snippet = str(src.get("snippet") or "")
                new_pub_at = _parse_optional_dt(src.get("published_at"))
                new_ret_at = _parse_optional_dt(src.get("retrieved_at")) or now

                existing = by_hash.get(canonical_hash)
                if existing is not None:
                    merged_queries = list(existing.discovered_by_queries or [])
                    seen_q = set(merged_queries)
                    for query in incoming_queries:
                        if query not in seen_q:
                            seen_q.add(query)
                            merged_queries.append(query)
                    existing.discovered_by_queries = merged_queries

                    if new_final_score >= existing.final_score:
                        existing.relevance_score = new_relevance
                        existing.freshness_score = new_freshness
                        existing.quality_score = new_quality
                        existing.diversity_score = new_diversity
                        existing.final_score = new_final_score
                    if len(new_snippet) > len(existing.snippet or ""):
                        existing.snippet = new_snippet
                    if new_pub_at and existing.published_at is None:
                        existing.published_at = new_pub_at

                    merged_meta = dict(existing.metadata_json or {})
                    merged_meta.update(incoming_meta)
                    existing.metadata_json = merged_meta
                    existing.updated_at = now
                    touched += 1
                    continue

                raw_source_id = src.get("source_id")
                try:
                    source_uuid = UUID(str(raw_source_id)) if raw_source_id else uuid4()
                except (ValueError, TypeError):
                    source_uuid = uuid4()
                if session.get(ResearchSourceRecord, source_uuid) is not None:
                    source_uuid = uuid4()

                domain = str(src.get("domain") or _safe_domain_from_url(canonical_url))[:255]
                title = str(src.get("title") or canonical_url)[:500]
                provider = str(src.get("provider") or "tavily")[:64]

                record = ResearchSourceRecord(
                    id=source_uuid,
                    execution_id=execution_id,
                    title=title,
                    url=raw_url or canonical_url,
                    canonical_url=canonical_url,
                    canonical_url_hash=canonical_hash,
                    domain=domain,
                    provider=provider,
                    snippet=new_snippet,
                    published_at=new_pub_at,
                    retrieved_at=new_ret_at,
                    relevance_score=new_relevance,
                    freshness_score=new_freshness,
                    quality_score=new_quality,
                    diversity_score=new_diversity,
                    final_score=new_final_score,
                    extraction_status="NOT_EXTRACTED",
                    discovered_by_queries=incoming_queries,
                    metadata_json=incoming_meta,
                    created_at=now,
                    updated_at=now,
                )
                session.add(record)
                by_hash[canonical_hash] = record
                touched += 1

            return touched

    def persist_extraction_results(
        self,
        execution_id: UUID,
        items: list[dict[str, Any]],
    ) -> int:
        """Persist extraction outputs and failure diagnostics onto ResearchSourceRecord rows."""
        now = datetime.now(timezone.utc)
        canonicalizer = URLCanonicalizer()

        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            existing_rows = (
                session.execute(
                    select(ResearchSourceRecord).where(
                        ResearchSourceRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )
            by_hash: dict[str, ResearchSourceRecord] = {
                row.canonical_url_hash: row for row in existing_rows
            }
            by_url: dict[str, ResearchSourceRecord] = {row.url: row for row in existing_rows}

            updated_count = 0
            for item in items:
                orig_url = str(item.get("original_url") or "").strip()
                item_canon = str(item.get("canonical_url") or "").strip()
                orig_canon = ""
                if orig_url:
                    try:
                        orig_canon, _ = canonicalizer.canonicalize(orig_url)
                    except Exception:
                        orig_canon = orig_url

                status = str(item.get("status") or "FAILED").upper()
                content = item.get("content")

                if status == "EXTRACTED" and isinstance(content, dict):
                    final_canon = str(
                        content.get("canonical_url") or item_canon or orig_canon or orig_url
                    ).strip()
                    if not final_canon:
                        continue
                    final_hash = hash_canonical_url(final_canon)
                    orig_hash = hash_canonical_url(orig_canon) if orig_canon else ""

                    existing = (
                        (by_hash.get(orig_hash) if orig_hash else None)
                        or by_hash.get(final_hash)
                        or (by_hash.get(hash_canonical_url(item_canon)) if item_canon else None)
                        or by_url.get(orig_url)
                    )

                    extracted_at = _parse_optional_dt(content.get("retrieved_at")) or now
                    pub_at = _parse_optional_dt(content.get("published_at"))
                    ext_title = (
                        str(content["title"]).strip()[:500]
                        if content.get("title")
                        else None
                    )
                    ext_author = (
                        str(content["author"]).strip()[:255]
                        if content.get("author")
                        else None
                    )
                    ext_text = str(content.get("main_text") or "")

                    extraction_meta = {
                        "content_type": content.get("content_type"),
                        "redirect_count": content.get("redirect_count"),
                        "extraction_duration_ms": content.get("duration_ms"),
                        "canonical_link": content.get("canonical_link"),
                    }

                    if existing is not None:
                        existing.final_url = str(content.get("final_url") or final_canon)
                        existing.extracted_text = ext_text
                        existing.extracted_title = ext_title
                        existing.meta_description = content.get("meta_description")
                        existing.author = ext_author
                        if pub_at and existing.published_at is None:
                            existing.published_at = pub_at
                        existing.extracted_at = extracted_at
                        existing.extraction_status = "EXTRACTED"
                        existing.extraction_error_code = None
                        existing.extraction_error_message = None
                        merged_meta = dict(existing.metadata_json or {})
                        merged_meta.update(
                            {k: v for k, v in extraction_meta.items() if v is not None}
                        )
                        existing.metadata_json = merged_meta
                        existing.updated_at = now
                        updated_count += 1
                    else:
                        domain = str(
                            content.get("domain") or _safe_domain_from_url(final_canon)
                        )[:255]
                        record = ResearchSourceRecord(
                            execution_id=execution_id,
                            title=(ext_title or final_canon)[:500],
                            url=orig_url or final_canon,
                            canonical_url=final_canon,
                            canonical_url_hash=final_hash,
                            final_url=str(content.get("final_url") or final_canon),
                            domain=domain,
                            provider="direct_extract",
                            snippet="",
                            extracted_text=ext_text,
                            extracted_title=ext_title,
                            meta_description=content.get("meta_description"),
                            author=ext_author,
                            published_at=pub_at,
                            retrieved_at=extracted_at,
                            extracted_at=extracted_at,
                            extraction_status="EXTRACTED",
                            discovered_by_queries=[],
                            metadata_json={
                                k: v for k, v in extraction_meta.items() if v is not None
                            },
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(record)
                        by_hash[final_hash] = record
                        updated_count += 1
                else:
                    fallback_canon = item_canon or orig_canon or orig_url
                    if not fallback_canon:
                        continue
                    target_hash = hash_canonical_url(fallback_canon)
                    orig_hash = hash_canonical_url(orig_canon) if orig_canon else ""

                    existing = (
                        by_hash.get(target_hash)
                        or (by_hash.get(orig_hash) if orig_hash else None)
                        or by_url.get(orig_url)
                    )
                    err_code = str(item.get("error_code") or "EXTRACTION_FAILED")[:64]
                    err_msg = str(item.get("error_message") or "Extraction failed.")[:500]

                    if existing is not None:
                        if existing.extracted_text and existing.extraction_status == "EXTRACTED":
                            # Preserve valid extracted content on failed re-extraction attempt.
                            merged_meta = dict(existing.metadata_json or {})
                            merged_meta["last_reextraction_error"] = {
                                "error_code": err_code,
                                "error_message": err_msg,
                                "recorded_at": now.isoformat(),
                            }
                            existing.metadata_json = merged_meta
                            existing.updated_at = now
                        else:
                            existing.extraction_status = "FAILED"
                            existing.extraction_error_code = err_code
                            existing.extraction_error_message = err_msg
                            existing.updated_at = now
                        updated_count += 1
                    else:
                        domain = _safe_domain_from_url(fallback_canon)
                        record = ResearchSourceRecord(
                            execution_id=execution_id,
                            title=fallback_canon[:500],
                            url=orig_url or fallback_canon,
                            canonical_url=fallback_canon,
                            canonical_url_hash=target_hash,
                            domain=domain,
                            provider="direct_extract",
                            snippet="",
                            extraction_status="FAILED",
                            extraction_error_code=err_code,
                            extraction_error_message=err_msg,
                            discovered_by_queries=[],
                            metadata_json={},
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(record)
                        by_hash[target_hash] = record
                        updated_count += 1

            return updated_count

    def list_execution_sources(
        self,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
        domain: str | None = None,
        extraction_status: str | None = None,
        min_relevance: float | None = None,
        sort_by: str = "final_score",
        sort_order: str = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ResearchSourceRecord], int]:
        """List filtered, sorted, paginated sources for an execution after ownership check."""
        caller_hash = hash_owner_token(owner_token)
        sort_columns = {
            "final_score": ResearchSourceRecord.final_score,
            "relevance_score": ResearchSourceRecord.relevance_score,
            "freshness_score": ResearchSourceRecord.freshness_score,
            "quality_score": ResearchSourceRecord.quality_score,
            "published_at": ResearchSourceRecord.published_at,
            "created_at": ResearchSourceRecord.created_at,
        }
        sort_column = sort_columns.get(sort_by, ResearchSourceRecord.final_score)
        order_expr = (
            sort_column.asc().nulls_last()
            if sort_order.lower() == "asc"
            else sort_column.desc().nulls_last()
        )

        with self._db_manager.session_scope() as session:
            execution = session.execute(
                select(ResearchExecution)
                .options(selectinload(ResearchExecution.session))
                .where(ResearchExecution.id == execution_id)
            ).scalars().first()
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))
            expected_hash = execution.session.owner_token_hash
            if not _hashes_match(expected_hash, caller_hash):
                raise ExecutionAccessDeniedError()

            filters = [ResearchSourceRecord.execution_id == execution_id]
            if domain is not None and domain.strip():
                filters.append(func.lower(ResearchSourceRecord.domain) == domain.strip().lower())
            if extraction_status is not None and extraction_status.strip():
                filters.append(
                    ResearchSourceRecord.extraction_status == extraction_status.strip().upper()
                )
            if min_relevance is not None:
                filters.append(ResearchSourceRecord.relevance_score >= min_relevance)

            total = int(
                session.execute(
                    select(func.count()).select_from(ResearchSourceRecord).where(*filters)
                ).scalar_one()
            )
            rows = (
                session.execute(
                    select(ResearchSourceRecord)
                    .where(*filters)
                    .order_by(order_expr, ResearchSourceRecord.created_at.asc())
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            return list(rows), total

    def get_execution_source_by_id(
        self,
        execution_id: UUID,
        source_id: UUID,
        *,
        owner_token: str | None = None,
    ) -> ResearchSourceRecord:
        """Fetch a single source scoped strictly to execution_id after ownership check."""
        caller_hash = hash_owner_token(owner_token)
        with self._db_manager.session_scope() as session:
            execution = session.execute(
                select(ResearchExecution)
                .options(selectinload(ResearchExecution.session))
                .where(ResearchExecution.id == execution_id)
            ).scalars().first()
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))
            expected_hash = execution.session.owner_token_hash
            if not _hashes_match(expected_hash, caller_hash):
                raise ExecutionAccessDeniedError()

            source = (
                session.execute(
                    select(ResearchSourceRecord).where(
                        ResearchSourceRecord.id == source_id,
                        ResearchSourceRecord.execution_id == execution_id,
                    )
                )
                .scalars()
                .first()
            )
            if source is None:
                raise SourceNotFoundError(str(execution_id), str(source_id))
            return source

    @staticmethod
    def _assert_execution_access(
        session: Session,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
    ) -> ResearchExecution:
        caller_hash = hash_owner_token(owner_token)
        execution = session.execute(
            select(ResearchExecution)
            .options(selectinload(ResearchExecution.session))
            .where(ResearchExecution.id == execution_id)
        ).scalars().first()
        if execution is None:
            raise ExecutionNotFoundError(str(execution_id))
        expected_hash = execution.session.owner_token_hash
        if not _hashes_match(expected_hash, caller_hash):
            raise ExecutionAccessDeniedError()
        return execution

    def has_execution_sources(self, execution_id: UUID) -> bool:
        """Return whether at least one ResearchSourceRecord exists for execution_id."""
        with self._db_manager.session_scope() as session:
            count = session.execute(
                select(func.count())
                .select_from(ResearchSourceRecord)
                .where(ResearchSourceRecord.execution_id == execution_id)
            ).scalar_one()
            return int(count) > 0

    def get_execution_sources_raw(self, execution_id: UUID) -> list[ResearchSourceRecord]:
        """Return all persisted ResearchSourceRecord objects ordered by descending score."""
        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))
            rows = (
                session.execute(
                    select(ResearchSourceRecord)
                    .where(ResearchSourceRecord.execution_id == execution_id)
                    .order_by(
                        ResearchSourceRecord.final_score.desc(),
                        ResearchSourceRecord.created_at.asc(),
                    )
                )
                .scalars()
                .all()
            )
            return list(rows)

    def replace_execution_evidence(
        self,
        execution_id: UUID,
        evidence_items: list[EvidenceRecordSchema],
    ) -> int:
        """Replace collected evidence passages atomically for execution_id."""
        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            valid_source_ids = set(
                session.execute(
                    select(ResearchSourceRecord.id).where(
                        ResearchSourceRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )

            session.execute(
                delete(EvidenceRecord).where(EvidenceRecord.execution_id == execution_id)
            )
            session.flush()

            inserted = 0
            seen_hashes: set[str] = set()
            for item in evidence_items:
                if item.execution_id != execution_id or item.source_id not in valid_source_ids:
                    continue
                if item.quote_hash in seen_hashes:
                    continue
                seen_hashes.add(item.quote_hash)
                session.add(
                    EvidenceRecord(
                        id=item.evidence_id,
                        execution_id=execution_id,
                        source_id=item.source_id,
                        source_url=item.source_url,
                        canonical_url=item.canonical_url,
                        source_title=item.source_title[:500],
                        domain=item.domain[:255],
                        supporting_text=item.supporting_text,
                        exact_quote=item.exact_quote,
                        quote_hash=item.quote_hash,
                        char_start=item.char_start,
                        char_end=item.char_end,
                        section_hint=item.section_hint[:200] if item.section_hint else None,
                        evidence_type=item.evidence_type.value,
                        relevance_score=item.relevance_score,
                        quality_score=item.quality_score,
                        published_at=item.published_at,
                        retrieved_at=item.retrieved_at,
                        extracted_at=item.extracted_at,
                        verification_status=item.verification_status.value,
                        limitations=list(item.limitations),
                        created_at=now,
                        updated_at=now,
                    )
                )
                inserted += 1
            return inserted

    def replace_execution_claims_and_conflicts(
        self,
        execution_id: UUID,
        *,
        evidence_items: list[EvidenceRecordSchema],
        claims: list[ResearchClaimSchema],
        claim_links: list[ClaimEvidenceLinkSchema],
        conflicts: list[ResearchConflictSchema],
    ) -> None:
        """Persist claims, claim-evidence links, updated evidence quality, and conflicts."""
        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            session.execute(
                delete(ClaimEvidenceRecord).where(
                    ClaimEvidenceRecord.execution_id == execution_id
                )
            )
            session.execute(
                delete(ResearchConflictRecord).where(
                    ResearchConflictRecord.execution_id == execution_id
                )
            )
            session.execute(
                delete(ResearchClaimRecord).where(
                    ResearchClaimRecord.execution_id == execution_id
                )
            )
            session.flush()

            ev_rows = (
                session.execute(
                    select(EvidenceRecord).where(EvidenceRecord.execution_id == execution_id)
                )
                .scalars()
                .all()
            )
            ev_db_by_id = {row.id: row for row in ev_rows}
            for item in evidence_items:
                db_row = ev_db_by_id.get(item.evidence_id)
                if db_row is not None:
                    db_row.quality_score = item.quality_score
                    db_row.verification_status = item.verification_status.value
                    db_row.updated_at = now

            valid_claim_ids: set[UUID] = set()
            seen_claim_hashes: set[str] = set()
            for claim in claims:
                if claim.execution_id != execution_id:
                    continue
                c_hash = compute_claim_hash(claim.claim_text)
                if c_hash in seen_claim_hashes:
                    continue
                seen_claim_hashes.add(c_hash)
                valid_claim_ids.add(claim.claim_id)
                session.add(
                    ResearchClaimRecord(
                        id=claim.claim_id,
                        execution_id=execution_id,
                        claim_text=claim.claim_text,
                        claim_hash=c_hash,
                        claim_category=claim.claim_category.value,
                        importance=claim.importance.value,
                        support_status=claim.support_status.value,
                        confidence_score=claim.confidence_score,
                        confidence_label=claim.confidence_label,
                        conflict_status=claim.conflict_status,
                        limitations=claim.limitations,
                        metadata_json={},
                        created_at=now,
                        updated_at=now,
                    )
                )

            valid_source_ids = set(
                session.execute(
                    select(ResearchSourceRecord.id).where(
                        ResearchSourceRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )
            session.flush()

            seen_pairs: set[tuple[UUID, UUID]] = set()
            for link in claim_links:
                if (
                    link.execution_id != execution_id
                    or link.claim_id not in valid_claim_ids
                    or link.evidence_id not in ev_db_by_id
                    or link.source_id not in valid_source_ids
                ):
                    continue
                pair = (link.claim_id, link.evidence_id)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                session.add(
                    ClaimEvidenceRecord(
                        id=link.link_id,
                        execution_id=execution_id,
                        claim_id=link.claim_id,
                        evidence_id=link.evidence_id,
                        source_id=link.source_id,
                        stance=link.stance.value,
                        relevance_score=link.relevance_score,
                        rationale_summary=link.rationale_summary,
                        created_at=now,
                    )
                )

            for conflict in conflicts:
                if conflict.execution_id != execution_id:
                    continue
                session.add(
                    ResearchConflictRecord(
                        id=conflict.conflict_id,
                        execution_id=execution_id,
                        claim_ids=[str(cid) for cid in conflict.claim_ids],
                        side_a_evidence_ids=[str(eid) for eid in conflict.side_a_evidence_ids],
                        side_b_evidence_ids=[str(eid) for eid in conflict.side_b_evidence_ids],
                        conflict_category=conflict.conflict_category.value,
                        description=conflict.description,
                        severity=conflict.severity.value,
                        resolution_status=conflict.resolution_status.value,
                        resolution_notes=conflict.resolution_notes,
                        created_at=now,
                        updated_at=now,
                    )
                )

    def save_research_report(
        self,
        *,
        execution_id: UUID,
        report: ResearchReportSchema,
        citation_results: list[CitationValidationItem],
    ) -> ResearchReportSchema:
        """Persist or regenerate the single active report and its citation audit records."""
        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            execution = session.get(ResearchExecution, execution_id)
            if execution is None:
                raise ExecutionNotFoundError(str(execution_id))

            existing = (
                session.execute(
                    select(ResearchReportRecord).where(
                        ResearchReportRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .first()
            )
            serialized = report.model_dump(mode="json")

            if existing is not None:
                # Preserve original report_id on regeneration or sync schema ID cleanly
                report.report_id = existing.id
                serialized["report_id"] = str(existing.id)
                existing.title = report.title[:500]
                existing.research_goal = report.research_goal
                existing.status = report.status.value
                existing.provider = report.provider[:64]
                existing.model = report.model[:128] if report.model else None
                existing.validation_passed = report.validation_passed
                existing.repair_attempts = report.repair_attempts
                existing.evidence_coverage_pct = report.quality_summary.evidence_coverage_pct
                existing.report_json = serialized
                existing.markdown_content = report.markdown_content
                existing.generated_at = report.generated_at
                existing.updated_at = now
                report_row = existing
                session.execute(
                    delete(ReportCitationRecord).where(
                        ReportCitationRecord.report_id == existing.id
                    )
                )
                session.flush()
            else:
                report_row = ResearchReportRecord(
                    id=report.report_id,
                    execution_id=execution_id,
                    title=report.title[:500],
                    research_goal=report.research_goal,
                    status=report.status.value,
                    provider=report.provider[:64],
                    model=report.model[:128] if report.model else None,
                    validation_passed=report.validation_passed,
                    repair_attempts=report.repair_attempts,
                    evidence_coverage_pct=report.quality_summary.evidence_coverage_pct,
                    report_json=serialized,
                    markdown_content=report.markdown_content,
                    generated_at=report.generated_at,
                    created_at=now,
                    updated_at=now,
                )
                session.add(report_row)
                session.flush()

            valid_src_ids = set(
                session.execute(
                    select(ResearchSourceRecord.id).where(
                        ResearchSourceRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )
            valid_ev_ids = set(
                session.execute(
                    select(EvidenceRecord.id).where(EvidenceRecord.execution_id == execution_id)
                )
                .scalars()
                .all()
            )
            valid_cl_ids = set(
                session.execute(
                    select(ResearchClaimRecord.id).where(
                        ResearchClaimRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )

            for item in citation_results:
                fk_src = (
                    item.claimed_source_id
                    if item.claimed_source_id in valid_src_ids
                    else None
                )
                fk_ev = (
                    item.claimed_evidence_id
                    if item.claimed_evidence_id in valid_ev_ids
                    else None
                )
                fk_cl = (
                    item.claimed_claim_id
                    if item.claimed_claim_id in valid_cl_ids
                    else None
                )
                session.add(
                    ReportCitationRecord(
                        report_id=report_row.id,
                        execution_id=execution_id,
                        source_id=fk_src,
                        evidence_id=fk_ev,
                        claim_id=fk_cl,
                        target_type=item.target_type[:32],
                        citation_key=item.citation_key[:128],
                        validation_status=item.status.value[:40],
                        valid=item.valid,
                        message=item.message[:500],
                        created_at=now,
                    )
                )

            return report

    def load_existing_phase5_snapshot(self, execution_id: UUID) -> dict[str, Any] | None:
        """Load persisted report + intelligence entities cleanly for idempotent POST /report."""
        with self._db_manager.session_scope() as session:
            report_row = (
                session.execute(
                    select(ResearchReportRecord)
                    .options(selectinload(ResearchReportRecord.citations))
                    .where(ResearchReportRecord.execution_id == execution_id)
                )
                .scalars()
                .first()
            )
            if report_row is None:
                return None

            report_schema = ResearchReportSchema.model_validate(report_row.report_json)
            ev_rows = (
                session.execute(
                    select(EvidenceRecord).where(EvidenceRecord.execution_id == execution_id)
                )
                .scalars()
                .all()
            )
            cl_rows = (
                session.execute(
                    select(ResearchClaimRecord).where(
                        ResearchClaimRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )
            link_rows = (
                session.execute(
                    select(ClaimEvidenceRecord).where(
                        ClaimEvidenceRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )
            cf_rows = (
                session.execute(
                    select(ResearchConflictRecord).where(
                        ResearchConflictRecord.execution_id == execution_id
                    )
                )
                .scalars()
                .all()
            )

            claim_ids_by_ev: dict[UUID, list[UUID]] = {}
            ev_ids_by_claim: dict[UUID, list[UUID]] = {}
            links: list[ClaimEvidenceLinkSchema] = []
            for lr in link_rows:
                claim_ids_by_ev.setdefault(lr.evidence_id, []).append(lr.claim_id)
                ev_ids_by_claim.setdefault(lr.claim_id, []).append(lr.evidence_id)
                links.append(
                    ClaimEvidenceLinkSchema(
                        link_id=lr.id,
                        execution_id=lr.execution_id,
                        claim_id=lr.claim_id,
                        evidence_id=lr.evidence_id,
                        source_id=lr.source_id,
                        stance=ClaimRelationStance(lr.stance),
                        relevance_score=lr.relevance_score,
                        rationale_summary=lr.rationale_summary,
                    )
                )

            evidence_items = [
                EvidenceRecordSchema(
                    evidence_id=er.id,
                    execution_id=er.execution_id,
                    source_id=er.source_id,
                    source_url=er.source_url,
                    canonical_url=er.canonical_url,
                    source_title=er.source_title,
                    domain=er.domain,
                    supporting_text=er.supporting_text,
                    exact_quote=er.exact_quote,
                    quote_hash=er.quote_hash,
                    char_start=er.char_start,
                    char_end=er.char_end,
                    section_hint=er.section_hint,
                    claim_ids=claim_ids_by_ev.get(er.id, []),
                    evidence_type=EvidenceType(er.evidence_type),
                    relevance_score=er.relevance_score,
                    quality_score=er.quality_score,
                    published_at=er.published_at,
                    retrieved_at=er.retrieved_at,
                    extracted_at=er.extracted_at,
                    verification_status=EvidenceVerificationStatus(er.verification_status),
                    limitations=list(er.limitations or []),
                    created_at=er.created_at,
                )
                for er in ev_rows
            ]

            claims = [
                ResearchClaimSchema(
                    claim_id=cr.id,
                    execution_id=cr.execution_id,
                    claim_text=cr.claim_text,
                    claim_category=ClaimCategory(cr.claim_category),
                    importance=ClaimImportance(cr.importance),
                    evidence_ids=ev_ids_by_claim.get(cr.id, []),
                    support_status=ClaimSupportStatus(cr.support_status),
                    confidence_score=cr.confidence_score,
                    confidence_label=cr.confidence_label,  # type: ignore[arg-type]
                    conflict_status=cr.conflict_status,  # type: ignore[arg-type]
                    limitations=cr.limitations,
                )
                for cr in cl_rows
            ]

            conflicts = [
                ResearchConflictSchema(
                    conflict_id=cf.id,
                    execution_id=cf.execution_id,
                    claim_ids=[UUID(c) for c in (cf.claim_ids or [])],
                    side_a_evidence_ids=[UUID(e) for e in (cf.side_a_evidence_ids or [])],
                    side_b_evidence_ids=[UUID(e) for e in (cf.side_b_evidence_ids or [])],
                    conflict_category=ConflictCategory(cf.conflict_category),
                    description=cf.description,
                    severity=ConflictSeverity(cf.severity),
                    resolution_status=ConflictResolutionStatus(cf.resolution_status),
                    resolution_notes=cf.resolution_notes,
                )
                for cf in cf_rows
            ]

            citations = [
                CitationValidationItem(
                    citation_key=cit.citation_key,
                    target_type=cit.target_type,  # type: ignore[arg-type]
                    claimed_source_id=cit.source_id,
                    claimed_evidence_id=cit.evidence_id,
                    claimed_claim_id=cit.claim_id,
                    status=CitationValidationStatus(cit.validation_status),
                    valid=cit.valid,
                    message=cit.message,
                )
                for cit in report_row.citations
            ]
            valid_c = sum(1 for item in citations if item.valid)
            invalid_c = len(citations) - valid_c

            return {
                "report": report_schema,
                "evidence_items": evidence_items,
                "claims": claims,
                "claim_links": links,
                "conflicts": conflicts,
                "coverage": report_schema.quality_summary,
                "citation_summary": CitationValidationSummary(
                    total_checked=len(citations),
                    valid_count=valid_c,
                    invalid_count=invalid_c,
                    results=citations,
                    all_valid=(invalid_c == 0),
                ),
            }

    def list_execution_evidence(
        self,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
        verification_status: str | None = None,
        source_id: UUID | None = None,
        evidence_type: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[EvidenceRecord, list[UUID]]], int]:
        """List paginated evidence records for an execution after ownership verification."""
        with self._db_manager.session_scope() as session:
            self._assert_execution_access(session, execution_id, owner_token=owner_token)

            filters = [EvidenceRecord.execution_id == execution_id]
            if verification_status:
                filters.append(
                    EvidenceRecord.verification_status == verification_status.strip().upper()
                )
            if source_id is not None:
                filters.append(EvidenceRecord.source_id == source_id)
            if evidence_type:
                filters.append(
                    EvidenceRecord.evidence_type == evidence_type.strip().upper()
                )

            total = int(
                session.execute(
                    select(func.count()).select_from(EvidenceRecord).where(*filters)
                ).scalar_one()
            )
            rows = (
                session.execute(
                    select(EvidenceRecord)
                    .where(*filters)
                    .order_by(
                        EvidenceRecord.relevance_score.desc(),
                        EvidenceRecord.quality_score.desc(),
                        EvidenceRecord.created_at.asc(),
                    )
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            ev_ids = [r.id for r in rows]
            claim_map: dict[UUID, list[UUID]] = {eid: [] for eid in ev_ids}
            if ev_ids:
                link_pairs = session.execute(
                    select(ClaimEvidenceRecord.evidence_id, ClaimEvidenceRecord.claim_id).where(
                        ClaimEvidenceRecord.evidence_id.in_(ev_ids)
                    )
                ).all()
                for eid, cid in link_pairs:
                    claim_map.setdefault(eid, []).append(cid)

            return [(row, claim_map.get(row.id, [])) for row in rows], total

    def get_execution_evidence_by_id(
        self,
        execution_id: UUID,
        evidence_id: UUID,
        *,
        owner_token: str | None = None,
    ) -> tuple[EvidenceRecord, list[UUID]]:
        """Retrieve a single evidence record scoped strictly to execution_id."""
        with self._db_manager.session_scope() as session:
            self._assert_execution_access(session, execution_id, owner_token=owner_token)
            row = (
                session.execute(
                    select(EvidenceRecord).where(
                        EvidenceRecord.id == evidence_id,
                        EvidenceRecord.execution_id == execution_id,
                    )
                )
                .scalars()
                .first()
            )
            if row is None:
                raise EvidenceNotFoundError(str(execution_id), str(evidence_id))
            cids = list(
                session.execute(
                    select(ClaimEvidenceRecord.claim_id).where(
                        ClaimEvidenceRecord.evidence_id == row.id,
                        ClaimEvidenceRecord.execution_id == execution_id,
                    )
                )
                .scalars()
                .all()
            )
            return row, cids

    def list_execution_claims(
        self,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
        support_status: str | None = None,
        importance: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[ResearchClaimRecord, list[ClaimEvidenceRecord]]], int]:
        """List paginated claims paired with ClaimEvidence links for an execution."""
        with self._db_manager.session_scope() as session:
            self._assert_execution_access(session, execution_id, owner_token=owner_token)

            filters = [ResearchClaimRecord.execution_id == execution_id]
            if support_status:
                filters.append(
                    ResearchClaimRecord.support_status == support_status.strip().upper()
                )
            if importance:
                filters.append(ResearchClaimRecord.importance == importance.strip().upper())

            total = int(
                session.execute(
                    select(func.count()).select_from(ResearchClaimRecord).where(*filters)
                ).scalar_one()
            )
            rows = (
                session.execute(
                    select(ResearchClaimRecord)
                    .where(*filters)
                    .order_by(
                        ResearchClaimRecord.confidence_score.desc(),
                        ResearchClaimRecord.created_at.asc(),
                    )
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            cids = [r.id for r in rows]
            links_by_claim: dict[UUID, list[ClaimEvidenceRecord]] = {cid: [] for cid in cids}
            if cids:
                link_rows = (
                    session.execute(
                        select(ClaimEvidenceRecord).where(
                            ClaimEvidenceRecord.claim_id.in_(cids),
                            ClaimEvidenceRecord.execution_id == execution_id,
                        )
                    )
                    .scalars()
                    .all()
                )
                for lr in link_rows:
                    links_by_claim.setdefault(lr.claim_id, []).append(lr)

            return [(row, links_by_claim.get(row.id, [])) for row in rows], total

    def list_execution_conflicts(
        self,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
        conflict_category: str | None = None,
        severity: str | None = None,
        resolution_status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ResearchConflictRecord], int]:
        """List detected conflicts for an execution after ownership verification."""
        with self._db_manager.session_scope() as session:
            self._assert_execution_access(session, execution_id, owner_token=owner_token)

            filters = [ResearchConflictRecord.execution_id == execution_id]
            if conflict_category:
                filters.append(
                    ResearchConflictRecord.conflict_category
                    == conflict_category.strip().upper()
                )
            if severity:
                filters.append(ResearchConflictRecord.severity == severity.strip().upper())
            if resolution_status:
                filters.append(
                    ResearchConflictRecord.resolution_status
                    == resolution_status.strip().upper()
                )

            total = int(
                session.execute(
                    select(func.count()).select_from(ResearchConflictRecord).where(*filters)
                ).scalar_one()
            )
            rows = (
                session.execute(
                    select(ResearchConflictRecord)
                    .where(*filters)
                    .order_by(ResearchConflictRecord.created_at.asc())
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            return list(rows), total

    def get_execution_report(
        self,
        execution_id: UUID,
        *,
        owner_token: str | None = None,
    ) -> tuple[ResearchReportRecord, list[ReportCitationRecord]]:
        """Retrieve persisted report and citations by execution_id after ownership check."""
        with self._db_manager.session_scope() as session:
            self._assert_execution_access(session, execution_id, owner_token=owner_token)
            row = (
                session.execute(
                    select(ResearchReportRecord)
                    .options(selectinload(ResearchReportRecord.citations))
                    .where(ResearchReportRecord.execution_id == execution_id)
                )
                .scalars()
                .first()
            )
            if row is None:
                raise ReportNotFoundError(str(execution_id))
            return row, list(row.citations)

    def get_report_by_id(
        self,
        report_id: UUID,
        *,
        owner_token: str | None = None,
    ) -> tuple[ResearchReportRecord, list[ReportCitationRecord]]:
        """Retrieve persisted report by report_id enforcing parent session ownership."""
        caller_hash = hash_owner_token(owner_token)
        with self._db_manager.session_scope() as session:
            row = (
                session.execute(
                    select(ResearchReportRecord)
                    .options(
                        selectinload(ResearchReportRecord.citations),
                        selectinload(ResearchReportRecord.execution).selectinload(
                            ResearchExecution.session
                        ),
                    )
                    .where(ResearchReportRecord.id == report_id)
                )
                .scalars()
                .first()
            )
            if row is None:
                raise ReportNotFoundError(str(report_id))
            expected_hash = row.execution.session.owner_token_hash
            if not _hashes_match(expected_hash, caller_hash):
                raise ExecutionAccessDeniedError()
            return row, list(row.citations)

    @staticmethod
    def _caller_scope_condition(caller_hash: str | None) -> Any:
        if caller_hash is None:
            return ResearchSession.owner_token_hash.is_(None)
        return ResearchSession.owner_token_hash == caller_hash

    def list_executions_for_caller(
        self,
        *,
        owner_token: str | None = None,
        q: str | None = None,
        status: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int, dict[str, int]]:
        """List paginated caller-scoped executions and scoped summary counters."""
        caller_hash = hash_owner_token(owner_token)
        scope_cond = self._caller_scope_condition(caller_hash)

        with self._db_manager.session_scope() as session:
            base_filters: list[Any] = [scope_cond]
            if q is not None and q.strip():
                term = f"%{q.strip()}%"
                base_filters.append(ResearchExecution.normalized_objective.ilike(term))
            if status is not None and status.strip():
                base_filters.append(ResearchExecution.status == status.strip().upper())
            if date_from is not None:
                base_filters.append(ResearchExecution.created_at >= date_from)
            if date_to is not None:
                base_filters.append(ResearchExecution.created_at <= date_to)

            # Summary stats across the caller's entire owned scope (regardless of pagination/filter)
            grouped_counts = session.execute(
                select(ResearchExecution.status, func.count())
                .join(ResearchSession, ResearchExecution.session_id == ResearchSession.id)
                .where(scope_cond)
                .group_by(ResearchExecution.status)
            ).all()
            status_map = {str(st): int(cnt) for st, cnt in grouped_counts}
            summary = {
                "total": sum(status_map.values()),
                "completed": status_map.get(ExecutionStatus.COMPLETED.value, 0),
                "partial": status_map.get(ExecutionStatus.PARTIAL.value, 0),
                "failed": status_map.get(ExecutionStatus.FAILED.value, 0),
                "cancelled": status_map.get(ExecutionStatus.CANCELLED.value, 0),
                "active": sum(
                    status_map.get(st, 0) for st in _NON_TERMINAL_EXECUTION_STATUSES
                ),
            }

            total = int(
                session.execute(
                    select(func.count())
                    .select_from(ResearchExecution)
                    .join(ResearchSession, ResearchExecution.session_id == ResearchSession.id)
                    .where(*base_filters)
                ).scalar_one()
            )

            sort_col_map = {
                "created_at": ResearchExecution.created_at,
                "started_at": ResearchExecution.started_at,
                "completed_at": ResearchExecution.completed_at,
                "status": ResearchExecution.status,
            }
            sort_col = sort_col_map.get(sort_by, ResearchExecution.created_at)
            order_expr = sort_col.asc() if sort_order == "asc" else sort_col.desc()

            rows = (
                session.execute(
                    select(ResearchExecution)
                    .join(ResearchSession, ResearchExecution.session_id == ResearchSession.id)
                    .where(*base_filters)
                    .order_by(order_expr, ResearchExecution.created_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )

            exec_ids = [row.id for row in rows]
            src_counts: dict[UUID, int] = {}
            ev_counts: dict[UUID, int] = {}
            report_ids: dict[UUID, UUID] = {}
            if exec_ids:
                for eid, cnt in session.execute(
                    select(ResearchSourceRecord.execution_id, func.count())
                    .where(ResearchSourceRecord.execution_id.in_(exec_ids))
                    .group_by(ResearchSourceRecord.execution_id)
                ).all():
                    src_counts[eid] = int(cnt)
                for eid, cnt in session.execute(
                    select(EvidenceRecord.execution_id, func.count())
                    .where(EvidenceRecord.execution_id.in_(exec_ids))
                    .group_by(EvidenceRecord.execution_id)
                ).all():
                    ev_counts[eid] = int(cnt)
                for eid, rid in session.execute(
                    select(ResearchReportRecord.execution_id, ResearchReportRecord.id)
                    .where(ResearchReportRecord.execution_id.in_(exec_ids))
                ).all():
                    report_ids[eid] = rid

            items: list[dict[str, Any]] = []
            for row in rows:
                duration_s: float | None = None
                if row.started_at is not None:
                    end_ref = row.completed_at or datetime.now(timezone.utc)
                    duration_s = round(max(0.0, (end_ref - row.started_at).total_seconds()), 2)
                rep_id = report_ids.get(row.id)
                items.append(
                    {
                        "execution_id": row.id,
                        "session_id": row.session_id,
                        "objective": row.normalized_objective,
                        "status": row.status,
                        "current_stage": row.current_stage,
                        "created_at": row.created_at,
                        "started_at": row.started_at,
                        "completed_at": row.completed_at,
                        "duration_seconds": duration_s,
                        "source_count": src_counts.get(row.id, 0),
                        "evidence_count": ev_counts.get(row.id, 0),
                        "has_report": rep_id is not None,
                        "report_id": rep_id,
                        "recovery_attempts": int(row.recovery_attempts or 0),
                        "error_code": row.error_code,
                    }
                )
            return items, total, summary

    def list_reports_for_caller(
        self,
        *,
        owner_token: str | None = None,
        q: str | None = None,
        status: str | None = None,
        sort_by: str = "generated_at",
        sort_order: str = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """List paginated caller-scoped persisted ResearchReports with quality summaries."""
        caller_hash = hash_owner_token(owner_token)
        scope_cond = self._caller_scope_condition(caller_hash)

        with self._db_manager.session_scope() as session:
            filters: list[Any] = [scope_cond]
            if q is not None and q.strip():
                term = f"%{q.strip()}%"
                filters.append(
                    or_(
                        ResearchReportRecord.title.ilike(term),
                        ResearchReportRecord.research_goal.ilike(term),
                    )
                )
            if status is not None and status.strip():
                filters.append(ResearchReportRecord.status == status.strip().upper())

            total = int(
                session.execute(
                    select(func.count())
                    .select_from(ResearchReportRecord)
                    .join(ResearchExecution, ResearchReportRecord.execution_id == ResearchExecution.id)
                    .join(ResearchSession, ResearchExecution.session_id == ResearchSession.id)
                    .where(*filters)
                ).scalar_one()
            )

            sort_col_map = {
                "generated_at": ResearchReportRecord.generated_at,
                "title": ResearchReportRecord.title,
                "status": ResearchReportRecord.status,
            }
            sort_col = sort_col_map.get(sort_by, ResearchReportRecord.generated_at)
            order_expr = sort_col.asc() if sort_order == "asc" else sort_col.desc()

            rows = (
                session.execute(
                    select(ResearchReportRecord)
                    .options(selectinload(ResearchReportRecord.citations))
                    .join(ResearchExecution, ResearchReportRecord.execution_id == ResearchExecution.id)
                    .join(ResearchSession, ResearchExecution.session_id == ResearchSession.id)
                    .where(*filters)
                    .order_by(order_expr, ResearchReportRecord.generated_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )

            items: list[dict[str, Any]] = []
            for row in rows:
                rep_json = row.report_json or {}
                qual = CoverageMetricsSummary.model_validate(
                    rep_json.get("quality_summary") or {}
                )
                valid_c = sum(1 for c in row.citations if c.valid)
                invalid_c = len(row.citations) - valid_c
                items.append(
                    {
                        "report_id": row.id,
                        "execution_id": row.execution_id,
                        "title": row.title,
                        "research_goal": row.research_goal,
                        "status": row.status,
                        "validation_passed": bool(row.validation_passed),
                        "generated_at": row.generated_at,
                        "provider": row.provider,
                        "model": row.model,
                        "quality_summary": qual,
                        "citation_valid_count": valid_c,
                        "citation_invalid_count": invalid_c,
                    }
                )
            return items, total


class SqlAlchemyExecutionStore(ExecutionPersistencePort):
    """Async ExecutionPersistencePort delegating short transactions via asyncio.to_thread."""

    def __init__(
        self,
        repository: ResearchRepository,
        event_service: ExecutionEventService,
    ) -> None:
        self._repository = repository
        self._event_service = event_service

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
        await asyncio.to_thread(
            self._repository.transition_execution_status,
            execution_id,
            expected_from=expected_from,
            to_status=to_status,
            error_code=error_code,
            error_summary=error_summary,
            execution_metadata_patch=execution_metadata_patch,
        )

    async def save_validated_plan(
        self,
        execution_id: UUID,
        plan: ResearchPlan,
        *,
        validation_status: str = "VALIDATED",
    ) -> None:
        await asyncio.to_thread(
            self._repository.save_validated_plan,
            execution_id,
            plan,
            validation_status=validation_status,
        )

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
        await asyncio.to_thread(
            self._repository.update_task_state,
            plan_id,
            task_id,
            status=status,
            attempt_count=attempt_count,
            result_json=result_json,
            error_code=error_code,
            error_summary=error_summary,
            started_at=started_at,
            completed_at=completed_at,
        )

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
        await asyncio.to_thread(
            self._event_service.record_event,
            execution_id,
            event_type=event_type,
            status=status,
            task_id=task_id,
            tool_name=tool_name,
            input_summary=input_summary,
            output_summary=output_summary,
            duration_ms=duration_ms,
            error_code=error_code,
        )

    async def get_top_source_urls(
        self,
        execution_id: UUID,
        *,
        limit: int = 5,
    ) -> list[str]:
        return await asyncio.to_thread(
            self._repository.get_top_source_urls,
            execution_id,
            limit=limit,
        )

    async def persist_search_sources(
        self,
        execution_id: UUID,
        sources: list[dict[str, Any]],
    ) -> int:
        return await asyncio.to_thread(
            self._repository.persist_search_sources,
            execution_id,
            sources,
        )

    async def persist_extraction_results(
        self,
        execution_id: UUID,
        items: list[dict[str, Any]],
    ) -> int:
        return await asyncio.to_thread(
            self._repository.persist_extraction_results,
            execution_id,
            items,
        )

    async def has_execution_sources(self, execution_id: UUID) -> bool:
        return await asyncio.to_thread(
            self._repository.has_execution_sources,
            execution_id,
        )

    async def claim_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
        execution_deadline_at: datetime | None = None,
        force_if_expired: bool = True,
    ) -> bool:
        return await asyncio.to_thread(
            self._repository.claim_execution_lease,
            execution_id,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            execution_deadline_at=execution_deadline_at,
            force_if_expired=force_if_expired,
        )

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
        return await asyncio.to_thread(
            self._repository.update_execution_heartbeat,
            execution_id,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            current_stage=current_stage,
            current_task_id=current_task_id,
            clear_current_task=clear_current_task,
        )

    async def release_execution_lease(
        self,
        execution_id: UUID,
        *,
        worker_id: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._repository.release_execution_lease,
            execution_id,
            worker_id=worker_id,
        )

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
        await asyncio.to_thread(
            self._repository.record_execution_checkpoint,
            execution_id,
            stage=stage,
            checkpoint_data=checkpoint_data,
            current_task_id=current_task_id,
            record_event=record_event,
            summary=summary,
        )

    async def is_cancellation_requested(self, execution_id: UUID) -> bool:
        return await asyncio.to_thread(
            self._repository.is_cancellation_requested,
            execution_id,
        )

    async def get_execution_with_plan_for_resume(
        self,
        execution_id: UUID,
    ) -> tuple[Any, ResearchPlan | None, dict[str, Any]]:
        return await asyncio.to_thread(
            self._repository.get_execution_with_plan_for_resume,
            execution_id,
        )
