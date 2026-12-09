"""Data display: TagBlock, Tag, Icon, EntityList, ListBlock, ListItem."""

from __future__ import annotations

from typing import Any

from .. import icons, images, text
from ..context import DrawContext
from ..draw import component
from . import common


@component("Tag")
def tag(ctx: DrawContext, p: dict[str, Any]) -> None:
    icon_props = common.props(p.get("icon"))
    name = icons.icon(icon_props.get("name"), icon_props.get("category")) if icon_props else "NONE"
    variant = p.get("variant") or "neutral"
    row = ctx.layout.row(align=True)
    row.alignment = "LEFT"
    common.scale(row, p.get("size"))
    row.alert = variant == "danger"
    row.label(text=str(p.get("text", "")), icon=name if name != "NONE" else icons.variant_icon(variant))


@component("TagBlock")
def tag_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    grid = ctx.layout.grid_flow(row_major=True, columns=0, even_columns=False, align=True)
    common.scale(grid, p.get("size"))
    for value in p.get("tags") or []:
        grid.box().label(text=text.format_value(value), icon="TAG")


@component("Icon")
def icon(ctx: DrawContext, p: dict[str, Any]) -> None:
    ctx.layout.label(text="", icon=icons.icon(p.get("name"), p.get("category"), default="DOT"))


def _entity_row(layout: Any, row: dict[str, Any], strong: bool = False) -> None:
    line = layout.row()
    if strong:
        line.scale_y = 1.1
    split = line.split(factor=0.62)
    split.label(text=text.format_value(row.get("left")))
    right = split.row()
    right.alignment = "RIGHT"
    right.label(text=text.format_value(row.get("right")))


@component("EntityList")
def entity_list(ctx: DrawContext, p: dict[str, Any]) -> None:
    box = ctx.layout.box() if p.get("size") != "small" else ctx.layout.column()
    col = box.column(align=True)
    header = p.get("header")
    if isinstance(header, dict):
        head = col.column()
        head.active = False
        _entity_row(head, header)
        col.separator(factor=0.3)
    for row in p.get("rows") or []:
        if isinstance(row, dict):
            _entity_row(col, row)
    footer = p.get("footer")
    if isinstance(footer, dict):
        col.separator(factor=0.3)
        _entity_row(col, footer, strong=True)


@component("ListBlock")
def list_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    col = ctx.layout.column(align=p.get("size") == "small")
    for index, item in enumerate(p.get("items") or []):
        if not common.is_type(item, "ListItem"):
            continue
        _list_item(ctx.at(layout=col, key=index), common.props(item), index, p.get("variant"))


@component("ListItem")
def list_item(ctx: DrawContext, p: dict[str, Any]) -> None:
    _list_item(ctx, p, None, None)


def _list_item(ctx: DrawContext, p: dict[str, Any], index: int | None, variant: Any) -> None:
    box = ctx.layout.box()
    row = box.row()
    image = p.get("image") if isinstance(p.get("image"), dict) else None
    if variant == "image" and image:
        icon_value = images.icon_for(image.get("src"))
        if icon_value is not None:
            row.template_icon(icon_value=icon_value, scale=2.0)
    body = row.column(align=True)
    prefix = f"{index + 1}.  " if variant == "number" and index is not None else ""
    body.label(text=f"{prefix}{p.get('title', '')}")
    if p.get("subtitle"):
        ctx.at(layout=body).label(p["subtitle"], dim=True)
    if p.get("action") is not None:
        side = row.row()
        side.alignment = "RIGHT"
        ctx.at(layout=side).button(
            side, str(p.get("actionLabel") or "Open"), p["action"], label_for_event=str(p.get("title") or "")
        )
