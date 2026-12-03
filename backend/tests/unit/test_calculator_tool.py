"""Comprehensive unit and AST security tests for CalculatorTool."""

import math

import pytest

from app.tools.calculator import CalculatorTool
from app.tools.exceptions import ToolInputValidationError


@pytest.fixture
def calc() -> CalculatorTool:
    return CalculatorTool(
        max_expression_length=128,
        max_exponent=100.0,
        max_magnitude=1e12,
        max_ast_nodes=64,
        max_depth=16,
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2 + 3", 5.0),
        ("10 - 4.5", 5.5),
        ("6 * 7", 42.0),
        ("15 / 4", 3.75),
        ("(2 + 3) * (4 - 1)", 15.0),
        ("-5 + +2", -3.0),
        ("2 ** 10", 1024.0),
        ("3.5 * 2.0 + 1.25", 8.25),
        ("pi * 2", math.pi * 2),
        ("e + tau", math.e + math.tau),
    ],
)
async def test_valid_arithmetic_expressions(
    calc: CalculatorTool, expression: str, expected: float
) -> None:
    out = await calc.execute({"expression": expression})
    assert out.success is True
    assert out.tool_name == "calculator"
    assert out.expression == expression
    assert out.result == pytest.approx(expected)
    assert out.duration_ms >= 0.0


@pytest.mark.parametrize(
    "malicious_or_invalid",
    [
        "1 / 0",
        "10 / (5 - 5)",
        "abs(-5)",
        "eval('1 + 1')",
        "exec('import os')",
        "__import__('os').system('ls')",
        "open('/etc/passwd')",
        "(1).__class__.__base__",
        "[x for x in [1, 2, 3]]",
        "[1, 2, 3][0]",
        "lambda x: x + 1",
        "x + 2",
        "os + 1",
        "nan",
        "inf",
        "True + 1",
        "1 ^ 2",
        "1 << 2",
        "5 // 2",
        "5 % 2",
        "2 ** 101",
        "9 ** 99",
        "(-1) ** 0.5",
        "0 ** -1",
        "1e13",
        "1 + " * 45 + "1",
        "1 + (" * 20 + "1" + ")" * 20,
    ],
)
async def test_rejects_unsafe_and_invalid_expressions(
    calc: CalculatorTool, malicious_or_invalid: str
) -> None:
    with pytest.raises(ToolInputValidationError):
        await calc.execute({"expression": malicious_or_invalid})
