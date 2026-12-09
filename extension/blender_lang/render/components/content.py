"""Content components: Card, CardHeader, TextContent, MarkDownRenderer, Callout, TextCallout,
Image, ImageBlock, ImageGallery, CodeBlock, InlineHeader."""

from __future__ import annotations

import re
from typing import Any

from ... import loop
from .. import icons, images
from ..context import BOX, SUBPANEL, DrawContext
from ..draw import component, draw_value
from . import common
from .layout import draw_spaced, stack_layout

CALLOUT_DISMISS_SECONDS = 3.0


@component("Card")
def card(ctx: DrawContext, p: dict[str, Any]) -> None:
    children = list(p.get("children") or [])
    header = children[0] if children and common.is_type(children[0], "CardHeader") else None
    title = str(common.props(header).get("title") or "") if header else ""
    if title:
        # A titled card is a collapsible Blender sub-panel, like the ones in the Properties editor.
        head, body = common.panel(ctx, "card")
        head.label(text=title)
        if body is None:
            return
        subtitle = common.props(header).get("subtitle")
        if subtitle:
            ctx.at(layout=body, inset=SUBPANEL).label(subtitle, dim=True)
        children = children[1:]
        sunk = p.get("variant") == "sunk"
        container = body.box() if sunk else body
        inset = SUBPANEL + (BOX if sunk else 0.0)
    else:
        boxed = p.get("variant") != "clear"
        container = ctx.layout.box() if boxed else ctx.layout.column()
        inset = BOX if boxed else 0.0
    layout = stack_layout(ctx, p.get("direction"), p.get("gap"), p.get("justify"), p.get("wrap"), container)
    draw_spaced(
        ctx.at(layout=layout, inset=inset),
        layout,
        children,
        p.get("gap") if p.get("direction") != "row" else "none",
    )


@component("CardHeader")
def card_header(ctx: DrawContext, p: dict[str, Any]) -> None:
    if p.get("title"):
        row = ctx.layout.row()
        row.scale_y = 1.2
        row.label(text=str(p["title"]))
    if p.get("subtitle"):
        ctx.label(p["subtitle"], dim=True)


@component("TextContent")
def text_content(ctx: DrawContext, p: dict[str, Any]) -> None:
    # OpenUI's TextContent supports markdown, so it shares MarkDownRenderer's drawing.
    size = str(p.get("size") or "default")
    col = ctx.layout.column()
    if size == "large-heavy":
        col.scale_y = 1.35
    elif size == "large":
        col.scale_y = 1.15
    col.active = size not in {"small"}
    draw_markdown(ctx.at(layout=col), str(p.get("text") or ""))


@component("InlineHeader")
def inline_header(ctx: DrawContext, p: dict[str, Any]) -> None:
    row = ctx.layout.row()
    row.scale_y = 1.1
    row.label(text=str(p.get("heading", "")))
    if p.get("description"):
        ctx.label(p["description"], dim=True)


_BULLET = re.compile(r"^\s*[-*+]\s+(.*)")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+(.*)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_INLINE = re.compile(r"(\*\*|__|`)")


def _plain(text: str) -> str:
    return _INLINE.sub("", _LINK.sub(r"\1", text))


@component("MarkDownRenderer")
def markdown(ctx: DrawContext, p: dict[str, Any]) -> None:
    variant = p.get("variant") or "clear"
    boxed = variant in {"card", "sunk"}
    col = ctx.layout.box().column() if boxed else ctx.layout.column()
    draw_markdown(ctx.at(layout=col, inset=BOX if boxed else 0.0), str(p.get("textMarkdown") or ""))


