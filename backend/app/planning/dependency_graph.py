"""Deterministic TaskDependencyGraph using Kahn's algorithm for DAG validation and scheduling."""

from collections import defaultdict
import heapq

from app.planning.exceptions import PlanCycleError, PlanValidationError
from app.planning.schemas import ResearchTask


class TaskDependencyGraph:
    """Directed Acyclic Graph (DAG) representation of ResearchTask dependencies."""

    def __init__(self, tasks: list[ResearchTask]) -> None:
        if not tasks:
            raise PlanValidationError("A research plan must contain at least one task.")

        self._tasks_by_id: dict[str, ResearchTask] = {}
        self._order_index: dict[str, int] = {}
        for idx, task in enumerate(tasks):
            if task.task_id in self._tasks_by_id:
                raise PlanValidationError(
                    f"Duplicate task_id '{task.task_id}' found in plan."
                )
            self._tasks_by_id[task.task_id] = task
            self._order_index[task.task_id] = idx

        self._dependencies: dict[str, tuple[str, ...]] = {}
        self._dependents: dict[str, list[str]] = defaultdict(list)
        self._in_degree: dict[str, int] = {task.task_id: 0 for task in tasks}

        for task in tasks:
            seen_deps: set[str] = set()
            for dep_id in task.dependencies:
                if dep_id == task.task_id:
                    raise PlanValidationError(
                        f"Task '{task.task_id}' cannot depend on itself."
                    )
                if dep_id in seen_deps:
                    raise PlanValidationError(
                        f"Task '{task.task_id}' contains duplicate dependency '{dep_id}'."
                    )
                if dep_id not in self._tasks_by_id:
                    raise PlanValidationError(
                        f"Task '{task.task_id}' references missing dependency '{dep_id}'."
                    )
                seen_deps.add(dep_id)
                self._dependents[dep_id].append(task.task_id)
                self._in_degree[task.task_id] += 1

            self._dependencies[task.task_id] = tuple(task.dependencies)

        self._topo_order, self._depths = self._compute_kahn_order_and_depths()

    def _compute_kahn_order_and_depths(self) -> tuple[list[str], dict[str, int]]:
        in_degree = dict(self._in_degree)
        depths: dict[str, int] = {}
        # Deterministic priority queue: higher task priority first, then original plan index.
        heap: list[tuple[int, int, str]] = []

        for task_id, degree in in_degree.items():
            if degree == 0:
                task = self._tasks_by_id[task_id]
                depths[task_id] = 1
                heapq.heappush(heap, (-task.priority, self._order_index[task_id], task_id))

        order: list[str] = []
        while heap:
            _, _, current_id = heapq.heappop(heap)
            order.append(current_id)
            current_depth = depths[current_id]

            for dependent_id in self._dependents.get(current_id, ()):
                depths[dependent_id] = max(depths.get(dependent_id, 1), current_depth + 1)
                in_degree[dependent_id] -= 1
                if in_degree[dependent_id] == 0:
                    dep_task = self._tasks_by_id[dependent_id]
                    heapq.heappush(
                        heap,
                        (-dep_task.priority, self._order_index[dependent_id], dependent_id),
                    )

        if len(order) != len(self._tasks_by_id):
            cyclic_ids = [
                task_id for task_id, deg in in_degree.items() if deg > 0
            ]
            raise PlanCycleError(cyclic_ids)

        return order, depths

    def topological_order(self) -> list[str]:
        """Return deterministic topological execution order of task IDs."""
        return list(self._topo_order)

    def max_depth(self) -> int:
        """Return maximum dependency chain depth (1 for all-independent plans)."""
        return max(self._depths.values()) if self._depths else 0

    def task_depth(self, task_id: str) -> int:
        """Return dependency depth for a specific task_id."""
        return self._depths[task_id]

    def independent_tasks(self) -> list[str]:
        """Return task IDs with zero prerequisites."""
        return [
            task_id
            for task_id in self._topo_order
            if len(self._dependencies[task_id]) == 0
        ]

    def dependencies_of(self, task_id: str) -> tuple[str, ...]:
        """Return direct prerequisite task IDs for task_id."""
        return self._dependencies[task_id]

    def dependents_of(self, task_id: str) -> list[str]:
        """Return direct downstream task IDs depending on task_id."""
        return list(self._dependents.get(task_id, ()))

    def ready_tasks(
        self,
        *,
        succeeded_ids: set[str],
        excluded_ids: set[str],
    ) -> list[str]:
        """Return task IDs whose dependencies all succeeded and are not yet excluded."""
        ready: list[str] = []
        for task_id in self._topo_order:
            if task_id in excluded_ids:
                continue
            deps = self._dependencies[task_id]
            if all(dep in succeeded_ids for dep in deps):
                ready.append(task_id)
        return ready

    def blocked_tasks(
        self,
        *,
        failed_or_blocked_ids: set[str],
        candidate_ids: set[str],
    ) -> list[str]:
        """Return pending task IDs blocked because >=1 prerequisite did not succeed."""
        blocked: list[str] = []
        for task_id in self._topo_order:
            if task_id not in candidate_ids:
                continue
            deps = self._dependencies[task_id]
            if any(dep in failed_or_blocked_ids for dep in deps):
                blocked.append(task_id)
        return blocked
