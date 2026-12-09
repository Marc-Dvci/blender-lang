"""Port of lang-core src/parser/__tests__/prompt.test.ts (self-hosted cases).

The cloud describe blocks exercise generateCloudConfig (parser/cloud-config.ts), which is out of
scope for this port, so only the self-hosted cases are ported.
"""

from __future__ import annotations

from openui_lang.parser.prompt import generate_system_prompt

CONFIG_MARKER = "]]>openui:config\n"

spec = {
    "root": "Card",
    "components": {"Card": {"signature": "Card(children: Component[])", "description": "Root"}},
}


def test_renders_local_prompt_from_library_spec():
    prompt = generate_system_prompt({"library": spec})
    assert "openui-lang" in prompt
    assert "Card(children: Component[])" in prompt
    assert not prompt.startswith(CONFIG_MARKER)


def test_without_tools_names_no_query_and_no_component_outside_spec():
    prompt = generate_system_prompt({"library": spec, "promptOptions": {"bindings": True}})
    assert "IMPORTANT @Each rule" in prompt
    assert "Query" not in prompt
    assert "Col(" not in prompt
