"""Gemini-powered ResearchPlanner reusing Phase 2 LLMProvider and PlanValidator."""

import asyncio
from typing import Any

from app.llm.base import LLMProvider
from app.llm.exceptions import LLMProviderError, LLMResponseValidationError
from app.llm.schemas import StructuredGenerationRequest
from app.planning.dependency_graph import TaskDependencyGraph
from app.planning.exceptions import PlanningError, PlanValidationError
from app.planning.prompts import (
    PLANNING_PROMPT_VERSION,
    build_planning_system_prompt,
    wrap_untrusted_objective,
)
from app.planning.schemas import (
    LLMResearchPlanPayload,
    ResearchPlan,
    ResearchTask,
    TaskStatus,
)
from app.planning.validator import PlanValidationLimits, PlanValidator
from app.tools.registry import ToolRegistry


class PlannedExecutionArtifact:
    """Validated plan bundle returned by ResearchPlanner."""

    def __init__(
        self,
        *,
        plan: ResearchPlan,
        graph: TaskDependencyGraph,
        provider_name: str,
        model_name: str,
        latency_ms: float,
        planning_attempts: int,
        token_usage: dict[str, int | None],
    ) -> None:
        self.plan = plan
        self.graph = graph
        self.provider_name = provider_name
        self.model_name = model_name
        self.latency_ms = latency_ms
        self.planning_attempts = planning_attempts
        self.token_usage = token_usage


class ResearchPlanner:
    """Generates and validates structured ResearchPlans via the shared LLMProvider."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None,
        tool_registry: ToolRegistry,
        validator: PlanValidator,
        limits: PlanValidationLimits | None = None,
        max_planning_retries: int = 1,
        retry_backoff_seconds: float = 0.25,
        metrics: Any | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._tool_registry = tool_registry
        self._validator = validator
        self._limits = limits or PlanValidationLimits()
        self._metrics = metrics
        self._max_planning_retries = max_planning_retries
        self._retry_backoff_seconds = retry_backoff_seconds

    async def create_plan(self, objective: str) -> PlannedExecutionArtifact:
        """Ask the configured LLMProvider for a ResearchPlan and validate it strictly."""
        if self._llm_provider is None:
            raise PlanningError(
                "LLM provider is disabled or unconfigured; cannot generate a research plan.",
                code="PLANNER_LLM_UNAVAILABLE",
                status_code=503,
            )

        capabilities = self._tool_registry.list_capabilities(include_disabled=False)
        system_prompt = build_planning_system_prompt(
            capabilities,
            max_tasks=self._limits.max_tasks_per_plan,
            max_depth=self._limits.max_dependency_depth,
            max_task_timeout_seconds=self._limits.max_task_timeout_seconds,
            max_task_retries=self._limits.max_task_retries,
            max_total_tool_calls=self._limits.max_total_tool_calls,
            max_total_estimated_seconds=self._limits.max_total_estimated_seconds,
        )
        request = StructuredGenerationRequest(
            system_instruction=system_prompt,
            user_content=wrap_untrusted_objective(objective),
            temperature=0.0,
            max_output_tokens=2048,
        )

        last_transient_error: LLMProviderError | None = None
        for attempt in range(self._max_planning_retries + 1):
            try:
                llm_response = await self._llm_provider.generate_structured(
                    request,
                    LLMResearchPlanPayload,
                )
            except LLMProviderError as exc:
                if not exc.retryable or attempt >= self._max_planning_retries:
                    raise
                last_transient_error = exc
                if self._retry_backoff_seconds > 0:
                    await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))
                continue

            if self._metrics is not None and hasattr(self._metrics, "record_llm_call"):
                usage = llm_response.token_usage
                self._metrics.record_llm_call(
                    prompt_tokens=usage.prompt_tokens or 0,
                    completion_tokens=usage.completion_tokens or 0,
                    total_tokens=usage.total_tokens or 0,
                )

            plan = self._build_domain_plan(
                llm_response.parsed,
                original_objective=objective,
                provider=llm_response.provider,
                model=llm_response.model,
                latency_ms=llm_response.latency_ms,
                attempts=attempt + 1,
            )
            graph = self._validator.validate(plan)
            return PlannedExecutionArtifact(
                plan=plan,
                graph=graph,
                provider_name=llm_response.provider,
                model_name=llm_response.model,
                latency_ms=llm_response.latency_ms,
                planning_attempts=attempt + 1,
                token_usage=llm_response.token_usage.model_dump(),
            )

        assert last_transient_error is not None
        raise last_transient_error

    @staticmethod
    def _build_domain_plan(
        payload: LLMResearchPlanPayload,
        *,
        original_objective: str,
        provider: str,
        model: str,
        latency_ms: float,
        attempts: int,
    ) -> ResearchPlan:
        tasks: list[ResearchTask] = []
        for task_payload in payload.tasks:
            params: dict[str, Any] = {}
            for entry in task_payload.input_parameters:
                if entry.key in params:
                    raise PlanValidationError(
                        f"Task '{task_payload.task_id}' contains duplicate parameter '{entry.key}'."
                    )
                params[entry.key] = entry.value

            tasks.append(
                ResearchTask(
                    task_id=task_payload.task_id,
                    title=task_payload.title,
                    description=task_payload.description,
                    task_type=task_payload.task_type,
                    assigned_tool=task_payload.assigned_tool,
                    dependencies=list(task_payload.dependencies),
                    input_parameters=params,
                    expected_output=task_payload.expected_output,
                    priority=task_payload.priority,
                    timeout_seconds=task_payload.timeout_seconds,
                    max_retries=task_payload.max_retries,
                    status=TaskStatus.PENDING,
                )
            )

        return ResearchPlan(
            objective=original_objective,
            summary=payload.summary,
            tasks=tasks,
            execution_strategy=payload.execution_strategy,
            estimated_complexity=payload.estimated_complexity,
            estimated_task_count=len(tasks),
            planning_metadata={
                "provider": provider,
                "model": model,
                "latency_ms": latency_ms,
                "planning_attempts": attempts,
                "prompt_version": PLANNING_PROMPT_VERSION,
            },
        )
