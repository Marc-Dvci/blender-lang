"""Tool-not-found error. Port of lang-core src/runtime/toolProvider.ts."""

from __future__ import annotations


class ToolNotFoundError(Exception):
    """Thrown when a tool name is not found in a function-map tool provider."""

    def __init__(self, tool_name: str, available_tools: list[str] | None = None) -> None:
        self.tool_name = tool_name
        self.available_tools = available_tools or []
        joined = ", ".join(self.available_tools) or "(none)"
        super().__init__(f'[openui] No handler for tool "{tool_name}". Available: {joined}')
