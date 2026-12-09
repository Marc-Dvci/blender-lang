"""Card blocks and their inline building blocks."""

from __future__ import annotations

import json
from typing import Any

from ... import engine
from .. import icons, images, text
from ..context import DrawContext
from ..draw import component, draw_value
from . import common

SIZE_SCALE = {"xs": 0.9, "sm": 1.0, "md": 1.15, "lg": 1.35, "xl": 1.5, "s": 1.0, "m": 1.15, "l": 1.35}


@component("Text", "BoldText")
def text_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    col = ctx.layout.column(align=True)
    row = col.row()
    row.scale_y = SIZE_SCALE.get(str(p.get("size") or "sm"), 1.0)
    if p.get("variant") == "number":
        row.alignment = "LEFT"
    row.label(text=text.format_value(p.get("value")))
    if p.get("subtext"):
        sub = col.row()
        sub.active = p.get("subtextVariant") == "metric"
        sub.label(text=text.format_value(p["subtext"]))


@component("IconText")
def icon_text(ctx: DrawContext, p: dict[str, Any]) -> None:
    icon_props = common.props(p.get("icon"))
    name = icons.icon(icon_props.get("name"), icon_props.get("category"), default="DOT")
    if p.get("layout") == "vertical":
        col = ctx.layout.column(align=True)
        col.label(text="", icon=name)
        col.label(text=str(p.get("title", "")))
    else:
        col = ctx.layout.column(align=True)
        row = col.row()
        row.scale_y = SIZE_SCALE.get(str(p.get("iconSize") or "md"), 1.0)
        row.alert = p.get("iconVariant") == "danger"
        row.label(text=str(p.get("title", "")), icon=name)
    if p.get("subtitle"):
        ctx.at(layout=col).label(p["subtitle"], icon="BLANK1", dim=True)


@component("ImageText", "ImageTextLarge")
def image_text(ctx: DrawContext, p: dict[str, Any]) -> None:
    vertical = p.get("layout") == "vertical"
    container = ctx.layout.column(align=True) if vertical else ctx.layout.row()
    icon_value = images.icon_for(p.get("src"))
    if icon_value is not None:
        container.template_icon(
            icon_value=icon_value, scale=3.0 if "imageSize" not in p else max(1.5, float(p["imageSize"]) / 24)
        )
    else:
        container.label(text="", icon="IMAGE_DATA")
    body = container.column(align=True)
    body.label(text=str(p.get("title", "")))
    if p.get("subtitle"):
        ctx.at(layout=body).label(p["subtitle"], dim=True)


def _trend(layout: Any, trend: Any) -> None:
    if not isinstance(trend, dict):
        return
    up = trend.get("direction") == "up"
    row = layout.row()
    row.alignment = "LEFT"
    row.label(text=f"{text.format_value(trend.get('value'))}%", icon="TRIA_UP" if up else "TRIA_DOWN")


@component("MetricIndicatorInline")
def metric_inline(ctx: DrawContext, p: dict[str, Any]) -> None:
    row = ctx.layout.row(align=True)
    row.alignment = "LEFT"
    row.label(text=text.format_value(p.get("value")))
    _trend(row, p.get("trend"))
    if p.get("subtext"):
        sub = row.row()
        sub.active = False
        sub.label(text=str(p["subtext"]))


@component("MetricIndicatorWithStrikethrough")
def metric_strikethrough(ctx: DrawContext, p: dict[str, Any]) -> None:
    row = ctx.layout.row(align=True)
    row.alignment = "LEFT"
    row.label(text=text.format_value(p.get("value")))
    if p.get("previousValue") is not None:
        old = row.row()
        old.active = False
        old.label(text=f"was {text.format_value(p['previousValue'])}")
    _trend(row, p.get("trend"))
    if p.get("subtext"):
        sub = row.row()
        sub.active = False
        sub.label(text=str(p["subtext"]))


def with_item_context(action: Any, context: dict[str, Any]) -> Any:
    """Port of react-ui's ``withItemContext``: tell the host which card item was opened."""
    context = {k: v for k, v in context.items() if v is not None}
    if action is None:
        return {"type": "continue_conversation", "params": context}
    if isinstance(action, dict) and isinstance(action.get("steps"), list):
        if not context:
            return action
        suffix = f"Selected item: {json.dumps(context, separators=(',', ':'))}"
        steps = []
        for step in action["steps"]:
            if isinstance(step, dict) and step.get("type") == "continue_conversation":
                existing = step.get("context")
                if existing is None:
                    step = {**step, "context": suffix}
                else:
                    text_ = (
                        existing if isinstance(existing, str) else json.dumps(existing, separators=(",", ":"))
                    )
                    step = {**step, "context": f"{text_}\n{suffix}"}
            steps.append(step)
        return {**action, "steps": steps}
    legacy = action if isinstance(action, dict) else {}
    params = dict(legacy.get("params") or {})
    if legacy.get("url") is not None:
        params["url"] = legacy["url"]
    if legacy.get("context"):
        params["context"] = legacy["context"]
    return {"type": legacy.get("type") or "continue_conversation", "params": {**params, **context}}


