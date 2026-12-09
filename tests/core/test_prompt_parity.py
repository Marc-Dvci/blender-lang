"""Prompt parity against the reference implementation's generated system prompts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openui_lang.parser.prompt import generate_system_prompt

DATA = Path(__file__).resolve().parent / "data" / "prompts"
LIBRARY = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "openui-1.0" / "library.json").read_text(
        encoding="utf-8"
    )
)


def _names() -> list[str]:
    return sorted(p.name[: -len(".options.json")] for p in DATA.glob("*.options.json"))


@pytest.mark.parametrize("name", _names())
def test_prompt_parity(name: str) -> None:
    options = json.loads((DATA / f"{name}.options.json").read_text(encoding="utf-8"))
    expected = (DATA / f"{name}.txt").read_text(encoding="utf-8")
    assert generate_system_prompt({"library": LIBRARY, **options}) == expected
