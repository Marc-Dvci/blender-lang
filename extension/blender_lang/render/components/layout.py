"""Layout components: Stack, Tabs, Accordion, Steps, Carousel, Separator, Modal."""

from __future__ import annotations

from typing import Any

from ... import engine
from .. import fields
from ..context import DrawContext
from ..draw import component, draw_children, draw_value
from . import common


def stack_layout(
    ctx: DrawContext, direction: Any, gap: Any, justify: Any, wrap: Any, layout: Any = None
) -> Any:
    """The Blender layout for a flex container."""
    parent = layout or ctx.layout
    tight = gap in {"none", "xs"}
    if direction == "row":
        if wrap:
            return parent.grid_flow(row_major=True, columns=0, even_columns=True, align=tight)
        row = parent.row(align=tight)
        row.alignment = common.JUSTIFY.get(str(justify or ""), "EXPAND")
        return row
    return parent.column(align=tight)


def draw_spaced(ctx: DrawContext, layout: Any, children: Any, gap: Any) -> None:
    factor = common.GAP_FACTOR.get(str(gap or "m"), 0.0)
    items = children if isinstance(children, list | tuple) else [children]
    for index, child in enumerate(items):
        if index and factor:
            layout.separator(factor=factor)
        draw_value(ctx.at(layout=layout, key=index), child)


@component("Stack")
def stack(ctx: DrawContext, p: dict[str, Any]) -> None:
    layout = stack_layout(ctx, p.get("direction"), p.get("gap"), p.get("justify"), p.get("wrap"))
    draw_spaced(ctx, layout, p.get("children") or [], p.get("gap") if p.get("direction") != "row" else "none")


@component("Separator")
def separator(ctx: DrawContext, p: dict[str, Any]) -> None:
    if p.get("orientation") == "vertical":
        ctx.layout.separator(factor=0.5)
    else:
        ctx.layout.separator(type="LINE") if common.HAS_LINE_SEPARATOR else ctx.layout.separator()


def _tab_items(items: Any) -> list[dict[str, Any]]:
    return [common.props(i) for i in items or [] if common.is_type(i, "TabItem")]


@component("Tabs")
def tabs(ctx: DrawContext, p: dict[str, Any]) -> None:
    items = _tab_items(p.get("items"))
    if not items:
        return
    choices = tuple(
        (str(i.get("value") or n), str(i.get("trigger") or i.get("value") or n), "")
        for n, i in enumerate(items)
    )
    key = f"{ctx.key}:tab"
    current = ctx.answer.ui.get(key, choices[0][0])
    spec = fields.FieldSpec(key=f"{ctx.answer.id}|tabs|{ctx.key}", kind="ENUM", items=choices)
    selected = engine.LocalState(
        "tab", lambda: ctx.answer.ui.get(key, choices[0][0]), lambda v: ctx.answer.ui.__setitem__(key, v)
    )
    col = ctx.layout.column()
    ctx.field(col, spec, selected, expand=True)
    box = col.box()
    for value, item in zip((c[0] for c in choices), items, strict=False):
        if value == current:
            draw_children(ctx.at(layout=box.column(), key=value), item.get("content"))


@component("TabItem", "AccordionItem")
def tab_item(ctx: DrawContext, p: dict[str, Any]) -> None:
    # Drawn by their containers; alone they show their content.
    draw_children(ctx, p.get("content"))


@component("Accordion")
def accordion(ctx: DrawContext, p: dict[str, Any]) -> None:
    for n, item in enumerate(p.get("items") or []):
        if not common.is_type(item, "AccordionItem"):
            continue
        props = common.props(item)
        header, body = common.panel(ctx, f"acc{n}", default_closed=n > 0)
        header.label(text=str(props.get("trigger") or props.get("value") or ""))
        if body is not None:
            draw_children(ctx.at(layout=body.column(), key=n), props.get("content"))


@component("Steps")
def steps(ctx: DrawContext, p: dict[str, Any]) -> None:
    col = ctx.layout.column(align=True)
    for n, item in enumerate(p.get("items") or []):
        props = common.props(item)
        row = col.row()
        row.label(text=f"{n + 1}.  {props.get('title', '')}", icon="KEYTYPE_KEYFRAME_VEC")
        if props.get("details"):
            ctx.at(layout=col.row(), key=n).label(props["details"], icon="BLANK1", dim=True)


@component("StepsItem")
def steps_item(ctx: DrawContext, p: dict[str, Any]) -> None:
    ctx.label(p.get("title", ""), icon="KEYTYPE_KEYFRAME_VEC")
    if p.get("details"):
        ctx.label(p["details"], icon="BLANK1", dim=True)


@component("Carousel")
def carousel(ctx: DrawContext, p: dict[str, Any]) -> None:
    children = [c for c in p.get("children") or [] if c is not None]
    if not children:
        return
    page = min(int(ctx.ui_state("page", 0)), len(children) - 1)
    box = ctx.layout.box() if p.get("variant") != "sunk" else ctx.layout.column()
    draw_value(ctx.at(layout=box.column(), key=page), children[page])
    nav = ctx.layout.row(align=True)
    nav.alignment = "CENTER"
    common.ui_button(ctx, nav, "page", max(0, page - 1), "", "TRIA_LEFT", enabled=page > 0)
    nav.label(text=f"{page + 1} / {len(children)}")
    common.ui_button(
        ctx, nav, "page", min(len(children) - 1, page + 1), "", "TRIA_RIGHT", enabled=page < len(children) - 1
    )


@component("Modal")
def modal(ctx: DrawContext, p: dict[str, Any]) -> None:
    state = ctx.state("open", p.get("open"))
    if p.get("open") is not None and not state.value:
        return
    box = ctx.layout.box()
    head = box.row()
    head.label(text=str(p.get("title", "")), icon="WINDOW")
    if p.get("open") is not None:
        common.state_button(ctx, head, state, False, "", "X")
    draw_children(ctx.at(layout=box.column()), p.get("children"))
