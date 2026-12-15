"""Walks an evaluated OpenUI tree and draws it with Blender's layout calls.

Blender panels are immediate mode: ``Panel.draw()`` builds the whole UI again on every redraw.
OpenUI renders the whole program again on every streamed chunk. The two fit: each redraw draws the
latest partial program, so nothing has to be diffed and no widget can go stale.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any

from .. import engine
from .context import DrawContext

Draw = Callable[[DrawContext, dict[str, Any]], None]

REGISTRY: dict[str, Draw] = {}


def component(*names: str) -> Callable[[Draw], Draw]:
    """Register a draw function for one or more component names."""

    def decorate(fn: Draw) -> Draw:
        for name in names:
            REGISTRY[name] = fn
        return fn

    return decorate


def draw_value(ctx: DrawContext, value: Any) -> None:
    """Draw a prop value: an element, a list of them, or plain text."""
    if value is None:
        return
    if engine.is_element(value):
        draw_node(ctx, value)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            draw_value(ctx.at(key=index), item)
    elif isinstance(value, dict):
        # A query or a mutation listed among the widgets has nothing to show: its values are read by the others.
        if not {"status", "rows"} & value.keys():
            ctx.label(value)
    else:
        ctx.label(value)


def draw_children(ctx: DrawContext, children: Any) -> None:
    if isinstance(children, list | tuple):
        for index, child in enumerate(children):
            draw_value(ctx.at(key=index), child)
    else:
        draw_value(ctx, children)


def node_key(node: dict[str, Any], fallback: str) -> str:
    return str(node.get("statementId") or node.get("componentId") or fallback)


def draw_node(ctx: DrawContext, node: dict[str, Any]) -> None:
    type_name = node.get("typeName", "")
    fn = REGISTRY.get(type_name)
    sub = ctx.at(key=node_key(node, type_name))
    sub.component_type = type_name.lower()
    if fn is None:
        row = sub.layout.row()
        row.active = False
        row.label(text=f"{type_name}", icon="QUESTION")
        return
    try:
        fn(sub, node.get("props") or {})
    except Exception as error:  # noqa: BLE001 - one broken component must not take the panel down
        sub.answer.report_render_error(sub.key, type_name, error, traceback.format_exc(limit=4))
        if not sub.streaming:
            row = sub.layout.row()
            row.alert = True
            row.label(text=f"{type_name}: {error}", icon="ERROR")


def coverage() -> list[str]:
    return sorted(REGISTRY)
