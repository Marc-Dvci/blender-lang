"""MCP result extraction. Port of lang-core src/runtime/mcp.ts (client is any call_tool object)."""

from __future__ import annotations

from typing import Any, Protocol

from .._js import UNDEFINED, is_nullish, js_string, json_parse, truthy


class McpToolError(Exception):
    """Thrown when an MCP tool call returns isError: true; keeps the raw error text."""

    def __init__(self, error_text: str) -> None:
        self.tool_error_text = error_text
        super().__init__(f"MCP tool error: {error_text or 'Unknown error'}")


class McpClientLike(Protocol):
    """Minimal MCP client shape: any object with call_tool(name, args)."""

    def call_tool(self, name: str, args: dict[str, Any]) -> Any: ...


def _texts(result: dict[str, Any]) -> list[Any]:
    """The ``text`` of each text part, as ``content?.filter(c => c.type === "text").map(c => c.text)``."""
    content = result.get("content")
    if not isinstance(content, list):
        return []
    return [c.get("text", UNDEFINED) for c in content if isinstance(c, dict) and c.get("type") == "text"]


def _join(parts: list[Any], separator: str) -> str:
    """Array.prototype.join: null and undefined become empty strings, anything else its JS String()."""
    return separator.join("" if is_nullish(p) else js_string(p) for p in parts)


def extract_tool_result(result: dict[str, Any]) -> Any:
    """Prefer structuredContent (JSON data), fall back to parsing text content."""
    if truthy(result.get("isError", UNDEFINED)):
        raise McpToolError(_join(_texts(result), "\n") or "Unknown error")

    structured = result.get("structuredContent")
    if structured is not None:
        return structured

    text_parts = _texts(result)
    if text_parts:
        text = _join(text_parts, "")
        try:
            return json_parse(text)
        except ValueError:
            return text
    return None
