"""Port of lang-core src/runtime/renderer/__tests__/conformance.interactions.test.ts —
the interactions.json cases driven through the headless renderer runtime."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from conftest import (
    FIXTURES,
    deep_same,
    fixture_dirs,
    js_roundtrip,
    load_spec,
    make_fixture_library,
    read_fixture,
    run_async,
)

from openui_lang._js import UNDEFINED
from openui_lang.runtime.renderer.headless import HeadlessInputs, create_headless_renderer
from openui_lang.runtime.state_field import resolve_state_field

spec = load_spec()
library = make_fixture_library(spec, with_actions=True)


def _same(a: Any, b: Any) -> bool:
    # The interactions runner maps undefined to null before comparing.
    return deep_same(None if a is UNDEFINED else a, None if b is UNDEFINED else b)


def _handlers_of(view: Any, root: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Walk the evaluated tree as the reference test renderers do: Form names its subtree,
    Input and Button register handlers, any other component renders all its props."""
    clicks: dict[str, Any] = {}
    inputs: dict[str, Any] = {}

    def visit(value: Any, form_name: str | None) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item, form_name)
            return
        if not isinstance(value, dict) or value.get("type") != "element":
            return
        p = value["props"]
        sid = value.get("statementId")
        type_name = value["typeName"]
        if type_name == "Form":
            visit(p.get("children"), p.get("name"))
            return
        if type_name == "Input":
            field = resolve_state_field(
                p.get("name"),
                p.get("value"),
                view.store,
                view.evaluation_context,
                lambda field_name: view.get_field_value(form_name, field_name),
                lambda field_name, next_value: view.set_field_value(form_name, None, field_name, next_value),
            )

            def on_type(
                text: str, field: Any = field, p: dict[str, Any] = p, form_name: str | None = form_name
            ) -> Any:
                if field.is_reactive:
                    return field.set_value(text)
                return view.set_field_value(form_name, "input", p.get("name"), text)

            inputs[sid] = on_type
            return
        if type_name == "Button":

            def on_click(_text: str = "", p: dict[str, Any] = p, form_name: str | None = form_name) -> Any:
                return view.trigger_action(p.get("label"), form_name, p.get("action"))

            clicks[sid] = on_click
            return
        for v in p.values():
            visit(v, form_name)

    visit(root, None)
    return clicks, inputs


async def _run_interactions(program: str, data: dict[str, Any]) -> list[str]:
    steps = data["interactions"]
    expected = data["expected"]
    events: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []
    tools: dict[str, Any] = {}

    def set_tool(name: str, result: Any) -> None:
        async def call(args: dict[str, Any]) -> Any:
            tool_calls.append({"tool": name, "args": js_roundtrip(args)})
            return js_roundtrip(result)

        tools[name] = call

    # Tool steps before the first user step apply before the program mounts.
    i = 0
    while i < len(steps) and "tool" in steps[i]:
        set_tool(steps[i]["tool"], steps[i]["result"])
        i += 1

    renderer = create_headless_renderer({"on_action": lambda e: events.append(e)})

    async def settle() -> None:
        # A few loop turns, each followed by the re-render it scheduled.
        for _k in range(5):
            await asyncio.sleep(0)
            await renderer.settled()

    diffs: list[str] = []
    try:
        renderer.update(
            HeadlessInputs(response=program, is_streaming=False, library=library, tool_provider=tools)
        )
        await settle()
        while i < len(steps):
            s = steps[i]
            i += 1
            if "tool" in s:
                set_tool(s["tool"], s["result"])
                continue
            view = renderer.view()
            tree = renderer.tree()
            assert view is not None and tree is not None
            clicks, inputs = _handlers_of(view, tree.root)
            if "type" in s:
                sid, text = s["type"]
                handler = inputs.get(sid)
            else:
                sid, text = s["click"], ""
                handler = clicks.get(sid)
            if handler is None:
                diffs.append(f"step {i - 1}: nothing rendered for {sid}")
                break
            result = handler(text)
            if asyncio.iscoroutine(result):
                await result
            await settle()

        # Each expected event is compared on the keys it lists; null means absent or null.
        want = expected.get("events") or []
        events_ok = len(want) == len(events) and all(
            _same(v, events[k].get(key, UNDEFINED)) for k, w in enumerate(want) for key, v in w.items()
        )
        if not events_ok:
            diffs.append(f"events: expected {json.dumps(want)}, got {json.dumps(js_roundtrip(events))}")
        for key, v in (expected.get("state") or {}).items():
            got = renderer.view().store.get(key)  # type: ignore[union-attr]
            if not _same(v, got):
                diffs.append(f"state {key}: expected {json.dumps(v)}, got {json.dumps(js_roundtrip(got))}")
        # Consecutive identical calls count once.
        calls = [c for k, c in enumerate(tool_calls) if k == 0 or not _same(c, tool_calls[k - 1])]
        if expected.get("toolCalls") is not None and not _same(expected["toolCalls"], calls):
            diffs.append(f"toolCalls: expected {json.dumps(expected['toolCalls'])}, got {json.dumps(calls)}")
    finally:
        renderer.unmount()
    return diffs


def _cases() -> list[str]:
    return [
        f"{area}/{name}"
        for area in fixture_dirs()
        for name in fixture_dirs(area)
        if (FIXTURES / area / name / "interactions.json").exists()
    ]


def test_finds_interaction_cases() -> None:
    assert len(_cases()) > 0


@pytest.mark.parametrize("cid", _cases())
def test_interactions(cid: str) -> None:
    diffs = run_async(
        _run_interactions(read_fixture(cid, "input.oui"), json.loads(read_fixture(cid, "interactions.json")))
    )
    assert not diffs, cid + "#interactions\n  " + "\n  ".join(diffs)
