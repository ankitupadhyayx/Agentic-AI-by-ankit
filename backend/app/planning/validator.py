"""Deterministic PlanValidator enforcing schema, tool allowlist, DAG, and budget limits."""

from pydantic import BaseModel, Field

from app.planning.dependency_graph import TaskDependencyGraph
from app.planning.exceptions import PlanValidationError
from app.planning.schemas import ResearchPlan, TaskStatus, TaskType
from app.tools.exceptions import ToolError
from app.tools.registry import ToolRegistry


class PlanValidationLimits(BaseModel):
    """Deterministic Python-enforced planning limits (never overridden by Gemini)."""

    max_tasks_per_plan: int = Field(default=10, ge=1)
    max_dependency_depth: int = Field(default=6, ge=1)
    max_task_timeout_seconds: float = Field(default=60.0, gt=0.0)
    max_task_retries: int = Field(default=1, ge=0)
    max_total_tool_calls: int = Field(default=15, ge=1)
    max_total_estimated_seconds: float = Field(default=300.0, gt=0.0)


class PlanValidator:
    """Independently validates LLM-proposed plans before orchestration accepts them."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        limits: PlanValidationLimits | None = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._limits = limits or PlanValidationLimits()

    def validate(self, plan: ResearchPlan) -> TaskDependencyGraph:
        """Validate structure, tools, parameters, DAG acyclicity, and budgets."""
        violations: list[str] = []

        if not plan.tasks:
            raise PlanValidationError("Research plan cannot be empty.")

        if len(plan.tasks) > self._limits.max_tasks_per_plan:
            violations.append(
                f"Plan contains {len(plan.tasks)} tasks, exceeding maximum of "
                f"{self._limits.max_tasks_per_plan}."
            )

        if plan.estimated_task_count != len(plan.tasks):
            violations.append(
                "estimated_task_count does not match actual number of tasks in plan."
            )

        total_timeout_budget = 0.0
        tool_task_count = 0

        for task in plan.tasks:
            if task.status != TaskStatus.PENDING:
                violations.append(
                    f"Task '{task.task_id}' must start in PENDING status, got {task.status.value}."
                )

            if task.timeout_seconds > self._limits.max_task_timeout_seconds:
                violations.append(
                    f"Task '{task.task_id}' timeout {task.timeout_seconds}s exceeds maximum "
                    f"{self._limits.max_task_timeout_seconds}s."
                )

            if task.max_retries > self._limits.max_task_retries:
                violations.append(
                    f"Task '{task.task_id}' max_retries {task.max_retries} exceeds maximum "
                    f"{self._limits.max_task_retries}."
                )

            total_timeout_budget += task.timeout_seconds

            if task.task_type == TaskType.CALCULATION and task.assigned_tool != "calculator":
                violations.append(
                    f"Calculation task '{task.task_id}' must assign the 'calculator' tool."
                )

            if task.task_type == TaskType.WEB_SEARCH and task.assigned_tool != "web_search":
                violations.append(
                    f"Web search task '{task.task_id}' must assign the 'web_search' tool."
                )

            if (
                task.task_type == TaskType.CONTENT_EXTRACTION
                and task.assigned_tool != "content_extract"
            ):
                violations.append(
                    f"Content extraction task '{task.task_id}' must assign the 'content_extract' tool."
                )

            if task.assigned_tool is not None:
                tool_task_count += 1
                try:
                    tool = self._tool_registry.get(task.assigned_tool)
                    tool.validate_input(task.input_parameters)
                except ToolError as exc:
                    violations.append(
                        f"Task '{task.task_id}' tool/input error: {exc.message}"
                    )

        if total_timeout_budget > self._limits.max_total_estimated_seconds:
            violations.append(
                f"Total estimated task timeout budget ({total_timeout_budget}s) exceeds "
                f"maximum allowed ({self._limits.max_total_estimated_seconds}s)."
            )

        if tool_task_count > self._limits.max_total_tool_calls:
            violations.append(
                f"Plan schedules {tool_task_count} tool calls, exceeding maximum "
                f"budget ({self._limits.max_total_tool_calls})."
            )

        if violations:
            raise PlanValidationError(
                "Research plan failed policy validation.",
                violations=violations,
            )

        graph = TaskDependencyGraph(plan.tasks)
        depth = graph.max_depth()
        if depth > self._limits.max_dependency_depth:
            raise PlanValidationError(
                f"Plan dependency depth ({depth}) exceeds maximum allowed ({self._limits.max_dependency_depth}).",
                violations=[f"Dependency depth {depth} > {self._limits.max_dependency_depth}."],
            )

        return graph
