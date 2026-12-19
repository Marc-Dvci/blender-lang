"""Tool names resolve exactly as written (spec sections 6.4 and 10: "MUST resolve tools case-sensitively")."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from openui_lang.runtime.renderer.tools import create_tool_provider
from openui_lang.runtime.tool_provider import ToolNotFoundError


def call(provider_input: Any, name: str) -> Any:
    return asyncio.run(create_tool_provider(lambda: provider_input).call_tool(name, {}))


def test_a_tool_is_found_only_under_its_exact_name() -> None:
    tools = {"loadTickets": lambda args: {"rows": [1]}}
    assert call(tools, "loadTickets") == {"rows": [1]}
    for wrong in ("loadtickets", "LoadTickets", "LOADTICKETS", "loadTickets "):
        with pytest.raises(ToolNotFoundError) as caught:
            call(tools, wrong)
        assert "loadTickets" in str(caught.value)  # the hint lists the tools that exist


def test_an_mcp_client_receives_the_name_as_written() -> None:
    class Client:
        def __init__(self) -> None:
            self.names: list[str] = []

        def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
            self.names.append(name)
            return {"structuredContent": {"ok": True}}

    client = Client()
    call(client, "Search_Docs")
    assert client.names == ["Search_Docs"]
