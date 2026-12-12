"""Tool provider normalization. Port of lang-core src/runtime/renderer/tools.ts."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from ..mcp import extract_tool_result
from ..tool_provider import ToolNotFoundError

# What an app passes: a dict of callables (sync or async), an MCP-like call_tool object, or None.
ToolProviderInput = Any


class _NormalizedToolProvider:
    """One stable adapter per message; each call reads the app's current provider."""

    def __init__(self, read: Callable[[], ToolProviderInput]) -> None:
        self._read = read

    async def call_mutation(self, tool_name: str, args: dict[str, Any]) -> Any:
        """Hosts can keep write operations out of the automatic query namespace."""
        return await self._invoke(tool_name, args, mutation=True)

    async def call_tool(self, tool_name: str, args: dict[str, Any]) -> Any:
        return await self._invoke(tool_name, args, mutation=False)

    async def _invoke(self, tool_name: str, args: dict[str, Any], *, mutation: bool) -> Any:
        input_value = self._read()
        if input_value is None:
            raise RuntimeError("[openui] toolProvider is null")
        call = getattr(input_value, "call_tool", None)
        if mutation and callable(call):
            call = getattr(input_value, "call_mutation", call)
        if callable(call):
            result = call(tool_name, args)
            if inspect.isawaitable(result):
                result = await result
            return extract_tool_result(result)
        if isinstance(input_value, dict):
            fn = input_value.get(tool_name)
            available = list(input_value.keys())
        else:
            # An object's methods are tools (TS reads them off the prototype).
            fn = getattr(input_value, tool_name, None)
            available = (
                [k for k in vars(input_value) if not k.startswith("_")]
                if hasattr(input_value, "__dict__")
                else []
            )
        if not callable(fn):
            raise ToolNotFoundError(tool_name, available)
        result = fn(args)
        if inspect.isawaitable(result):
            result = await result
        return result


def create_tool_provider(read: Callable[[], ToolProviderInput]) -> _NormalizedToolProvider:
    return _NormalizedToolProvider(read)
