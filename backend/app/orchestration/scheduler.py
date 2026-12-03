"""Dependency-aware DAG scheduler preventing duplicate task dispatch."""

from app.orchestration.policies import (
    DependencyFailurePolicy,
    downstream_status_for_failed_dependency,
)
from app.orchestration.state_machine import TASK_TERMINAL_STATES, TaskStateMachine
from app.planning.dependency_graph import TaskDependencyGraph
from app.planning.schemas import ResearchPlan, ResearchTask, TaskStatus


class DependencyAwareScheduler:
    """Schedules ready tasks in DAG topological order while blocking failed branches."""

    def __init__(
        self,
        *,
        plan: ResearchPlan,
        graph: TaskDependencyGraph,
        failure_policy: DependencyFailurePolicy = DependencyFailurePolicy.BLOCK_DEPENDENTS,
    ) -> None:
        self._tasks_by_id: dict[str, ResearchTask] = {t.task_id: t for t in plan.tasks}
        self._graph = graph
        self._failure_policy = failure_policy
        self._machines: dict[str, TaskStateMachine] = {
            t.task_id: TaskStateMachine(t.task_id, t.status) for t in plan.tasks
        }
        self._dispatched_ids: set[str] = set()

    def get_machine(self, task_id: str) -> TaskStateMachine:
        return self._machines[task_id]

    def get_task(self, task_id: str) -> ResearchTask:
        return self._tasks_by_id[task_id]

    def status_of(self, task_id: str) -> TaskStatus:
        return self._machines[task_id].state

    def propagate_blocked_tasks(self) -> list[tuple[str, TaskStatus]]:
        """Mark tasks whose prerequisites failed/blocked/cancelled/skipped as BLOCKED/SKIPPED."""
        blocked_or_failed_ids = {
            task_id
            for task_id, machine in self._machines.items()
            if machine.state
            in {
                TaskStatus.FAILED,
                TaskStatus.BLOCKED,
                TaskStatus.SKIPPED,
                TaskStatus.CANCELLED,
            }
        }
        newly_blocked: list[tuple[str, TaskStatus]] = []
        target_status = downstream_status_for_failed_dependency(self._failure_policy)

        # Iterate in topological order so transitive blocking resolves in a single pass.
        for task_id in self._graph.topological_order():
            machine = self._machines[task_id]
            if task_id in self._dispatched_ids or machine.is_terminal:
                continue
            deps = self._graph.dependencies_of(task_id)
            if any(dep in blocked_or_failed_ids for dep in deps):
                machine.transition(target_status, reason="Upstream dependency did not succeed.")
                blocked_or_failed_ids.add(task_id)
                newly_blocked.append((task_id, target_status))

        return newly_blocked

    def acquire_ready_tasks(self) -> list[ResearchTask]:
        """Atomically transition eligible PENDING tasks to READY and mark dispatched."""
        succeeded_ids = {
            task_id
            for task_id, machine in self._machines.items()
            if machine.state == TaskStatus.SUCCEEDED
        }
        excluded_ids = set(self._dispatched_ids) | {
            task_id for task_id, machine in self._machines.items() if machine.is_terminal
        }
        ready_ids = self._graph.ready_tasks(
            succeeded_ids=succeeded_ids,
            excluded_ids=excluded_ids,
        )
        acquired: list[ResearchTask] = []
        for task_id in ready_ids:
            machine = self._machines[task_id]
            if machine.state == TaskStatus.PENDING:
                machine.transition(TaskStatus.READY, reason="All dependencies satisfied.")
            self._dispatched_ids.add(task_id)
            acquired.append(self._tasks_by_id[task_id])
        return acquired

    def mark_unfinished_cancelled(self) -> list[str]:
        """Transition any non-terminal task states to CANCELLED."""
        cancelled_ids: list[str] = []
        for task_id in self._graph.topological_order():
            machine = self._machines[task_id]
            if not machine.is_terminal:
                machine.transition(TaskStatus.CANCELLED, reason="Execution cancelled.")
                cancelled_ids.append(task_id)
        return cancelled_ids

    def all_terminal(self) -> bool:
        return all(machine.state in TASK_TERMINAL_STATES for machine in self._machines.values())

    def succeeded_count(self) -> int:
        return sum(1 for m in self._machines.values() if m.state == TaskStatus.SUCCEEDED)

    def failed_or_blocked_count(self) -> int:
        return sum(
            1
            for m in self._machines.values()
            if m.state in {TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.SKIPPED}
        )
