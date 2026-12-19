"""Where each bar of a ``BarChart`` goes, as OpenUI's chart utilities place it (``stackGroups.ts`` and
``yDomain.ts`` in ``@openuidev/react-ui`` 0.20.7).

A *slot* is one bar of a category: the series it stacks, by index. ``stacked`` puts every series in one
slot. ``grouped`` gives each series its own slot, unless ``stackGroups`` names the same stack ID for
several series: those share one. Inside a slot of several series, positive values stack up from zero and
negative values stack down from it (Recharts' ``sign`` offset). Pure Python, so it is tested without
Blender.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from typing import Any

_NO_ID: Any = object()


def slots(names: Sequence[str], variant: str, stack_groups: Any) -> list[list[int]]:
    """The series of each bar slot, by index, as ``getBarSlots``.

    ``stack_groups`` maps a series name to a stack ID and is read only when the chart is not stacked.
    A series with no entry, or with an ID that is not a plain value, gets a slot of its own.
    """
    if not names:
        return []
    if variant == "stacked":
        return [list(range(len(names)))]
    groups = stack_groups if isinstance(stack_groups, dict) else {}
    out: list[list[int]] = []
    by_id: dict[Hashable, list[int]] = {}
    for index, name in enumerate(names):
        stack_id = groups.get(name, _NO_ID)
        shared = stack_id is not _NO_ID and isinstance(stack_id, Hashable)
        if shared and stack_id in by_id:
            by_id[stack_id].append(index)
            continue
        slot = [index]
        out.append(slot)
        if shared:
            by_id[stack_id] = slot
    return out


def segments(values: Sequence[float], slot: Sequence[int]) -> list[tuple[int, float, float]]:
    """The pieces of one bar as ``(series index, from, to)``, as ``getBarSegments``.

    A slot of one series is one piece from zero to its value. In a slot of several, positive values
    stack above zero and negative values below it, each in series order, and zeros draw nothing.
    """
    if len(slot) == 1:
        index = slot[0]
        return [(index, 0.0, _value(values, index))]
    out: list[tuple[int, float, float]] = []
    positive = negative = 0.0
    for index in slot:
        value = _value(values, index)
        if value > 0:
            out.append((index, positive, positive + value))
            positive += value
        elif value < 0:
            out.append((index, negative, negative + value))
            negative += value
    return out


def domain(series: Sequence[Sequence[float]], bar_slots: Sequence[Sequence[int]]) -> tuple[float, float]:
    """The value range the bars need, zero included, as ``computeYDomain`` for bar charts."""
    count = max((len(v) for v in series), default=0)
    bottom = top = 0.0
    for category in range(count):
        column = [v[category] if category < len(v) else 0.0 for v in series]
        for slot in bar_slots:
            for _, start, end in segments(column, slot):
                top = max(top, start, end)
                bottom = min(bottom, start, end)
    return bottom, top


def _value(values: Sequence[float], index: int) -> float:
    return float(values[index]) if index < len(values) else 0.0
