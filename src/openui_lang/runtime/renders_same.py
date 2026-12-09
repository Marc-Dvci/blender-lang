"""Render-equality of values. Port of lang-core src/runtime/renders-same.ts."""

from __future__ import annotations

from typing import Any

from .._js import object_is
from ..parser.types import is_element_node


def renders_same(a: Any, b: Any, depth: int = 0) -> bool:
    """True when two values render the same: plain data equal, elements compared on what a
    renderer reads (typeName, statementId, componentId, props). `partial` is skipped."""
    if object_is(a, b):
        return True
    if not isinstance(a, (dict, list)) or not isinstance(b, (dict, list)):
        return False
    # Deeper than any program builds, e.g. a cyclic value from a library function: re-render.
    if depth > 64:
        return False
    if isinstance(a, list):
        if not isinstance(b, list) or len(a) != len(b):
            return False
        return all(renders_same(x, y, depth + 1) for x, y in zip(a, b, strict=False))
    if isinstance(b, list):
        return False
    # Only real elements: plain data may have type: "element" too.
    if is_element_node(a) or is_element_node(b):
        return (
            is_element_node(a)
            and is_element_node(b)
            and a["typeName"] == b["typeName"]
            and a.get("statementId") == b.get("statementId")
            and a.get("componentId") == b.get("componentId")
            and renders_same(a["props"], b["props"], depth + 1)
        )
    # Same keys in the same order: components may iterate an object's keys.
    keys_a = list(a.keys())
    keys_b = list(b.keys())
    if keys_a != keys_b:
        return False
    return all(renders_same(a[k], b[k], depth + 1) for k in keys_a)
