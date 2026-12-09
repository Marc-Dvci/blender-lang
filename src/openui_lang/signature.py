"""Prompt signatures from JSON Schema dicts. Port of lang-core src/signature.ts.

Zod introspection becomes reading the schema dicts schema.py builds: private `$openui*` marks
carry the prompt names, action refs and optionality that JSON Schema itself cannot express.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._js import number_to_string
from .schema import (
    ACTION_REF_KEY,
    NULLABLE_KEY,
    OPTIONAL_KEY,
    PROMPT_NAME_KEY,
    SCHEMA_ID_KEY,
    Schema,
    is_reactive_schema,
)


def tag_schema_id(schema: Schema, id: str) -> None:
    """Name a shared prop type: signatures print the name, the library JSON schema $refs it."""
    schema[PROMPT_NAME_KEY] = id
    schema[SCHEMA_ID_KEY] = id


def tag_prompt_name(schema: Schema, id: str) -> None:
    """Name a schema in prompt signatures only, e.g. a component's props or `$variable`."""
    schema[PROMPT_NAME_KEY] = id


def action_ref(name: str, data: Schema) -> Schema:
    """`@Name` in prompt signatures, `$defs.Name` = data in the library JSON schema."""
    data[ACTION_REF_KEY] = name
    return data


def copy_schema_tags(source: Schema, to: Schema) -> None:
    """A cloned schema keeps its prompt name and action ref, not its tagSchemaId $defs name."""
    if PROMPT_NAME_KEY in source:
        to[PROMPT_NAME_KEY] = source[PROMPT_NAME_KEY]
    if ACTION_REF_KEY in source:
        to[ACTION_REF_KEY] = source[ACTION_REF_KEY]


def assert_v4_schema(schema: Any, component_name: str) -> None:
    if isinstance(schema, dict) and "_def" in schema and "_zod" not in schema:
        raise ValueError(
            f'[OpenUI] Component "{component_name}" was defined with a Zod 3 schema. '
            "OpenUI requires Zod 4 schemas. "
            'If you\'re on zod@3.25+, import from "zod/v4" instead of "zod". '
            "See: https://zod.dev/v4/versioning"
        )


def unwrap(schema: Any) -> Any:
    """Optional/nullable/default wrappers are marks on the dict itself, so nothing to peel."""
    return schema


def get_union_options(schema: Any) -> list[Any] | None:
    if isinstance(schema, dict):
        options = schema.get("anyOf")
        if isinstance(options, list):
            return options
    return None


def _is_optional_schema(schema: Any) -> bool:
    return isinstance(schema, dict) and (
        schema.get(OPTIONAL_KEY) is True or schema.get(NULLABLE_KEY) is True or "default" in schema
    )


def _is_array_schema(schema: Any) -> bool:
    return isinstance(schema, dict) and schema.get("type") == "array"


def _scalar_name(t: Any) -> str | None:
    if t == "string":
        return "string"
    if t in ("number", "integer"):
        return "number"
    if t == "boolean":
        return "boolean"
    return None


def resolve_type_annotation(schema: Any) -> str | None:
    """The type annotation for a schema field, `$binding<...>` when marked reactive."""
    base = resolve_base_type(schema)
    if base is None:
        return None
    return f"$binding<{base}>" if is_reactive_schema(schema) else base


def resolve_base_type(schema: Any) -> str | None:
    if not isinstance(schema, dict):
        return "any"
    action = schema.get(ACTION_REF_KEY)
    if isinstance(action, str):
        return f"@{action}"
    direct_id = schema.get(PROMPT_NAME_KEY)
    if isinstance(direct_id, str):
        return direct_id

    options = get_union_options(schema)
    if options is not None:
        names = [n for n in (resolve_type_annotation(o) for o in options) if n]
        if names:
            return " | ".join(names)

    t = schema.get("type")
    if isinstance(t, list):
        names = [n for n in (_scalar_name(x) for x in t) if n]
        if names:
            return " | ".join(names)

    if t == "array":
        inner = schema.get("items")
        if inner is None:
            return None
        inner_type = resolve_type_annotation(inner)
        if inner_type:
            is_union = get_union_options(inner) is not None or isinstance(inner.get("type"), list)
            return f"({inner_type})[]" if is_union else f"{inner_type}[]"
        return None

    if "enum" in schema:
        return " | ".join(f'"{v}"' for v in schema["enum"])
    if "const" in schema:
        v = schema["const"]
        return f'"{v}"' if isinstance(v, str) else _js_string_of(v)

    scalar = _scalar_name(t)
    if scalar:
        return scalar

    if t == "object" or "properties" in schema:
        if "properties" not in schema and "additionalProperties" in schema:
            key_type = resolve_type_annotation(schema.get("propertyNames")) or "string"
            value_type = resolve_type_annotation(schema.get("additionalProperties")) or "any"
            return f"Record<{key_type}, {value_type}>"
        props = schema.get("properties") or {}
        required = schema.get("required") or []
        fields = []
        for name, field in props.items():
            opt = "?" if _is_optional_schema(field) or name not in required else ""
            field_type = resolve_type_annotation(field)
            fields.append(f"{name}{opt}: {field_type}" if field_type else f"{name}{opt}")
        return "{" + ", ".join(fields) + "}"

    if "additionalProperties" in schema:
        key_type = resolve_type_annotation(schema.get("propertyNames")) or "string"
        value_type = resolve_type_annotation(schema.get("additionalProperties")) or "any"
        return f"Record<{key_type}, {value_type}>"

    # Unrecognized shapes read as `any` — safer than a bare param name.
    return "any"


def _js_string_of(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return number_to_string(v)
    return str(v)


@dataclass(slots=True)
class FieldInfo:
    name: str
    is_optional: bool
    is_array: bool
    type_annotation: str | None


def analyze_fields(shape: dict[str, Any], required: list[str] | None = None) -> list[FieldInfo]:
    req = required if required is not None else []
    return [
        FieldInfo(
            name=name,
            is_optional=_is_optional_schema(schema) or name not in req,
            is_array=_is_array_schema(schema),
            type_annotation=resolve_type_annotation(schema),
        )
        for name, schema in shape.items()
    ]


def build_signature(component_name: str, fields: list[FieldInfo]) -> str:
    params = []
    for f in fields:
        if f.type_annotation:
            params.append(f"{f.name}{'?' if f.is_optional else ''}: {f.type_annotation}")
        elif f.is_array:
            params.append(f"[{f.name}]{'?' if f.is_optional else ''}")
        else:
            params.append(f"{f.name}{'?' if f.is_optional else ''}")
    return f"{component_name}({', '.join(params)})"


def schema_signature(name: str, params: Schema, returns: Schema | None = None) -> str:
    """`Name(a: T, b?: U)`, plus ` → R` when a return type is declared. Key order is positional order."""
    shape = params.get("properties") or {}
    signature = build_signature(name, analyze_fields(shape, params.get("required")))
    type_str = resolve_type_annotation(returns) if returns is not None else None
    return f"{signature} → {type_str}" if type_str else signature
