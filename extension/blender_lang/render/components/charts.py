"""Charts. Horizontal bars and radial charts are Blender progress widgets; the rest are drawn
images (``render/charts.py``) with native labels and a legend in the matching theme colours."""

from __future__ import annotations

from typing import Any

from .. import charts, text
from ..context import DrawContext
from ..draw import component
from . import common

# Blender draws icons square, so chart images are square: one seamless tile fills the sidebar width.
SIZE = (240, 240)
SQUARE = (240, 240)


def _series(p: dict[str, Any]) -> list[tuple[str, list[float]]]:
    out = []
    for item in p.get("series") or []:
        props = common.props(item)
        values = [
            float(v) if isinstance(v, int | float) and not isinstance(v, bool) else 0.0
            for v in props.get("values") or []
        ]
        out.append((str(props.get("category", "")), values))
    return out


def _numbers(values: Any) -> list[float]:
    return [float(v) if isinstance(v, int | float) and not isinstance(v, bool) else 0.0 for v in values or []]


def _legend(ctx: DrawContext, layout: Any, names: list[str], values: list[str] | None = None) -> None:
    grid = layout.grid_flow(row_major=True, columns=0, even_columns=False, align=True)
    for index, name in enumerate(names):
        suffix = f"  {values[index]}" if values and index < len(values) else ""
        grid.label(text=f"{name}{suffix}", icon=charts.series_icon(index))


