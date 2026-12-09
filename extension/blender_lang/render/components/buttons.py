"""Buttons: Button, Buttons, IconButton."""

from __future__ import annotations

from typing import Any

from .. import icons
from ..context import DrawContext
from ..draw import component, draw_value
from . import common


def _button_row(ctx: DrawContext, p: dict[str, Any]) -> Any:
    row = ctx.layout.row()
    common.scale(row, p.get("size"))
    # Blender marks destructive operations in red.
    row.alert = p.get("type") == "destructive"
    return row


@component("Button")
def button(ctx: DrawContext, p: dict[str, Any]) -> None:
    variant = str(p.get("variant") or "primary")
    row = _button_row(ctx, p)
    ctx.button(
        row,
        str(p.get("label") or ""),
        p.get("action"),
        icon="TRASH" if p.get("type") == "destructive" else "NONE",
        variant=variant,
        emboss=variant != "tertiary",
    )


@component("Buttons")
def buttons(ctx: DrawContext, p: dict[str, Any]) -> None:
    layout = ctx.layout.column(align=False) if p.get("direction") == "column" else ctx.layout.row(align=False)
    for index, child in enumerate(p.get("buttons") or []):
        draw_value(ctx.at(layout=layout, key=index), child)


@component("IconButton")
def icon_button(ctx: DrawContext, p: dict[str, Any]) -> None:
    icon_props = common.props(p.get("icon"))
    row = _button_row(ctx, p)
    row.alignment = "LEFT"
    variant = str(p.get("variant") or "secondary")
    ctx.button(
        row,
        "",
        p.get("action"),
        icon=icons.icon(icon_props.get("name"), icon_props.get("category"), default="DOT"),
        variant=variant,
        emboss=variant != "tertiary",
        label_for_event=str(p.get("name") or ""),
    )
