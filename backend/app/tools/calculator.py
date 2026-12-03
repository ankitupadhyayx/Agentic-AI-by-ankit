"""Safe AST-based deterministic mathematical evaluator (never uses eval or exec)."""

import ast
import math
import operator
import time
from typing import Callable

from app.tools.base import BaseTool
from app.tools.exceptions import ToolInputValidationError
from app.tools.schemas import CalculatorInput, CalculatorOutput

_BINARY_OPERATORS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_UNARY_OPERATORS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


class CalculatorTool(BaseTool[CalculatorInput, CalculatorOutput]):
    """Evaluates bounded mathematical expressions strictly via Python AST inspection."""

    def __init__(
        self,
        *,
        max_expression_length: int = 256,
        max_exponent: float = 1000.0,
        max_magnitude: float = 1e15,
        max_ast_nodes: int = 128,
        max_depth: int = 32,
        timeout_seconds: float = 5.0,
        enabled: bool = True,
    ) -> None:
        self._max_expression_length = max_expression_length
        self._max_exponent = max_exponent
        self._max_magnitude = max_magnitude
        self._max_ast_nodes = max_ast_nodes
        self._max_depth = max_depth
        self._timeout_seconds = timeout_seconds
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "calculator"

    @property
    def description(self) -> str:
        return (
            "Evaluate bounded mathematical expressions (+, -, *, /, **, parentheses, "
            "and constants pi, e, tau)."
        )

    @property
    def input_description(self) -> str:
        return '{"expression": "mathematical expression string, e.g. (12.5 * 4) + 2**3"}'

    @property
    def output_description(self) -> str:
        return "JSON containing expression, numeric result, success flag, and duration_ms."

    @property
    def input_schema(self) -> type[CalculatorInput]:
        return CalculatorInput

    @property
    def output_schema(self) -> type[CalculatorOutput]:
        return CalculatorOutput

    @property
    def timeout_seconds(self) -> float:
        return self._timeout_seconds

    @property
    def enabled(self) -> bool:
        return self._enabled

    def validate_input(self, raw_input: dict | CalculatorInput) -> CalculatorInput:
        parsed = super().validate_input(raw_input)
        expr = parsed.expression.strip()
        if not expr:
            raise ToolInputValidationError(self.name, "Mathematical expression cannot be empty.")
        if len(expr) > self._max_expression_length:
            raise ToolInputValidationError(
                self.name,
                f"Expression exceeds maximum length of {self._max_expression_length} characters.",
            )
        # Validate AST upfront so invalid or malicious expressions fail PlanValidator too.
        self._evaluate_ast(expr)
        return CalculatorInput(expression=expr)

    async def _execute(self, parsed_input: CalculatorInput) -> CalculatorOutput:
        start = time.perf_counter()
        numeric_result = self._evaluate_ast(parsed_input.expression)
        duration_ms = round((time.perf_counter() - start) * 1000, 4)
        return CalculatorOutput(
            expression=parsed_input.expression,
            result=numeric_result,
            success=True,
            duration_ms=duration_ms,
            tool_name=self.name,
        )

    def _evaluate_ast(self, expression: str) -> float:
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ToolInputValidationError(
                self.name,
                "Invalid mathematical expression syntax.",
            ) from exc

        node_count = sum(1 for _ in ast.walk(tree))
        if node_count > self._max_ast_nodes:
            raise ToolInputValidationError(
                self.name,
                f"Expression exceeds maximum AST complexity ({self._max_ast_nodes} nodes).",
            )

        value = self._eval_node(tree.body, depth=0)
        return self._validate_numeric(value)

    def _eval_node(self, node: ast.AST, *, depth: int) -> float:
        if depth > self._max_depth:
            raise ToolInputValidationError(
                self.name,
                f"Expression nesting exceeds maximum depth ({self._max_depth}).",
            )

        if isinstance(node, ast.Constant):
            # Reject booleans because bool is a subclass of int in Python.
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ToolInputValidationError(
                    self.name,
                    "Only numeric constants are permitted in expressions.",
                )
            return self._validate_numeric(float(node.value))

        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load) or node.id not in _SAFE_CONSTANTS:
                raise ToolInputValidationError(
                    self.name,
                    f"Identifier '{node.id}' is not permitted.",
                )
            return _SAFE_CONSTANTS[node.id]

        if isinstance(node, ast.UnaryOp):
            unary_fn = _UNARY_OPERATORS.get(type(node.op))
            if unary_fn is None:
                raise ToolInputValidationError(
                    self.name,
                    f"Unary operator '{type(node.op).__name__}' is not supported.",
                )
            operand = self._eval_node(node.operand, depth=depth + 1)
            return self._validate_numeric(unary_fn(operand))

        if isinstance(node, ast.BinOp):
            left = self._eval_node(node.left, depth=depth + 1)
            right = self._eval_node(node.right, depth=depth + 1)
            if isinstance(node.op, ast.Pow):
                return self._safe_pow(left, right)

            bin_fn = _BINARY_OPERATORS.get(type(node.op))
            if bin_fn is None:
                raise ToolInputValidationError(
                    self.name,
                    f"Operator '{type(node.op).__name__}' is not supported.",
                )
            try:
                result = bin_fn(left, right)
            except ZeroDivisionError as exc:
                raise ToolInputValidationError(
                    self.name,
                    "Division by zero is not permitted.",
                ) from exc
            except OverflowError as exc:
                raise ToolInputValidationError(
                    self.name,
                    "Arithmetic result overflowed numeric bounds.",
                ) from exc
            return self._validate_numeric(result)

        # Explicitly reject ast.Call, ast.Attribute, ast.Subscript, ast.Lambda,
        # comprehensions, assignments, imports, and all other AST constructs.
        raise ToolInputValidationError(
            self.name,
            f"Unsupported syntax construct '{type(node).__name__}' in expression.",
        )

    def _safe_pow(self, base: float, exponent: float) -> float:
        if abs(exponent) > self._max_exponent:
            raise ToolInputValidationError(
                self.name,
                f"Exponent magnitude exceeds maximum bound ({self._max_exponent}).",
            )
        if base == 0.0 and exponent < 0.0:
            raise ToolInputValidationError(self.name, "Zero cannot be raised to a negative power.")
        if base < 0.0 and not exponent.is_integer():
            raise ToolInputValidationError(
                self.name,
                "Negative bases with fractional exponents are not permitted.",
            )
        # Pre-check magnitude before calling pow() to prevent CPU/memory exhaustion.
        if abs(base) > 1.0 and exponent > 0.0:
            estimated_log10 = exponent * math.log10(abs(base))
            if estimated_log10 > math.log10(self._max_magnitude):
                raise ToolInputValidationError(
                    self.name,
                    "Exponentiation result would exceed maximum allowed magnitude.",
                )
        try:
            result = math.pow(base, exponent)
        except (OverflowError, ValueError) as exc:
            raise ToolInputValidationError(
                self.name,
                "Exponentiation exceeded numeric bounds.",
            ) from exc
        return self._validate_numeric(result)

    def _validate_numeric(self, value: float) -> float:
        if isinstance(value, complex) or math.isnan(value) or math.isinf(value):
            raise ToolInputValidationError(
                self.name,
                "Non-finite or complex numbers (NaN, Infinity) are not permitted.",
            )
        if abs(value) > self._max_magnitude:
            raise ToolInputValidationError(
                self.name,
                f"Numeric magnitude exceeds maximum bound ({self._max_magnitude}).",
            )
        return float(value)