def _axis(layout: Any, labels: list[Any], y_label: Any, x_label: Any, top: float, bottom: float) -> None:
    row = layout.row()
    row.active = False
    if labels:
        first, last = text.format_value(labels[0]), text.format_value(labels[-1])
        row.label(text=first)
        if len(labels) > 2:
            middle = row.row()
            middle.alignment = "CENTER"
            middle.label(text=text.format_value(labels[len(labels) // 2]))
        end = row.row()
        end.alignment = "RIGHT"
        end.label(text=last)
    if x_label or y_label:
        caption = layout.row()
        caption.active = False
        caption.label(
            text=" · ".join(str(v) for v in (y_label, x_label) if v)
            + f"   (range {text.format_value(bottom)} to {text.format_value(top)})"
        )


def _cartesian(ctx: DrawContext, p: dict[str, Any], kind: str) -> None:
    series = _series(p)
    labels = list(p.get("labels") or [])
    variant = str(p.get("variant") or ("grouped" if kind == "bar" else "linear"))
    if not series:
        return
    size = SIZE
    key = (
        kind,
        variant,
        tuple(labels),
        tuple((n, tuple(v)) for n, v in series),
        size,
        charts.series_color(0),
    )
    tiles = charts.icon_tiles(key, lambda: charts.cartesian(kind, labels, series, variant, size), size)
    col = ctx.layout.column(align=True)
    charts.draw_tiles(col, tiles, ctx.width)
    values = [v for _, vs in series for v in vs]
    _axis(col, labels, p.get("yLabel"), p.get("xLabel"), max(values + [0.0]), min(values + [0.0]))
    if len(series) > 1 or series[0][0]:
        _legend(ctx, col, [n for n, _ in series])


@component("BarChart")
def bar_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    _cartesian(ctx, p, "bar")


@component("LineChart")
def line_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    _cartesian(ctx, p, "line")


@component("AreaChart")
def area_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    _cartesian(ctx, p, "area")


@component("HorizontalBarChart")
def horizontal_bar_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    series = _series(p)
    labels = [text.format_value(v) for v in p.get("labels") or []]
    if not series:
        return
    stacked = p.get("variant") == "stacked"
    totals = [sum(vs[i] if i < len(vs) else 0 for _, vs in series) for i in range(len(labels))]
    top = max(totals if stacked else [v for _, vs in series for v in vs] + [0.0]) or 1.0
    col = ctx.layout.column(align=True)
    for i, name in enumerate(labels):
        row = col.row(align=True)
        split = row.split(factor=0.34, align=True)
        split.label(text=name)
        bars = split.column(align=True)
        if stacked:
            parts = ", ".join(f"{n} {text.format_value(vs[i])}" for n, vs in series if i < len(vs))
            bars.progress(factor=totals[i] / top, text=f"{text.format_value(totals[i])}   ({parts})")
        else:
            for j, (_, vs) in enumerate(series):
                value = vs[i] if i < len(vs) else 0.0
                bar = bars.row(align=True)
                if len(series) > 1:
                    bar.label(text="", icon=charts.series_icon(j))
                bar.progress(factor=max(0.0, value) / top, text=text.format_value(value))
    if len(series) > 1:
        _legend(ctx, col, [n for n, _ in series])
    if p.get("xLabel") or p.get("yLabel"):
        caption = col.row()
        caption.active = False
        caption.label(text=" · ".join(str(v) for v in (p.get("yLabel"), p.get("xLabel")) if v))


@component("RadarChart")
def radar_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    series = _series(p)
    labels = list(p.get("labels") or [])
    if not series:
        return
    key = ("radar", tuple(labels), tuple((n, tuple(v)) for n, v in series), charts.series_color(0))
    tiles = charts.icon_tiles(key, lambda: charts.radar(labels, series, SQUARE), SQUARE)
    col = ctx.layout.column(align=True)
    charts.draw_tiles(col, tiles, ctx.width)
    axes = col.row()
    axes.active = False
    axes.label(text="Axes from the top, clockwise: " + ", ".join(text.format_value(v) for v in labels))
    _legend(ctx, col, [n for n, _ in series])


def _shares(values: list[float]) -> list[str]:
    total = sum(v for v in values if v > 0) or 1.0
    return [f"{text.format_value(v)} ({round(100 * v / total)}%)" for v in values]


@component("PieChart")
def pie_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    labels = [text.format_value(v) for v in p.get("labels") or []]
    values = _numbers(p.get("values"))
    if not values:
        return
    donut = p.get("variant") == "donut"
    semi = p.get("appearance") == "semiCircular"
    size = SQUARE
    key = ("pie", tuple(values), donut, semi, charts.series_color(0))
    tiles = charts.icon_tiles(key, lambda: charts.pie(values, donut, semi, size), size)
    col = ctx.layout.column(align=True)
    charts.draw_tiles(col, tiles, ctx.width)
    _legend(ctx, col, labels, _shares(values))


@component("RadialChart")
def radial_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    labels = [text.format_value(v) for v in p.get("labels") or []]
    values = _numbers(p.get("values"))
    top = max(values + [0.0]) or 1.0
    grid = ctx.layout.grid_flow(row_major=True, columns=0, even_columns=True)
    for name, value in zip(labels, values, strict=False):
        cell = grid.column(align=True)
        cell.progress(factor=max(0.0, value) / top, type="RING", text=text.format_value(value))
        cell.label(text=name)


@component("SingleStackedBarChart")
def single_stacked_bar_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    labels = [text.format_value(v) for v in p.get("labels") or []]
    values = [max(0.0, v) for v in _numbers(p.get("values"))]
    total = sum(values)
    if not total:
        return
    # Native segments whose widths follow the values, each marked with its series colour.
    units = max(6.0, ctx.width / (20 * text.ui_scale()) - 2)
    bar = ctx.layout.row(align=True)
    for index, value in enumerate(values):
        if value <= 0:
            continue
        segment = bar.box().row()
        segment.ui_units_x = max(1.6, units * value / total)
        segment.label(text=f"{round(100 * value / total)}%", icon=charts.series_icon(index))
    _legend(ctx, ctx.layout.column(align=True), labels, _shares(values))


@component("ScatterChart")
def scatter_chart(ctx: DrawContext, p: dict[str, Any]) -> None:
    datasets: list[tuple[str, list[tuple[float, float]]]] = []
    for item in p.get("datasets") or []:
        props = common.props(item)
        points = []
        for point in props.get("points") or []:
            pp = common.props(point) if isinstance(point, dict) and point.get("type") == "element" else point
            if (
                isinstance(pp, dict)
                and isinstance(pp.get("x"), int | float)
                and isinstance(pp.get("y"), int | float)
            ):
                points.append((float(pp["x"]), float(pp["y"])))
        datasets.append((str(props.get("name", "")), points))
    if not datasets:
        return
    key = ("scatter", tuple((n, tuple(pts)) for n, pts in datasets), charts.series_color(0))
    tiles = charts.icon_tiles(key, lambda: charts.scatter(datasets, SIZE), SIZE)
    col = ctx.layout.column(align=True)
    charts.draw_tiles(col, tiles, ctx.width)
    xs = [x for _, pts in datasets for x, _ in pts] or [0.0]
    ys = [y for _, pts in datasets for _, y in pts] or [0.0]
    info = col.row()
    info.active = False
    x_label, y_label = p.get("xLabel") or "x", p.get("yLabel") or "y"
    info.label(
        text=f"{x_label} {text.format_value(min(xs))} to {text.format_value(max(xs))} · "
        f"{y_label} {text.format_value(min(ys))} to {text.format_value(max(ys))}"
    )
    _legend(ctx, col, [n for n, _ in datasets])


@component("Series", "Slice", "ScatterSeries", "Point")
def chart_part(ctx: DrawContext, p: dict[str, Any]) -> None:
    # Parts are drawn by their charts; alone they read as a label.
    name = p.get("category") or p.get("name") or ""
    value = p.get("values", p.get("value", p.get("points")))
    if "x" in p:
        name, value = "point", f"({p.get('x')}, {p.get('y')})"
    ctx.label(f"{name}: {text.format_value(value)}" if name else text.format_value(value))
