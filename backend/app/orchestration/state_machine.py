"""Strict finite state machines for ResearchExecution and ResearchTask lifecycles."""

from datetime import datetime, timezone

from pydantic import BaseModel

from app.orchestration.exceptions import InvalidStateTransitionError
from app.orchestration.schemas import ExecutionStatus, TaskStatus

EXECUTION_TERMINAL_STATES: frozenset[ExecutionStatus] = frozenset(
    {
        ExecutionStatus.COMPLETED,
        ExecutionStatus.PARTIAL,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
    }
)

EXECUTION_TRANSITIONS: dict[ExecutionStatus, frozenset[ExecutionStatus]] = {
    ExecutionStatus.PENDING: frozenset(
        {ExecutionStatus.PLANNING, ExecutionStatus.CANCELLED, ExecutionStatus.FAILED}
    ),
    ExecutionStatus.PLANNING: frozenset(
        {ExecutionStatus.RUNNING, ExecutionStatus.FAILED, ExecutionStatus.CANCELLED}
    ),
    ExecutionStatus.RUNNING: frozenset(
        {
            ExecutionStatus.VALIDATING,
            ExecutionStatus.PARTIAL,
            ExecutionStatus.FAILED,
            ExecutionStatus.CANCELLED,
        }
    ),
    ExecutionStatus.VALIDATING: frozenset(
        {
            ExecutionStatus.COMPLETED,
            ExecutionStatus.PARTIAL,
            ExecutionStatus.FAILED,
            ExecutionStatus.CANCELLED,
        }
    ),
    ExecutionStatus.COMPLETED: frozenset(),
    ExecutionStatus.PARTIAL: frozenset(),
    ExecutionStatus.FAILED: frozenset(),
    ExecutionStatus.CANCELLED: frozenset(),
}

TASK_TERMINAL_STATES: frozenset[TaskStatus] = frozenset(
    {
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.BLOCKED,
        TaskStatus.CANCELLED,
        TaskStatus.SKIPPED,
    }
)

TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset(
        {TaskStatus.READY, TaskStatus.BLOCKED, TaskStatus.SKIPPED, TaskStatus.CANCELLED}
    ),
    TaskStatus.READY: frozenset(
        {TaskStatus.RUNNING, TaskStatus.BLOCKED, TaskStatus.SKIPPED, TaskStatus.CANCELLED}
    ),
    TaskStatus.RUNNING: frozenset(
        {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.SUCCEEDED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.BLOCKED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
    TaskStatus.SKIPPED: frozenset(),
}


class StateTransitionRecord(BaseModel):
    """Timestamped audit entry for a validated state transition."""

    from_state: str
    to_state: str
    timestamp: datetime
    reason: str | None = None


class ExecutionStateMachine:
    """Enforces legal transitions and records transition history for an execution."""

    def __init__(self, initial: ExecutionStatus = ExecutionStatus.PENDING) -> None:
        self._state = initial
        self._history: list[StateTransitionRecord] = []

    @property
    def state(self) -> ExecutionStatus:
        return self._state

    @property
    def is_terminal(self) -> bool:
        return self._state in EXECUTION_TERMINAL_STATES

    @property
    def history(self) -> list[StateTransitionRecord]:
        return list(self._history)

    @staticmethod
    def is_valid_transition(current: ExecutionStatus, target: ExecutionStatus) -> bool:
        return target in EXECUTION_TRANSITIONS.get(current, frozenset())

    def transition(self, target: ExecutionStatus, *, reason: str | None = None) -> ExecutionStatus:
        if not self.is_valid_transition(self._state, target):
            raise InvalidStateTransitionError("execution", self._state.value, target.value)
        prev = self._state
        self._state = target
        self._history.append(
            StateTransitionRecord(
                from_state=prev.value,
                to_state=target.value,
                timestamp=datetime.now(timezone.utc),
                reason=reason,
            )
        )
        return self._state


class TaskStateMachine:
    """Enforces legal transitions and records transition history for a single task."""

    def __init__(
        self,
        task_id: str,
        initial: TaskStatus = TaskStatus.PENDING,
    ) -> None:
        self.task_id = task_id
        self._state = initial
        self._history: list[StateTransitionRecord] = []

    @property
    def state(self) -> TaskStatus:
        return self._state

    @property
    def is_terminal(self) -> bool:
        return self._state in TASK_TERMINAL_STATES

    @property
    def history(self) -> list[StateTransitionRecord]:
        return list(self._history)

    @staticmethod
    def is_valid_transition(current: TaskStatus, target: TaskStatus) -> bool:
        return target in TASK_TRANSITIONS.get(current, frozenset())

    def transition(self, target: TaskStatus, *, reason: str | None = None) -> TaskStatus:
        if not self.is_valid_transition(self._state, target):
            raise InvalidStateTransitionError(
                f"task:{self.task_id}",
                self._state.value,
                target.value,
            )
        prev = self._state
        self._state = target
        self._history.append(
            StateTransitionRecord(
                from_state=prev.value,
                to_state=target.value,
                timestamp=datetime.now(timezone.utc),
                reason=reason,
            )
        )
        return self._state
