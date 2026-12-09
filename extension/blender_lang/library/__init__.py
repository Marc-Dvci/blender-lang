"""The component library: OpenUI's default library plus the Blender group.

Pure data and ``json``: importable without Blender, so tests can check the merged spec and the
system prompt in plain Python.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from . import blender as blender_group

DATA = Path(__file__).resolve().parent.parent / "data"
CHILD_SLOTS = ("children", "content")


def load_data(name: str) -> Any:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def _type(prop: dict[str, Any]) -> str:
    kind = prop.get("type") or "any"
    if kind == "array":
        return _type(prop.get("items") or {}) + "[]"
    if kind == "object":
        return "Record<string, any>"
    return str(kind)


def _signature(name: str, schema: dict[str, Any]) -> str:
    """A component signature in the prompt's format, e.g. ``Prop(path: string, label?: string)``."""
    required = set(schema.get("required") or [])
    parts = []
    for key, prop in (schema.get("properties") or {}).items():
        parts.append(f"{key}{'' if key in required else '?'}: {_type(prop)}")
    return f"{name}({', '.join(parts)})"


@cache
def library_spec() -> dict[str, Any]:
    """OpenUI's default library spec, unchanged, plus the Blender group."""
    spec = load_data("openui-library.spec.json")
    defs = spec["schema"]["$defs"]
    new_refs = [{"$ref": f"#/$defs/{name}"} for name in blender_group.COMPONENTS]
    for name, schema in blender_group.COMPONENTS.items():
        defs[name] = schema
        spec["schema"]["properties"][name] = {"$ref": f"#/$defs/{name}"}
        spec["components"][name] = {
            "signature": _signature(name, schema),
            "description": schema["description"],
        }
    # Blender components may go wherever the default library takes a list of content components.
    for name, schema in defs.items():
        if name in blender_group.COMPONENTS:
            continue
        for slot in CHILD_SLOTS:
            items = (schema.get("properties") or {}).get(slot, {}).get("items") or {}
            while items.get("type") == "array":  # Carousel takes slides: lists of components
                items = items.get("items") or {}
            union = items.get("anyOf")
            if isinstance(union, list) and union and all("$ref" in u for u in union):
                union.extend(new_refs)
                component = spec["components"][name]
                component["signature"] = component["signature"].replace(
                    ")[]", " | " + " | ".join(blender_group.COMPONENTS) + ")[]", 1
                )
    spec["schema"]["actions"] = {**(spec["schema"].get("actions") or {}), **blender_group.ACTIONS}
    spec["actions"] = {
        **(spec.get("actions") or {}),
        **{
            name: {"signature": _signature(name, action["params"]), "description": action["description"]}
            for name, action in blender_group.ACTIONS.items()
        },
    }
    spec["componentGroups"] = [*spec.get("componentGroups", []), blender_group.GROUP]
    return spec
