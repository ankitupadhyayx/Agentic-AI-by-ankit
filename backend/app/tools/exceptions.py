"""Typed tool exceptions separating validation, configuration, and transient failures."""

from app.core.exceptions import AppError


class ToolError(AppError):
    """Base exception for registered tool registration and execution failures."""

    def __init__(
        self,
        message: str,
        *,
        tool_name: str,
        code: str = "TOOL_ERROR",
        status_code: int = 500,
        retryable: bool = False,
        details: dict | None = None,
    ) -> None:
        merged_details = {"tool_name": tool_name, "retryable": retryable}
        if details:
            merged_details.update(details)
        super().__init__(
            code=code,
            message=message,
            status_code=status_code,
            details=merged_details,
        )
        self.tool_name = tool_name
        self.retryable = retryable


class ToolNotFoundError(ToolError):
    """Raised when a requested tool is not in the allowlisted registry."""

    def __init__(self, tool_name: str) -> None:
        super().__init__(
            f"Tool '{tool_name}' is not registered.",
            tool_name=tool_name,
            code="TOOL_NOT_FOUND",
            status_code=404,
            retryable=False,
        )


class ToolDisabledError(ToolError):
    """Raised when attempting to access or execute a disabled tool."""

    def __init__(self, tool_name: str) -> None:
        super().__init__(
            f"Tool '{tool_name}' is currently disabled.",
            tool_name=tool_name,
            code="TOOL_DISABLED",
            status_code=403,
            retryable=False,
        )


class ToolDuplicateRegistrationError(ToolError):
    """Raised when registering a tool whose name is already claimed."""

    def __init__(self, tool_name: str) -> None:
        super().__init__(
            f"Tool '{tool_name}' is already registered.",
            tool_name=tool_name,
            code="TOOL_DUPLICATE_REGISTRATION",
            status_code=500,
            retryable=False,
        )


class ToolInputValidationError(ToolError):
    """Raised when tool input fails schema or safety validation (non-retryable)."""

    def __init__(self, tool_name: str, message: str, *, details: dict | None = None) -> None:
        super().__init__(
            message,
            tool_name=tool_name,
            code="TOOL_INPUT_VALIDATION_ERROR",
            status_code=422,
            retryable=False,
            details=details,
        )


class ToolOutputValidationError(ToolError):
    """Raised when tool execution produces malformed output (non-retryable)."""

    def __init__(self, tool_name: str, message: str) -> None:
        super().__init__(
            message,
            tool_name=tool_name,
            code="TOOL_OUTPUT_VALIDATION_ERROR",
            status_code=502,
            retryable=False,
        )


class ToolTimeoutError(ToolError):
    """Raised when a tool call exceeds its configured timeout (retryable)."""

    def __init__(self, tool_name: str, timeout_seconds: float) -> None:
        super().__init__(
            f"Tool '{tool_name}' timed out after {timeout_seconds}s.",
            tool_name=tool_name,
            code="TOOL_TIMEOUT",
            status_code=504,
            retryable=True,
            details={"timeout_seconds": timeout_seconds},
        )


class ToolExecutionError(ToolError):
    """Raised when tool execution encounters an operational error."""

    def __init__(
        self,
        tool_name: str,
        message: str,
        *,
        retryable: bool = False,
        code: str = "TOOL_EXECUTION_ERROR",
    ) -> None:
        super().__init__(
            message,
            tool_name=tool_name,
            code=code,
            status_code=500,
            retryable=retryable,
        )
