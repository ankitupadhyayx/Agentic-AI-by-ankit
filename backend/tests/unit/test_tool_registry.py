"""Unit tests for BaseTool and allowlisted ToolRegistry."""

import asyncio

from pydantic import BaseModel
import pytest

from app.tools.base import BaseTool
from app.tools.calculator import CalculatorTool
from app.tools.exceptions import (
    ToolDisabledError,
    ToolDuplicateRegistrationError,
    ToolExecutionError,
    ToolInputValidationError,
    ToolNotFoundError,
    ToolOutputValidationError,
    ToolTimeoutError,
)
from app.tools.registry import ToolRegistry


class DummyIn(BaseModel):
    value: int


class DummyOut(BaseModel):
    doubled: int


class SlowDummyTool(BaseTool[DummyIn, DummyOut]):
    def __init__(self, *, delay: float = 0.0, enabled: bool = True, bad_output: bool = False, fail: bool = False) -> None:
        self._delay = delay
        self._enabled = enabled
        self._bad_output = bad_output
        self._fail = fail

    @property
    def name(self) -> str:
        return "slow_dummy"

    @property
    def description(self) -> str:
        return "Test tool."

    @property
    def input_description(self) -> str:
        return '{"value": int}'

    @property
    def output_description(self) -> str:
        return '{"doubled": int}'

    @property
    def input_schema(self) -> type[DummyIn]:
        return DummyIn

    @property
    def output_schema(self) -> type[DummyOut]:
        return DummyOut

    @property
    def timeout_seconds(self) -> float:
        return 0.05

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def _execute(self, parsed_input: DummyIn) -> DummyOut:
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        if self._fail:
            raise RuntimeError("unexpected failure")
        if self._bad_output:
            return {"wrong_field": "bad"}  # type: ignore[return-value]
        return DummyOut(doubled=parsed_input.value * 2)


async def test_registry_registration_capabilities_and_execution() -> None:
    registry = ToolRegistry()
    registry.register(CalculatorTool())
    registry.register(SlowDummyTool(enabled=False))

    caps = registry.list_capabilities()
    assert [c.name for c in caps] == ["calculator"]

    result = await registry.execute_tool("calculator", {"expression": "4 * 5"})
    assert result.result == 20.0  # type: ignore[attr-defined]


def test_duplicate_and_unknown_and_disabled_tool_errors() -> None:
    registry = ToolRegistry()
    registry.register(CalculatorTool())

    with pytest.raises(ToolDuplicateRegistrationError):
        registry.register(CalculatorTool())

    with pytest.raises(ToolNotFoundError):
        registry.get("shell_exec")

    registry.register(SlowDummyTool(enabled=False))
    with pytest.raises(ToolDisabledError):
        registry.get("slow_dummy")


async def test_tool_input_output_timeout_and_exception_validation() -> None:
    registry = ToolRegistry()
    registry.register(SlowDummyTool(delay=0.2))
    with pytest.raises(ToolTimeoutError) as timeout_exc:
        await registry.execute_tool("slow_dummy", {"value": 3})
    assert timeout_exc.value.retryable is True

    bad_out_tool = SlowDummyTool(bad_output=True)
    with pytest.raises(ToolOutputValidationError):
        await bad_out_tool.execute({"value": 3})

    failing_tool = SlowDummyTool(fail=True)
    with pytest.raises(ToolExecutionError):
        await failing_tool.execute({"value": 3})

    with pytest.raises(ToolInputValidationError):
        await failing_tool.execute({"value": "not-an-int"})
