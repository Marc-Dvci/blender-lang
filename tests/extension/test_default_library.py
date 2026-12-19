"""OpenUI's default component library as Blender Lang ships it, against what the reference exported.

``tools/library-export/export.mjs`` writes the spec of ``openuiLibrary`` from ``@openuidev/react-ui``, its
prompt options, and the system prompt ``generateSystemPrompt`` makes from them. The Python port must
make the same prompt, byte for byte, from the same spec.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from openui_lang.parser.prompt import generate_system_prompt

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "extension" / "blender_lang" / "data"


def load(name: str) -> Any:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def test_the_port_writes_the_reference_system_prompt_for_the_default_library_byte_for_byte() -> None:
    expected = (DATA / "openui-system-prompt.txt").read_text(encoding="utf-8")
    prompt = generate_system_prompt(
        {"library": load("openui-library.spec.json"), "promptOptions": load("openui-prompt-options.json")}
    )
    assert prompt == expected


def test_the_shipped_library_is_react_ui_0_20_7_with_its_82_components() -> None:
    spec = load("openui-library.spec.json")
    assert len(spec["components"]) == 82
    assert set(spec["components"]) <= set(spec["schema"]["$defs"])  # every component has its schema
    # 0.20.4 (14 December 2026) gave BarChart per-series stack groups.
    assert spec["components"]["BarChart"]["signature"].endswith("stackGroups?: Record<string, string>)")
    package = json.loads((ROOT / "tools" / "library-export" / "package.json").read_text(encoding="utf-8"))
    assert package["dependencies"]["@openuidev/react-ui"] == "0.20.7"


def test_every_component_in_the_prompt_is_in_the_spec() -> None:
    prompt = (DATA / "openui-system-prompt.txt").read_text(encoding="utf-8")
    spec = load("openui-library.spec.json")
    named = set(re.findall(r"^([A-Z]\w*)\(", prompt, flags=re.MULTILINE))
    assert named and named <= set(spec["components"])
