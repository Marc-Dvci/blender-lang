"""Library functions for the evaluator. Port of lang-core src/runtime/renderer/functions.ts."""

from __future__ import annotations

from typing import Any

from ...parser.types import LibraryJSONSchema
from ..evaluator import RuntimeFunction


def library_functions(
    schema: LibraryJSONSchema, functions: dict[str, Any] | None
) -> dict[str, RuntimeFunction]:
    """The schema's function entries plus each implementation, for the evaluator."""
    out: dict[str, RuntimeFunction] = {}
    for name, s in (schema.get("functions") or {}).items():
        # A hand-built library may list a function in its schema without an implementation.
        defn = (functions or {}).get(name)
        fn = getattr(defn, "fn", None)
        if fn is not None:
            out[name] = RuntimeFunction(
                params=s["params"], fn=fn, returns=s.get("returns"), description=s.get("description")
            )
    return out
