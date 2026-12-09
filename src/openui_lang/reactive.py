"""Reactive schema marker. Port of lang-core src/reactive.ts."""

from __future__ import annotations

from .schema import Schema, is_reactive_schema, mark_reactive

__all__ = ["is_reactive_schema", "mark_reactive", "reactive"]


def reactive(schema: Schema) -> Schema:
    """Mark a schema prop as reactive so runtime evaluation keeps its `$binding`."""
    mark_reactive(schema)
    return schema
