"""MCP result extraction. Port of lang-core src/runtime/mcp.ts (client is any call_tool object)."""

from __future__ import annotations

from typing import Any, Protocol

from .._js import json_parse


class McpToolError(Exception):
    """Thrown when an MCP tool call returns isError: true; keeps the raw error text."""

    def __init__(self, error_text: str) -> None:
        self.tool_error_text = error_text
        super().__init__(f"MCP tool error: {error_text or 'Unknown error'}")


class McpClientLike(Protocol):
    """Minimal MCP client shape: any object with call_tool(name, args)."""

    def call_tool(self, name: str, args: dict[str, Any]) -> Any: ...


def extract_tool_result(result: dict[str, Any]) -> Any:
    """Prefer structuredContent (JSON data), fall back to parsing text content."""
    if result.get("isError"):
        error_text = "\n".join(
            c.get("text") or "" for c in (result.get("content") or []) if c.get("type") == "text"
        )
        raise McpToolError(error_text or "Unknown error")

    structured = result.get("structuredContent")
    if structured is not None:
        return structured

    text_parts = [c.get("text") or "" for c in (result.get("content") or []) if c.get("type") == "text"]
    if text_parts:
        text = "".join(text_parts)
        try:
            return json_parse(text)
        except ValueError:
            return text
    return None
