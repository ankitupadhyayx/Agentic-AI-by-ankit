"""Abstract BaseTool interface enforcing typed input/output validation and timeouts."""

from abc import ABC, abstractmethod
import asyncio
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from app.tools.exceptions import (
    ToolError,
    ToolExecutionError,
    ToolInputValidationError,
    ToolOutputValidationError,
    ToolTimeoutError,
)
from app.tools.schemas import ToolCapabilityMetadata

InT = TypeVar("InT", bound=BaseModel)
OutT = TypeVar("OutT", bound=BaseModel)


class BaseTool(ABC, Generic[InT, OutT]):
    """Abstract base class for all allowlisted ResearchPilot tools."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique exact tool identifier."""

    @property
    @abstractmethod
    def description(self) -> str:
        """Safe purpose description exposed to the planner."""

    @property
    @abstractmethod
    def input_description(self) -> str:
        """Human-readable summary of expected input parameters."""

    @property
    @abstractmethod
    def output_description(self) -> str:
        """Human-readable summary of produced output."""

    @property
    @abstractmethod
    def input_schema(self) -> type[InT]:
        """Pydantic input validation model."""

    @property
    @abstractmethod
    def output_schema(self) -> type[OutT]:
        """Pydantic output validation model."""

    @property
    def timeout_seconds(self) -> float:
        """Default per-call timeout enforced around _execute."""
        return 10.0

    @property
    def enabled(self) -> bool:
        """Whether the tool is currently available for execution."""
        return True

    def validate_input(self, raw_input: dict[str, Any] | InT) -> InT:
        """Validate tool input dictionary or model against input_schema."""
        try:
            if isinstance(raw_input, self.input_schema):
                return raw_input
            return self.input_schema.model_validate(raw_input)
        except ValidationError as exc:
            raise ToolInputValidationError(
                self.name,
                f"Invalid input for tool '{self.name}'.",
            ) from exc

    def validate_output(self, raw_output: Any) -> OutT:
        """Validate tool output against output_schema."""
        try:
            if isinstance(raw_output, self.output_schema):
                return raw_output
            return self.output_schema.model_validate(raw_output)
        except ValidationError as exc:
            raise ToolOutputValidationError(
                self.name,
                f"Tool '{self.name}' returned invalid structured output.",
            ) from exc

    @abstractmethod
    async def _execute(self, parsed_input: InT) -> OutT:
        """Concrete asynchronous tool implementation."""

    async def execute(
        self,
        raw_input: dict[str, Any] | InT,
        *,
        timeout_override: float | None = None,
    ) -> OutT:
        """Validate inputs, enforce execution timeout, run tool, and validate outputs."""
        parsed_input = self.validate_input(raw_input)
        effective_timeout = (
            min(timeout_override, self.timeout_seconds)
            if timeout_override is not None
            else self.timeout_seconds
        )
        try:
            raw_output = await asyncio.wait_for(
                self._execute(parsed_input),
                timeout=effective_timeout,
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise ToolTimeoutError(self.name, effective_timeout) from exc
        except ToolError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise ToolExecutionError(
                self.name,
                f"Tool '{self.name}' failed during execution.",
                retryable=False,
            ) from exc

        return self.validate_output(raw_output)

    def get_capability_metadata(self) -> ToolCapabilityMetadata:
        """Return safe planner-facing capability summary without internal details."""
        return ToolCapabilityMetadata(
            name=self.name,
            purpose=self.description,
            input_description=self.input_description,
            output_description=self.output_description,
            enabled=self.enabled,
            timeout_seconds=self.timeout_seconds,
        )
