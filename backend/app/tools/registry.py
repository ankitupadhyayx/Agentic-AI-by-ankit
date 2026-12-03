"""Allowlisted ToolRegistry validating registration, permissions, and IO schemas."""

from typing import Any

from pydantic import BaseModel

from app.tools.base import BaseTool
from app.tools.exceptions import (
    ToolDisabledError,
    ToolDuplicateRegistrationError,
    ToolNotFoundError,
)
from app.tools.schemas import ToolCapabilityMetadata


class ToolRegistry:
    """Explicit allowlisted registry of executable tools."""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool[Any, Any]] = {}

    def register(self, tool: BaseTool[Any, Any]) -> None:
        """Register a tool by exact name, preventing duplicate registrations."""
        if tool.name in self._tools:
            raise ToolDuplicateRegistrationError(tool.name)
        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool[Any, Any]:
        """Retrieve an enabled registered tool by exact name."""
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(name)
        if not tool.enabled:
            raise ToolDisabledError(name)
        return tool

    def has_enabled_tool(self, name: str) -> bool:
        """Return True iff name is registered and currently enabled."""
        tool = self._tools.get(name)
        return tool is not None and tool.enabled

    def list_capabilities(self, *, include_disabled: bool = False) -> list[ToolCapabilityMetadata]:
        """Return safe planner-facing capability metadata."""
        return [
            tool.get_capability_metadata()
            for tool in self._tools.values()
            if include_disabled or tool.enabled
        ]

    async def execute_tool(
        self,
        name: str,
        raw_input: dict[str, Any],
        *,
        timeout_override: float | None = None,
    ) -> BaseModel:
        """Validate permissions, execute tool, and return typed validated output."""
        tool = self.get(name)
        return await tool.execute(raw_input, timeout_override=timeout_override)
