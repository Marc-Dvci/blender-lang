"""Validation errors with hints. Port of lang-core src/parser/enrich-errors.ts."""

from __future__ import annotations

from typing import Any

from .types import LibraryJSONSchema, OpenUIError, ValidationError


def _build_signature_hint(component_name: str, schema: dict[str, Any] | None) -> str | None:
    if not schema or not isinstance(schema.get("properties"), dict):
        return None
    required = set(schema.get("required") or [])
    params = ", ".join(f"{k}*" if k in required else k for k in schema["properties"])
    return f"Signature: {component_name}({params}) — * marks required"


def enrich_errors(
    validation_errors: list[ValidationError],
    schema: LibraryJSONSchema,
    component_names: list[str],
) -> list[OpenUIError]:
    """Convert parser ValidationErrors into enriched OpenUIErrors with hints.

    Deprecated upstream: ValidationError.message is already self-sufficient; kept for parity.
    """
    out: list[OpenUIError] = []
    for ve in validation_errors:
        error: OpenUIError = {
            "source": "parser",
            "code": ve["code"],
            "message": ve["message"],
            "component": ve["component"],
        }
        if ve.get("statementId") is not None:
            error["statementId"] = ve["statementId"]
        if ve.get("path"):
            error["path"] = ve["path"]
        if ve.get("severity"):
            error["severity"] = ve["severity"]
        code = ve["code"]
        if code == "unknown-component" and component_names:
            error["hint"] = f"Available components: {', '.join(component_names)}"
        elif code in ("missing-required", "null-required"):
            hint = _build_signature_hint(ve["component"], (schema.get("$defs") or {}).get(ve["component"]))
            if hint is not None:
                error["hint"] = hint
        elif code == "inline-reserved":
            error["hint"] = f"Declare as a top-level statement: myVar = {ve['component']}(...)"
        out.append(error)
    return out
