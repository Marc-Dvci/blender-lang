"""Buttons: Button, Buttons, IconButton."""

from __future__ import annotations

from typing import Any

from .. import icons, text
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


# Space a button spends around its label (padding and the gap to the next one), at scale 1.
_BUTTON_PADDING = 24


@component("Buttons")
def buttons(ctx: DrawContext, p: dict[str, Any]) -> None:
    children = p.get("buttons") or []
    # A row whose labels would be cut stacks instead, as Blender's own panels do.
    labels = " ".join(str(common.props(child).get("label") or "") for child in children)
    padding = _BUTTON_PADDING * max(0, len(children) - 1)
    as_row = p.get("direction") != "column" and text.fits(labels, ctx.width, extra=padding)
    layout = ctx.layout.row(align=False) if as_row else ctx.layout.column(align=False)
    for index, child in enumerate(children):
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
