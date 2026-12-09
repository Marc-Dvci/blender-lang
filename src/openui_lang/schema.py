"""JSON Schema builders standing in for Zod. Port of the Zod usage in lang-core.

Each builder returns the JSON Schema dict Zod v4's `toJSONSchema` (output mode, draft 2020-12)
emits for the equivalent Zod type. Private `$openui*` keys carry what JSON Schema cannot express
(optionality, reactive marks, prompt names); `to_json_schema` strips them.
"""

from __future__ import annotations

from typing import Any

Schema = dict[str, Any]

OPTIONAL_KEY = "$openuiOptional"
NULLABLE_KEY = "$openuiNullable"
REACTIVE_KEY = "$openuiReactive"
PROMPT_NAME_KEY = "$openuiPromptName"
SCHEMA_ID_KEY = "$openuiSchemaId"
ACTION_REF_KEY = "$openuiActionRef"
# An optional wrapper is transparent in JSON: it serializes as its inner schema (zod's rule).
INNER_KEY = "$openuiInner"

_PRIVATE_KEYS = frozenset(
    [OPTIONAL_KEY, NULLABLE_KEY, REACTIVE_KEY, PROMPT_NAME_KEY, SCHEMA_ID_KEY, ACTION_REF_KEY, INNER_KEY]
)


def string() -> Schema:
    return {"type": "string"}


def number() -> Schema:
    return {"type": "number"}


def boolean() -> Schema:
    return {"type": "boolean"}


def enum_(*values: str | float) -> Schema:
    out: Schema = {}
    if values and all(isinstance(v, str) for v in values):
        out["type"] = "string"
    elif values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        out["type"] = "number"
    out["enum"] = list(values)
    return out


def literal(value: str | float | bool) -> Schema:
    if isinstance(value, bool):
        return {"type": "boolean", "const": value}
    if isinstance(value, str):
        return {"type": "string", "const": value}
    return {"type": "number", "const": value}


def array(item: Schema) -> Schema:
    return {"type": "array", "items": item}


def object_(props: dict[str, Schema], required: list[str] | None = None) -> Schema:
    """Positional argument order is the key order of `props`, as in TS.

    Without an explicit `required`, keys marked optional are omitted from it (zod's rule).
    """
    if required is None:
        required = [k for k, v in props.items() if not v.get(OPTIONAL_KEY)]
    out: Schema = {"type": "object", "properties": dict(props)}
    if required:
        out["required"] = list(required)
    out["additionalProperties"] = False
    return out


def optional(s: Schema) -> Schema:
    return {**s, OPTIONAL_KEY: True, INNER_KEY: s}


def nullable(s: Schema) -> Schema:
    # zod compacts an anyOf of bare types into a type union.
    if set(s.keys()) == {"type"} and isinstance(s["type"], str):
        return {"type": [s["type"], "null"], NULLABLE_KEY: True}
    return {"anyOf": [s, {"type": "null"}], NULLABLE_KEY: True}


def union(*options: Schema) -> Schema:
    if options and all(set(o.keys()) == {"type"} and isinstance(o["type"], str) for o in options):
        return {"type": [o["type"] for o in options]}
    return {"anyOf": list(options)}


def any_() -> Schema:
    return {}


def record_(key: Schema, value: Schema) -> Schema:
    return {"type": "object", "propertyNames": key, "additionalProperties": value}


def default_(s: Schema, value: Any) -> Schema:
    return {**s, "default": value}


def describe(s: Schema, text: str) -> Schema:
    return {**s, "description": text}


def ref(component: Any) -> Schema:
    """A component's schema for use in parent props (`array(ref(Child))`); hoisted to a $ref by name."""
    return component.ref  # type: ignore[no-any-return]


def mark_reactive(s: Schema) -> None:
    """Mark a schema prop as reactive so evaluation keeps its `$binding` (port of reactive.ts)."""
    s[REACTIVE_KEY] = True


def is_reactive_schema(s: Any) -> bool:
    return isinstance(s, dict) and s.get(REACTIVE_KEY) is True


def to_json_schema(value: Any) -> Any:
    """A deep copy with the private `$openui*` marks stripped, ready to serialize as JSON Schema."""
    if isinstance(value, dict):
        return {k: to_json_schema(v) for k, v in value.items() if k not in _PRIVATE_KEYS}
    if isinstance(value, list):
        return [to_json_schema(v) for v in value]
    return value