def _title_of(value: Any) -> Any:
    props = common.props(value)
    return props.get("title") or props.get("value") or props.get("text")


def _block(ctx: DrawContext, p: dict[str, Any], item_type: str, draw_item: Any) -> None:
    items = [i for i in p.get("items") or [] if common.is_type(i, item_type)]
    if not items:
        return
    if p.get("layout") == "carousel":
        page = min(int(ctx.ui_state("page", 0)), len(items) - 1)
        shown = [(page, items[page])]
    else:
        shown = list(enumerate(items))
    grid = ctx.layout.grid_flow(row_major=True, columns=0, even_columns=True)
    for index, item in shown:
        props = common.props(item)
        box = grid.box().column()
        title = draw_item(ctx.at(layout=box, key=index), props)
        if p.get("action") is not None:
            action = with_item_context(
                p["action"], {"itemIndex": index, "itemId": props.get("id"), "itemTitle": title}
            )
            ctx.at(layout=box, key=index).button(
                box, "Open", action, icon="FORWARD", variant="secondary", label_for_event=str(title or "")
            )
    if p.get("layout") == "carousel" and len(items) > 1:
        page = shown[0][0]
        nav = ctx.layout.row(align=True)
        nav.alignment = "CENTER"
        common.ui_button(ctx, nav, "page", max(0, page - 1), "", "TRIA_LEFT", enabled=page > 0)
        nav.label(text=f"{page + 1} / {len(items)}")
        common.ui_button(
            ctx, nav, "page", min(len(items) - 1, page + 1), "", "TRIA_RIGHT", enabled=page < len(items) - 1
        )


def _snippet(ctx: DrawContext, p: dict[str, Any]) -> Any:
    row = ctx.layout.row()
    draw_value(ctx.at(layout=row.column(), key="lhs"), p.get("lhs"))
    if p.get("rhs") is not None:
        right = row.column()
        right.alignment = "RIGHT"
        draw_value(ctx.at(layout=right, key="rhs"), p["rhs"])
    return _title_of(p.get("lhs"))


def _overview(ctx: DrawContext, p: dict[str, Any]) -> Any:
    draw_value(ctx.at(key="top"), p.get("top"))
    if p.get("bottom") is not None:
        draw_value(ctx.at(key="bottom"), p["bottom"])
    return _title_of(p.get("top"))


def _context_card(ctx: DrawContext, p: dict[str, Any]) -> Any:
    title = p.get("title")
    if engine.is_element(title):
        draw_value(ctx.at(key="title"), title)
        title_text = _title_of(title)
    else:
        row = ctx.layout.row()
        row.scale_y = 1.1
        row.label(text=str(title or ""))
        title_text = title
    if p.get("bgImageSrc"):
        images.draw(ctx.layout, p["bgImageSrc"], p.get("bgImageAlt"), scale=4.0)
    if p.get("body"):
        ctx.label(p["body"], dim=True)
    return title_text


def _composite(ctx: DrawContext, p: dict[str, Any]) -> Any:
    if p.get("header") is not None:
        draw_value(ctx.at(key="header"), p["header"])
    for index, part in enumerate(p.get("body") or []):
        draw_value(ctx.at(key=f"body{index}"), part)
    footer = p.get("footer")
    if isinstance(footer, dict):
        row = ctx.layout.row()
        if footer.get("price") is not None:
            row.label(text=text.format_value(footer["price"]))
        if footer.get("button") is not None:
            draw_value(ctx.at(layout=row, key="footer"), footer["button"])
    return _title_of(p.get("header"))


def _visual(ctx: DrawContext, p: dict[str, Any]) -> Any:
    if p.get("bgImageSrc"):
        images.draw(ctx.layout, p["bgImageSrc"], p.get("bgImageAlt"), scale=5.0)
    if p.get("tag") is not None:
        draw_value(ctx.at(key="tag"), p["tag"])
    draw_value(ctx.at(key="body"), p.get("body"))
    return common.props(p.get("body")).get("value")


@component("SnippetCardBlock")
def snippet_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    _block(ctx, p, "SnippetCardItem", _snippet)


@component("OverviewCardBlock")
def overview_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    _block(ctx, p, "OverviewCardItem", _overview)


@component("ContextCardBlock")
def context_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    _block(ctx, p, "ContextCardItem", _context_card)


@component("CompositeCardBlock")
def composite_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    _block(ctx, p, "CompositeCardItem", _composite)


@component("VisualCardBlock")
def visual_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    _block(ctx, p, "VisualCardItem", _visual)


_ITEMS = {
    "SnippetCardItem": _snippet,
    "OverviewCardItem": _overview,
    "ContextCardItem": _context_card,
    "CompositeCardItem": _composite,
    "VisualCardItem": _visual,
}


def _register_items() -> None:
    # An item outside its block still reads as one card.
    for name, fn in _ITEMS.items():

        def draw_item(ctx: DrawContext, p: dict[str, Any], fn: Any = fn) -> None:
            fn(ctx.at(layout=ctx.layout.box().column()), p)

        component(name)(draw_item)


_register_items()
