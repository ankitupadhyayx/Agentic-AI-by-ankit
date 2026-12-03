"""Centralized execution event persistence and pagination service."""

from collections import defaultdict
from threading import Lock
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import redact_sensitive_text
from app.orchestration.schemas import ExecutionEventType
from app.persistence.database import DatabaseManager
from app.persistence.models import ToolExecutionEventRecord


def _sanitize_summary(text: str | None, max_len: int = 490) -> str | None:
    if text is None:
        return None
    redacted = redact_sensitive_text(text)
    return redacted[:max_len] + "..." if len(redacted) > max_len else redacted


class ExecutionEventService:
    """Persists and queries ordered execution audit events safely."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db_manager = db_manager
        self._locks_guard = Lock()
        self._exec_locks: dict[UUID, Lock] = defaultdict(Lock)

    def _lock_for(self, execution_id: UUID) -> Lock:
        with self._locks_guard:
            return self._exec_locks[execution_id]

    def lock_for(self, execution_id: UUID) -> Lock:
        """Public per-execution lock serializing sequence_number allocation across threads."""
        return self._lock_for(execution_id)

    def append_event_in_session(
        self,
        session: Session,
        *,
        execution_id: UUID,
        event_type: ExecutionEventType,
        status: str,
        task_id: str | None = None,
        tool_name: str | None = None,
        input_summary: str | None = None,
        output_summary: str | None = None,
        duration_ms: float | None = None,
        error_code: str | None = None,
    ) -> ToolExecutionEventRecord:
        """Append an event inside an active DB session with monotonic sequence_number."""
        next_seq = (
            session.execute(
                select(func.coalesce(func.max(ToolExecutionEventRecord.sequence_number), 0) + 1)
                .where(ToolExecutionEventRecord.execution_id == execution_id)
            ).scalar_one()
        )
        record = ToolExecutionEventRecord(
            execution_id=execution_id,
            sequence_number=int(next_seq),
            task_id=task_id,
            tool_name=tool_name,
            event_type=event_type.value,
            status=status,
            input_summary=_sanitize_summary(input_summary),
            output_summary=_sanitize_summary(output_summary),
            duration_ms=duration_ms,
            error_code=error_code,
        )
        session.add(record)
        return record

    def record_event(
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
    ) -> ToolExecutionEventRecord:
        """Persist a single execution event atomically with sequence collision retry."""
        exec_lock = self._lock_for(execution_id)
        with exec_lock:
            for attempt in range(3):
                try:
                    with self._db_manager.session_scope() as session:
                        record = self.append_event_in_session(
                            session,
                            execution_id=execution_id,
                            event_type=event_type,
                            status=status,
                            task_id=task_id,
                            tool_name=tool_name,
                            input_summary=input_summary,
                            output_summary=output_summary,
                            duration_ms=duration_ms,
                            error_code=error_code,
                        )
                        session.flush()
                        session.refresh(record)
                        return record
                except IntegrityError:
                    if attempt >= 2:
                        raise
            raise RuntimeError("Unreachable event persistence state.")

    def list_events(
        self,
        execution_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ToolExecutionEventRecord], int]:
        """Return ordered execution events with total count for pagination."""
        with self._db_manager.session_scope() as session:
            total = (
                session.execute(
                    select(func.count(ToolExecutionEventRecord.id)).where(
                        ToolExecutionEventRecord.execution_id == execution_id
                    )
                ).scalar_one()
            )
            rows = (
                session.execute(
                    select(ToolExecutionEventRecord)
                    .where(ToolExecutionEventRecord.execution_id == execution_id)
                    .order_by(ToolExecutionEventRecord.sequence_number.asc())
                    .offset(offset)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            return list(rows), int(total)
