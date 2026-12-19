"""Where the bars of a BarChart go: the cases of OpenUI's own ``stackGroups.test.ts`` and ``nullData.test.tsx``
(``@openuidev/react-ui`` 0.20.7), on ``render/bars.py``, which Blender Lang draws from."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "extension" / "blender_lang" / "render" / "bars.py"
spec = importlib.util.spec_from_file_location("blender_lang_bars", SOURCE)
assert spec and spec.loader
bars = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bars)

DEVICES = ["Desktop", "Android", "iOS"]


def test_series_with_the_same_id_share_a_slot_without_absorbing_ungrouped_series() -> None:
    # An empty string is an ID like any other.
    assert bars.slots(["Android", "Desktop", "iOS"], "grouped", {"Android": "", "iOS": ""}) == [[0, 2], [1]]


def test_signs_stack_apart_and_zeros_draw_nothing() -> None:
    values = [5, -2, 3, -4, 0, 0]
    assert bars.segments(values, range(6)) == [
        (0, 0, 5),
        (1, 0, -2),
        (2, 5, 8),
        (3, -2, -6),
    ]


def test_the_range_fits_each_visible_stack_rather_than_the_total_of_the_row() -> None:
    groups = {"Android": "mobile", "iOS": "mobile", "a": "other", "b": "other"}
    columns = {"Desktop": [11, 15], "Android": [10, -3], "iOS": [9, 2], "a": [-4, 9], "b": [-8, 8]}

    def range_of(names: list[str]) -> tuple[float, float]:
        return bars.domain([columns[n] for n in names], bars.slots(names, "grouped", groups))

    assert range_of(["Desktop", "Android", "iOS", "a", "b"]) == (-12, 19)
    assert range_of(["Desktop", "Android", "a", "b"]) == (-12, 17)


def test_mixed_stacks_share_a_slot_and_a_stacked_chart_ignores_stack_groups() -> None:
    groups = {"Android": "Desktop", "iOS": "Desktop"}
    assert bars.slots(DEVICES, "grouped", groups) == [[0], [1, 2]]
    assert bars.slots(DEVICES, "grouped", None) == [[0], [1], [2]]
    assert bars.slots(DEVICES, "stacked", groups) == bars.slots(DEVICES, "stacked", None) == [[0, 1, 2]]


@pytest.mark.parametrize("variant", ["", "None", "grouped"])
def test_any_variant_but_stacked_draws_grouped(variant: str) -> None:
    assert bars.slots(DEVICES, variant, None) == [[0], [1], [2]]
    assert bars.slots(DEVICES, variant, {"Android": "mobile", "iOS": "mobile"}) == [[0], [1, 2]]


def test_a_stacked_chart_stacks_by_sign() -> None:
    # One bar per category: 4 and 3 above zero, -5 below it.
    assert bars.segments([4, -5, 3], bars.slots(["a", "b", "c"], "stacked", None)[0]) == [
        (0, 0, 4),
        (1, 0, -5),
        (2, 4, 7),
    ]
    assert bars.domain([[4], [-5], [3]], [[0, 1, 2]]) == (-5, 7)


def test_a_bar_of_one_series_goes_from_zero_to_its_value() -> None:
    assert bars.segments([-3, 0], [0]) == [(0, 0, -3)]
    assert bars.segments([-3, 0], [1]) == [(1, 0, 0)]
    assert bars.domain([[-3, 2], [1, 6]], [[0], [1]]) == (-3, 6)


def test_unusable_stack_groups_leave_every_series_its_own_bar() -> None:
    assert bars.slots(DEVICES, "grouped", ["Android", "iOS"]) == [[0], [1], [2]]
    assert bars.slots(DEVICES, "grouped", "mobile") == [[0], [1], [2]]
    # An ID that is a list or an object matches nothing, as two objects never match in JavaScript.
    assert bars.slots(DEVICES, "grouped", {"Android": ["m"], "iOS": ["m"]}) == [[0], [1], [2]]


def test_a_series_shorter_than_the_labels_counts_as_zero_where_it_ends() -> None:
    assert bars.domain([[2, 9], [3]], [[0, 1]]) == (0, 9)
    assert bars.slots([], "grouped", None) == []
    assert bars.domain([], []) == (0, 0)
