"""Helpers shared by the component modules."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

import bpy

from ... import engine
from ..context import DrawContext

JUSTIFY = {
    "start": "LEFT",
    "center": "CENTER",
    "end": "RIGHT",
    "between": "EXPAND",
    "around": "EXPAND",
    "evenly": "EXPAND",
}
GAP_FACTOR = {"none": 0.0, "xs": 0.0, "s": 0.25, "m": 0.5, "l": 1.0, "xl": 1.5, "2xl": 2.0}
SIZE_SCALE = {
    "extra-small": 0.85,
    "xs": 0.85,
    "small": 1.0,
    "sm": 1.0,
    "medium": 1.2,
    "md": 1.2,
    "large": 1.5,
    "lg": 1.5,
}

HAS_LINE_SEPARATOR = "type" in {
    p.identifier for p in bpy.types.UILayout.bl_rna.functions["separator"].parameters
}


def bpy_context() -> bpy.types.Context:
    return bpy.context


def props(value: Any) -> dict[str, Any]:
    """The props of an element, or an empty dict for anything else."""
    return value.get("props") or {} if engine.is_element(value) else {}


def is_type(value: Any, *names: str) -> bool:
    return engine.is_element(value) and value.get("typeName") in names


def panel(ctx: DrawContext, suffix: str, default_closed: bool = False) -> tuple[Any, Any]:
    """A collapsible Blender sub-panel; its open state is kept by Blender per answer and key."""
    digest = hashlib.sha1(f"{ctx.key}/{suffix}".encode()).hexdigest()[:12]
    return ctx.layout.panel(f"blang_{ctx.answer.id}_{digest}", default_closed=default_closed)


def callback_button(
    ctx: DrawContext,
    layout: Any,
    name: str,
    fn: Callable[[], None],
    text: str,
    icon: str = "NONE",
    enabled: bool = True,
    depress: bool = False,
    emboss: bool = True,
) -> None:
    """A button that runs ``fn`` on the main thread (UI-only state changes)."""
    key = ctx.answer.register_callback(f"{ctx.key}:{name}", fn)
    row = layout.row(align=True)
    row.enabled = enabled
    op = row.operator("blender_lang.callback", text=text, icon=icon, depress=depress, emboss=emboss)
    op.answer_id = ctx.answer.id
    op.callback_key = key


def ui_button(
    ctx: DrawContext, layout: Any, name: str, value: Any, text: str, icon: str = "NONE", enabled: bool = True
) -> None:
    callback_button(
        ctx, layout, f"{name}={value}", lambda: ctx.set_ui_state(name, value), text, icon, enabled
    )


def state_button(
    ctx: DrawContext, layout: Any, state: engine.StateField, value: Any, text: str, icon: str = "NONE"
) -> None:
    callback_button(
        ctx, layout, f"set:{state.name}={value!r}", lambda: state.set(value), text, icon, emboss=False
    )


def items_of(value: Any, type_name: str) -> list[dict[str, Any]]:
    """The props of each element of ``type_name`` in a list."""
    return [props(v) for v in value or [] if is_type(v, type_name)]


def scale(layout: Any, size: Any) -> None:
    layout.scale_y = SIZE_SCALE.get(str(size or "medium"), 1.0)