def draw_markdown(ctx: DrawContext, source: str) -> None:
    """Markdown as native labels: headings scaled up, bullets with a dot, links as URL buttons."""
    col = ctx.layout
    in_code = False
    for line in source.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            row = col.row()
            row.active = False
            row.label(text=line or " ", icon="BLANK1")
            continue
        if not line.strip():
            col.separator(factor=0.4)
            continue
        if m := _HEADING.match(line):
            row = col.row()
            row.scale_y = 1.3 if len(m.group(1)) <= 2 else 1.1
            row.label(text=_plain(m.group(2)))
        elif m := _BULLET.match(line):
            ctx.label(_plain(m.group(1)), icon="DOT")
        elif m := _NUMBERED.match(line):
            ctx.label(f"{m.group(1)}. {_plain(m.group(2))}")
        else:
            ctx.label(_plain(line))
        for label_text, url in _LINK.findall(line):
            op = col.operator("wm.url_open", text=label_text, icon="URL", emboss=False)
            op.url = url


def _callout_box(ctx: DrawContext, variant: Any, title: Any, description: Any) -> Any:
    box = ctx.layout.box()
    box.alert = variant in {"error", "danger"}
    if title:
        box.label(text=str(title), icon=icons.variant_icon(variant))
    if description:
        ctx.at(layout=box, inset=BOX).label(
            description, icon="BLANK1" if title else icons.variant_icon(variant)
        )
    return box


@component("Callout")
def callout(ctx: DrawContext, p: dict[str, Any]) -> None:
    if p.get("visible") is None:
        _callout_box(ctx, p.get("variant"), p.get("title"), p.get("description"))
        return
    state = ctx.state("visible", p.get("visible"))
    if not state.value:
        return
    _callout_box(ctx, p.get("variant"), p.get("title"), p.get("description"))
    # A shown toast dismisses itself, as in OpenUI's web components.
    key = f"{ctx.key}:dismiss"
    if not ctx.answer.ui.get(key):
        ctx.answer.ui[key] = True

        def dismiss() -> None:
            ctx.answer.ui.pop(key, None)
            state.set(False)

        loop.get_loop().call_later(CALLOUT_DISMISS_SECONDS, dismiss)


@component("TextCallout")
def text_callout(ctx: DrawContext, p: dict[str, Any]) -> None:
    _callout_box(ctx, p.get("variant") or "neutral", p.get("title"), p.get("description"))


@component("Image")
def image(ctx: DrawContext, p: dict[str, Any]) -> None:
    images.draw(ctx.layout.column(), p.get("src"), p.get("alt"), scale=6.0)


@component("ImageBlock")
def image_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    images.draw(ctx.layout.box().column(), p.get("src"), p.get("alt"), scale=9.0)


@component("ImageGallery")
def image_gallery(ctx: DrawContext, p: dict[str, Any]) -> None:
    grid = ctx.layout.grid_flow(row_major=True, columns=0, even_columns=True)
    for item in p.get("images") or []:
        if not isinstance(item, dict):
            continue
        cell = grid.box().column()
        images.draw(cell, item.get("src"), item.get("alt"), scale=4.0)
        if item.get("details"):
            ctx.at(layout=cell).label(item["details"], dim=True)


@component("CodeBlock")
def code_block(ctx: DrawContext, p: dict[str, Any]) -> None:
    box = ctx.layout.box()
    head = box.row()
    head.label(text=str(p.get("language") or "code"), icon="SCRIPT")
    code = str(p.get("codeString") or "")
    op = head.operator("blender_lang.copy_text", text="", icon="DUPLICATE", emboss=False)
    op.text = code
    op = head.operator("blender_lang.open_text", text="", icon="TEXT", emboss=False)
    op.name = f"{p.get('language') or 'code'} from answer"
    op.text = code
    col = box.column(align=True)
    for line in code.split("\n")[:60]:
        col.label(text=line.replace("\t", "    ") or " ")


@component("Label")
def label(ctx: DrawContext, p: dict[str, Any]) -> None:
    ctx.label(p.get("text", ""))


def draw_inline(ctx: DrawContext, value: Any) -> None:
    draw_value(ctx, value)
