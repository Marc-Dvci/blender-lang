"""Chart images for the charts Blender has no widget for.

Horizontal bars and radial charts are drawn with Blender's own progress widgets (see
``components/charts.py``). Line, area, column, scatter, radar, pie and stacked charts are drawn here
with numpy into an RGBA buffer and shown through ``bpy.utils.previews`` with ``template_icon``. The
series colours are the active theme's collection colours, so a legend can use the matching
``COLLECTION_COLOR_0n`` icon and look exactly like its series. Labels and legends stay native.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Any

import bpy
import bpy.utils.previews
import numpy as np

# Theme collection colour slots in the order series use them: blue, orange, green, violet, red,
# yellow, pink, brown.
SERIES_SLOTS = (4, 1, 3, 5, 0, 2, 6, 7)
_FALLBACK = (
    (0.36, 0.64, 0.92),
    (0.95, 0.64, 0.33),
    (0.48, 0.75, 0.44),
    (0.68, 0.48, 0.78),
    (0.89, 0.38, 0.36),
    (0.88, 0.82, 0.42),
    (0.9, 0.59, 0.7),
    (0.63, 0.5, 0.4),
)

SUPERSAMPLE = 3
_previews: Any = None


def series_color(index: int) -> tuple[float, float, float]:
    slot = SERIES_SLOTS[index % len(SERIES_SLOTS)]
    try:
        color = bpy.context.preferences.themes[0].collection_color[slot].color
        return (color[0], color[1], color[2])
    except (AttributeError, IndexError):
        return _FALLBACK[index % len(_FALLBACK)]


def series_icon(index: int) -> str:
    return f"COLLECTION_COLOR_0{SERIES_SLOTS[index % len(SERIES_SLOTS)] + 1}"


class Canvas:
    """An RGBA float canvas drawn at ``SUPERSAMPLE`` times its size and averaged down."""

    def __init__(self, width: int, height: int) -> None:
        self.w, self.h = width * SUPERSAMPLE, height * SUPERSAMPLE
        self.px = np.zeros((self.h, self.w, 4), dtype=np.float32)
        ys, xs = np.mgrid[0 : self.h, 0 : self.w]
        self._xs, self._ys = xs.astype(np.float32) + 0.5, ys.astype(np.float32) + 0.5

    def _blend(self, mask: np.ndarray, color: Sequence[float], alpha: float, sl: tuple[slice, slice]) -> None:
        a = (np.clip(mask, 0.0, 1.0) * alpha)[..., None]
        region = self.px[sl]
        rgb = np.array(color[:3], dtype=np.float32)
        region[..., :3] = region[..., :3] * (1 - a) + rgb * a
        region[..., 3:] = region[..., 3:] * (1 - a) + a

    def line(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: Sequence[float],
        width: float,
        alpha: float = 1.0,
    ) -> None:
        s = SUPERSAMPLE
        x0, y0, x1, y1, r = x0 * s, y0 * s, x1 * s, y1 * s, width * s / 2
        xa, xb = int(max(0, min(x0, x1) - r - 1)), int(min(self.w, max(x0, x1) + r + 2))
        ya, yb = int(max(0, min(y0, y1) - r - 1)), int(min(self.h, max(y0, y1) + r + 2))
        if xa >= xb or ya >= yb:
            return
        sl = (slice(ya, yb), slice(xa, xb))
        px, py = self._xs[sl], self._ys[sl]
        dx, dy = x1 - x0, y1 - y0
        length2 = dx * dx + dy * dy or 1e-9
        t = np.clip(((px - x0) * dx + (py - y0) * dy) / length2, 0, 1)
        dist = np.hypot(px - (x0 + t * dx), py - (y0 + t * dy))
        self._blend(r - dist + 0.5, color, alpha, sl)

    def disk(self, x: float, y: float, radius: float, color: Sequence[float], alpha: float = 1.0) -> None:
        self.line(x, y, x, y, color, radius * 2, alpha)

    def rect(
        self, x0: float, y0: float, x1: float, y1: float, color: Sequence[float], alpha: float = 1.0
    ) -> None:
        s = SUPERSAMPLE
        xa, xb = sorted((int(round(x0 * s)), int(round(x1 * s))))
        ya, yb = sorted((int(round(y0 * s)), int(round(y1 * s))))
        xa, ya, xb, yb = max(0, xa), max(0, ya), min(self.w, xb), min(self.h, yb)
        if xa < xb and ya < yb:
            sl = (slice(ya, yb), slice(xa, xb))
            self._blend(np.ones((yb - ya, xb - xa), dtype=np.float32), color, alpha, sl)

    def fill_under(
        self, xs: Sequence[float], ys: Sequence[float], base: float, color: Sequence[float], alpha: float
    ) -> None:
        s = SUPERSAMPLE
        col = self._xs[0] / s
        top = np.interp(col, np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=np.float32))
        inside = (col >= xs[0]) & (col <= xs[-1])
        rows = self._ys[:, 0][:, None] / s
        mask = ((rows >= top[None, :]) & (rows <= base) & inside[None, :]).astype(np.float32)
        self._blend(mask, color, alpha, (slice(0, self.h), slice(0, self.w)))

    def wedge(
        self, cx: float, cy: float, r_out: float, r_in: float, a0: float, a1: float, color: Sequence[float]
    ) -> None:
        s = SUPERSAMPLE
        dx, dy = self._xs / s - cx, self._ys / s - cy
        dist = np.hypot(dx, dy)
        ang = (np.arctan2(dx, -dy)) % (2 * math.pi)
        mask = (dist <= r_out) & (dist >= r_in) & (ang >= a0) & (ang < a1)
        edge = np.clip((r_out - dist) * s + 0.5, 0, 1)
        self._blend(mask.astype(np.float32) * edge, color, 1.0, (slice(0, self.h), slice(0, self.w)))

    def pixels(self) -> np.ndarray:
        s = SUPERSAMPLE
        h, w = self.h // s, self.w // s
        small = self.px.reshape(h, s, w, s, 4).mean(axis=(1, 3))
        # Blender previews are stored bottom row first.
        return np.ascontiguousarray(small[::-1])


GRID = (1.0, 1.0, 1.0)


def _numbers(values: Any) -> list[float]:
    out = []
    for v in values if isinstance(values, list | tuple) else []:
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            out.append(0.0)
    return out


def _frame(canvas: Canvas, w: int, h: int, pad: int) -> None:
    for i in range(5):
        y = pad + (h - 2 * pad) * i / 4
        canvas.line(pad, y, w - pad, y, GRID, 1.0, 0.08)


def cartesian(
    kind: str, labels: list[Any], series: list[tuple[str, list[float]]], variant: str, size: tuple[int, int]
) -> np.ndarray:
    """Line, area or column chart."""
    w, h = size
    pad = 10
    canvas = Canvas(w, h)
    _frame(canvas, w, h, pad)
    n = max((len(v) for _, v in series), default=0)
    if n == 0:
        return canvas.pixels()
    stacked = variant == "stacked"
    if stacked and kind == "bar":
        totals = [sum(v[i] if i < len(v) else 0 for _, v in series) for i in range(n)]
        top = max(totals + [0.0])
    else:
        top = max([max(v) for _, v in series if v] + [0.0])
    bottom = min([min(v) for _, v in series if v] + [0.0])
    span = (top - bottom) or 1.0
    plot_h = h - 2 * pad

    def y_of(value: float) -> float:
        return pad + plot_h * (1 - (value - bottom) / span)

    zero = y_of(0.0)
    if kind == "bar":
        group = (w - 2 * pad) / n
        count = 1 if stacked else len(series)
        bar_w = group * 0.72 / count
        for i in range(n):
            base = 0.0
            for j, (_, values) in enumerate(series):
                value = values[i] if i < len(values) else 0.0
                x = pad + group * i + group * 0.14 + (0 if stacked else j * bar_w)
                if stacked:
                    canvas.rect(x, y_of(base + value), x + bar_w, y_of(base), series_color(j))
                    base += value
                else:
                    canvas.rect(x, y_of(value), x + bar_w * 0.9, zero, series_color(j))
        return canvas.pixels()
    step = (w - 2 * pad) / max(1, n - 1)
    for j, (_, values) in enumerate(series):
        xs = [pad + step * i for i in range(len(values))]
        ys = [y_of(v) for v in values]
        if variant == "step":
            sx, sy = [], []
            for i, (x, y) in enumerate(zip(xs, ys, strict=False)):
                if i:
                    sx.append(x)
                    sy.append(ys[i - 1])
                sx.append(x)
                sy.append(y)
            xs, ys = sx, sy
        elif variant == "natural" and len(xs) > 2:
            xs, ys = _smooth(xs, ys)
        color = series_color(j)
        if kind == "area" and len(xs) > 1:
            canvas.fill_under(xs, ys, zero, color, 0.28)
        for i in range(len(xs) - 1):
            canvas.line(xs[i], ys[i], xs[i + 1], ys[i + 1], color, 2.2)
        if len(values) <= 24 and variant != "step":
            for x, y in zip(
                [pad + step * i for i in range(len(values))], [y_of(v) for v in values], strict=False
            ):
                canvas.disk(x, y, 2.6, color)
    return canvas.pixels()


def _smooth(xs: list[float], ys: list[float], per_segment: int = 8) -> tuple[list[float], list[float]]:
    """Catmull-Rom through the points (the "natural" variant)."""
    out_x, out_y = [], []
    pts = list(zip(xs, ys, strict=False))
    for i in range(len(pts) - 1):
        p0 = pts[max(0, i - 1)]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[min(len(pts) - 1, i + 2)]
        for k in range(per_segment):
            t = k / per_segment
            t2, t3 = t * t, t * t * t
            for axis, out in ((0, out_x), (1, out_y)):
                out.append(
                    0.5
                    * (
                        2 * p1[axis]
                        + (-p0[axis] + p2[axis]) * t
                        + (2 * p0[axis] - 5 * p1[axis] + 4 * p2[axis] - p3[axis]) * t2
                        + (-p0[axis] + 3 * p1[axis] - 3 * p2[axis] + p3[axis]) * t3
                    )
                )
    out_x.append(xs[-1])
    out_y.append(ys[-1])
    return out_x, out_y


def scatter(datasets: list[tuple[str, list[tuple[float, float]]]], size: tuple[int, int]) -> np.ndarray:
    w, h = size
    pad = 10
    canvas = Canvas(w, h)
    _frame(canvas, w, h, pad)
    points = [p for _, pts in datasets for p in pts]
    if not points:
        return canvas.pixels()
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    for j, (_, pts) in enumerate(datasets):
        for x, y in pts:
            px = pad + (w - 2 * pad) * ((x - x0) / ((x1 - x0) or 1))
            py = pad + (h - 2 * pad) * (1 - (y - y0) / ((y1 - y0) or 1))
            canvas.disk(px, py, 3.2, series_color(j), 0.9)
    return canvas.pixels()


def radar(labels: list[Any], series: list[tuple[str, list[float]]], size: tuple[int, int]) -> np.ndarray:
    w, h = size
    canvas = Canvas(w, h)
    n = max(3, len(labels))
    cx, cy, r = w / 2, h / 2, min(w, h) / 2 - 8
    top = max([max(v) for _, v in series if v] + [1.0])
    angles = [2 * math.pi * i / n for i in range(n)]
    for ring in (0.25, 0.5, 0.75, 1.0):
        for i in range(n):
            a, b = angles[i], angles[(i + 1) % n]
            canvas.line(
                cx + r * ring * math.sin(a),
                cy - r * ring * math.cos(a),
                cx + r * ring * math.sin(b),
                cy - r * ring * math.cos(b),
                GRID,
                1.0,
                0.1,
            )
    for a in angles:
        canvas.line(cx, cy, cx + r * math.sin(a), cy - r * math.cos(a), GRID, 1.0, 0.1)
    for j, (_, values) in enumerate(series):
        pts = [
            (
                cx + r * (values[i] / top if i < len(values) else 0) * math.sin(a),
                cy - r * (values[i] / top if i < len(values) else 0) * math.cos(a),
            )
            for i, a in enumerate(angles)
        ]
        for i in range(n):
            (xa, ya), (xb, yb) = pts[i], pts[(i + 1) % n]
            canvas.line(xa, ya, xb, yb, series_color(j), 2.0)
        for x, y in pts:
            canvas.disk(x, y, 2.4, series_color(j))
    return canvas.pixels()


def pie(values: list[float], donut: bool, semicircle: bool, size: tuple[int, int]) -> np.ndarray:
    w, h = size
    canvas = Canvas(w, h)
    total = sum(v for v in values if v > 0) or 1.0
    r = min(w, h * (2 if semicircle else 1)) / 2 - 4
    cy = h * 0.72 if semicircle else h / 2
    start = 1.5 * math.pi if semicircle else 0.0
    sweep = math.pi if semicircle else 2 * math.pi
    angle = start
    for i, value in enumerate(values):
        if value <= 0:
            continue
        a1 = angle + sweep * value / total
        lo, hi = angle % (2 * math.pi), a1 % (2 * math.pi) or 2 * math.pi
        segments = [(lo, hi)] if lo < hi else [(lo, 2 * math.pi), (0.0, hi)]
        for a, b in segments:
            canvas.wedge(w / 2, cy, r, r * 0.58 if donut else 0.0, a, b, series_color(i))
        angle = a1
    return canvas.pixels()


def icon_tiles(key: tuple[Any, ...], render: Any, size: tuple[int, int]) -> list[int]:
    """Preview icons for a chart, cut into square tiles (Blender draws icons square).

    ``render()`` runs only when the data changed. A 2:1 chart becomes two tiles drawn side by side
    in an aligned row, so it keeps its shape instead of being letterboxed in one square.
    """
    global _previews
    if _previews is None:
        _previews = bpy.utils.previews.new()
    width, height = size
    tiles = max(1, round(width / height))  # 1 for the square charts the components draw
    name = hashlib.sha1(repr(key).encode()).hexdigest()
    names = [f"{name}.{i}" for i in range(tiles)]
    if all(n in _previews for n in names):
        return [int(_previews[n].icon_id) for n in names]
    pixels = render()
    side = pixels.shape[0]
    ids = []
    for i, tile_name in enumerate(names):
        tile = np.ascontiguousarray(pixels[:, i * side : (i + 1) * side])
        if tile.shape[1] < side:
            tile = np.pad(tile, ((0, 0), (0, side - tile.shape[1]), (0, 0)))
        preview = _previews.new(tile_name)
        preview.image_size = (side, side)
        preview.image_pixels_float = tile.ravel().tolist()
        ids.append(int(preview.icon_id))
    return ids


def draw_tiles(layout: Any, ids: list[int], width_px: float) -> None:
    """Draw chart tiles edge to edge, sized to the sidebar."""
    from .text import ui_scale

    row = layout.row(align=True)
    row.alignment = "CENTER"
    # template_icon's scale is in UI units (20 px at scale 1).
    unit = 20 * ui_scale()
    scale = max(3.0, min(9.0, (width_px - 40 * ui_scale()) / len(ids) / unit))
    for icon in ids:
        row.template_icon(icon_value=icon, scale=scale)


def register() -> None:
    global _previews
    _previews = bpy.utils.previews.new()


def unregister() -> None:
    global _previews
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
    _previews = None
