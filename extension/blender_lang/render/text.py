"""Wrapped labels sized to the sidebar's width."""

from __future__ import annotations

from functools import lru_cache

import blf
import bpy

# Horizontal space a label loses to the panel's margins, its icon and the sidebar's tab strip
# (drawn inside the region when it has more than one tab), in pixels at scale 1.
_MARGIN = 58


def ui_scale() -> float:
    # Background mode (no window) reports 0.
    return float(bpy.context.preferences.system.ui_scale) or 1.0


@lru_cache(maxsize=4096)
def _text_width(text: str, size: int) -> float:
    blf.size(0, size)
    return float(blf.dimensions(0, text)[0])


def width(text: str) -> float:
    """How many pixels ``text`` takes in Blender's UI font."""
    return _text_width(str(text), max(8, round(11 * ui_scale())))


def wrap(text: str, width_px: float) -> list[str]:
    """Split ``text`` into lines that fit ``width_px`` with Blender's UI font."""
    size = max(8, round(11 * ui_scale()))
    usable = max(60.0, width_px - _MARGIN * ui_scale())
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        words = paragraph.split(" ")
        line = ""
        for word in words:
            candidate = f"{line} {word}" if line else word
            if _text_width(candidate, size) <= usable or not line:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def fits(text: str, width_px: float, extra: float = 0.0) -> bool:
    """Whether ``text`` fits on one line of ``width_px``, less ``extra`` (pixels at scale 1)."""
    size = max(8, round(11 * ui_scale()))
    return _text_width(str(text), size) <= width_px - (_MARGIN + extra) * ui_scale()


def label(
    layout: bpy.types.UILayout, text: str, width_px: float, icon: str = "NONE", dim: bool = False
) -> None:
    """A wrapped label; the icon goes on the first line only."""
    col = layout.column(align=True)
    col.active = not dim
    for i, line in enumerate(wrap(text, width_px)):
        col.label(text=line, icon=icon if i == 0 else "BLANK1" if icon != "NONE" else "NONE")


def format_value(value: object) -> str:
    """How a cell or metric value reads in a label."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return f"{int(value):,}"
        return f"{value:,.4g}" if abs(value) >= 1e6 else f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, list | tuple):
        return ", ".join(format_value(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}: {format_value(v)}" for k, v in value.items())
    return str(value)
