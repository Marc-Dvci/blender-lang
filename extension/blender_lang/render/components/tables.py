"""Tables: Table, Col, EditableTable."""

from __future__ import annotations

from typing import Any

from ... import engine
from .. import fields, text
from ..context import BOX, DrawContext
from ..draw import component, draw_value
from . import common

PAGE_SIZE = 12


def _cell_text(value: Any) -> str:
    return text.format_value(value)


def _sort_key(value: Any) -> tuple[int, Any]:
    if isinstance(value, bool):
        return (1, int(value))
    if isinstance(value, int | float):
        return (0, value)
    return (2, str(value).lower())


def _need(value: Any) -> float:
    """The pixels a cell needs to show its text whole, with the padding of a label or a button."""
    if isinstance(value, list):
        return sum(_need(item) for item in value)
    if engine.is_element(value):
        value = common.props(value).get("label") or common.props(value).get("text") or ""
    return text.width(_cell_text(value)) + 22 * text.ui_scale()


def _widths(
    ctx: DrawContext, cols: list[dict[str, Any]], data: list[Any], rows: list[int]
) -> list[float] | None:
    """The share of the line each column gets, or None while equal columns show every cell whole."""
    needs = [
        max([_need(str(c.get("label", ""))), *(_need(d[r]) for r in rows if r < len(d))])
        for c, d in zip(cols, data, strict=True)
    ]
    room = ctx.width - BOX * text.ui_scale()
    if len(needs) < 2 or max(needs) <= room / len(needs):
        return None
    return needs


def _line(layout: Any, widths: list[float]) -> list[Any]:
    """One row of cells with these shares of the width."""
    cells, rest, left = [], layout, sum(widths)
    for width in widths[:-1]:
        rest = rest.split(factor=width / left, align=True)
        cells.append(rest.row(align=True))
        left -= width
    cells.append(rest.row(align=True))
    return cells


@component("Table")
def table(ctx: DrawContext, p: dict[str, Any]) -> None:
    columns = [c for c in p.get("columns") or [] if common.is_type(c, "Col")]
    if not columns:
        return
    cols = [common.props(c) for c in columns]
    data = [c.get("data") if isinstance(c.get("data"), list) else [c.get("data")] for c in cols]
    rows = max((len(d) for d in data), default=0)
    order = list(range(rows))
    sort = ctx.ui_state("sort", None)
    if sort is not None and 0 <= sort[0] < len(data):
        column = data[sort[0]]
        order.sort(key=lambda r: _sort_key(column[r] if r < len(column) else None), reverse=sort[1])
    page = int(ctx.ui_state("page", 0))
    pages = max(1, (rows + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages - 1)

    box = ctx.layout.box()
    shown = order[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
    widths = _widths(ctx, cols, data, shown)
    grid = box.grid_flow(row_major=True, columns=len(cols), even_columns=True, align=True)
    lines = iter(()) if widths is None else (_line(box, widths) for _ in range(len(shown) + 1))
    head = next(lines, None)
    for index, col in enumerate(cols):
        active = sort is not None and sort[0] == index
        icon = ("SORT_DESC" if sort[1] else "SORT_ASC") if active else "NONE"
        next_sort = (index, not sort[1]) if active else (index, False)
        common.ui_button(
            ctx, head[index] if head else grid, "sort", next_sort, str(col.get("label", "")), icon
        )
    for r in shown:
        line = next(lines, None)
        for index, col in enumerate(cols):
            value = data[index][r] if r < len(data[index]) else None
            cell = line[index] if line else grid.row()
            if engine.is_element(value) or (
                isinstance(value, list) and any(engine.is_element(v) for v in value)
            ):
                draw_value(ctx.at(layout=cell, key=f"{r}.{index}"), value)
                continue
            if col.get("type") == "number" or isinstance(value, int | float) and not isinstance(value, bool):
                cell.alignment = "RIGHT"
            cell.label(text=_cell_text(value))
    if pages > 1:
        nav = box.row(align=True)
        nav.alignment = "CENTER"
        common.ui_button(ctx, nav, "page", max(0, page - 1), "", "TRIA_LEFT", enabled=page > 0)
        nav.label(text=f"{page + 1} / {pages}  ({rows} rows)")
        common.ui_button(
            ctx, nav, "page", min(pages - 1, page + 1), "", "TRIA_RIGHT", enabled=page < pages - 1
        )


@component("Col")
def col(ctx: DrawContext, p: dict[str, Any]) -> None:
    # A lone column renders as a one-column table.
    table(ctx, {"columns": [{"type": "element", "typeName": "Col", "props": p}]})


_KINDS = {"number": "FLOAT", "select": "ENUM"}


@component("EditableTable")
def editable_table(ctx: DrawContext, p: dict[str, Any]) -> None:
    columns = [c for c in p.get("columns") or [] if isinstance(c, dict)]
    rows = [r for r in p.get("data") or [] if isinstance(r, dict)]
    name = str(p.get("name") or "table")
    draft_key = f"{ctx.key}:draft"
    draft: list[dict[str, Any]] = ctx.answer.ui.setdefault(
        draft_key,
        [{"id": str(r.get("id", i)), "values": list(r.get("values") or [])} for i, r in enumerate(rows)],
    )
    box = ctx.layout.box()
    grid = box.grid_flow(row_major=True, columns=max(1, len(columns)), even_columns=True, align=True)
    for c in columns:
        grid.label(text=str(c.get("header") or c.get("key") or ""))
    for row in draft:
        for index, c in enumerate(columns):
            kind = _KINDS.get(str(c.get("type")), "STRING")
            options = tuple(
                (str(o.get("value")), str(o.get("label", o.get("value"))), "")
                for o in c.get("options") or []
                if isinstance(o, dict)
            )
            spec = fields.FieldSpec(
                key=f"{ctx.answer.id}|{ctx.key}|{row['id']}|{index}",
                kind=kind if options or kind != "ENUM" else "STRING",
                items=options,
            )
            values = row["values"]
            while len(values) <= index:
                values.append(None)

            def get(values: list[Any] = values, index: int = index) -> Any:
                return values[index]

            def put(value: Any, values: list[Any] = values, index: int = index) -> None:
                values[index] = value

            ident = fields.bind(spec, ctx.answer.id, get, put)
            cell = grid.row()
            cell.enabled = not ctx.streaming
            if ident is None:
                cell.label(text=_cell_text(values[index]))
            else:
                cell.prop(fields.owner(common.bpy_context()), ident, text="")
    state = ctx.state(name)

    def save() -> None:
        state.set([{"id": r["id"], "values": list(r["values"])} for r in draft])

    common.callback_button(ctx, box, "save", save, "Save changes", "FILE_TICK", enabled=not ctx.streaming)
