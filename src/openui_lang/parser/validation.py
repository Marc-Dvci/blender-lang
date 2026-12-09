"""Schema validation and error reporting. Port of lang-core src/parser/validation.ts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .._js import UNDEFINED, is_nullish, js_type, js_typeof, json_stringify
from .ast import is_ast_node
from .types import MaterializeCtx, ParamDef, ValidationError, is_element_node

# Invalid-value marker (TS uses a unique symbol).
INVALID = object()

_SCALAR_TYPEOFS = ("string", "number", "boolean")


def _js_type(value: Any) -> str:
    return js_type(value)


def _ref_name(s: dict[str, Any]) -> str | None:
    ref = s.get("$ref")
    return ref.split("/")[-1] if isinstance(ref, str) else None


def _is_composite_schema(s: dict[str, Any]) -> bool:
    return "$ref" in s or "anyOf" in s or "oneOf" in s or "allOf" in s


@dataclass(slots=True)
class ScalarTypeInfo:
    expected_type: str | None = None
    enum_values: list[Any] | None = None


def get_scalar_type_info(s: dict[str, Any]) -> ScalarTypeInfo:
    if isinstance(s.get("enum"), list):
        return ScalarTypeInfo(enum_values=s["enum"])
    if "const" in s:
        return ScalarTypeInfo(enum_values=[s["const"]])
    t = s.get("type")
    if t == "string":
        return ScalarTypeInfo(expected_type="string")
    if t in ("number", "integer"):
        return ScalarTypeInfo(expected_type="number")
    if t == "boolean":
        return ScalarTypeInfo(expected_type="boolean")
    return ScalarTypeInfo()


def get_schema_default_value(property: Any) -> Any:
    """The schema fragment's `default`, or UNDEFINED when it carries none."""
    if not isinstance(property, dict):
        return UNDEFINED
    return property.get("default", UNDEFINED)


def get_type_from_schema(property: Any) -> str | None:
    if not isinstance(property, dict):
        return None
    ref = _ref_name(property)
    if ref:
        return ref
    leaf = get_scalar_type_info(property)
    if leaf.enum_values is not None:
        return "|".join(json_stringify(v) or "null" for v in leaf.enum_values)
    if leaf.expected_type:
        return leaf.expected_type
    t = property.get("type")
    return t if isinstance(t, str) else None


def build_params_signature(component: str, params: list[ParamDef]) -> str:
    """`Header(title*: string, variant: "a"|"b")` — * marks required, positional order kept."""
    rendered = []
    for p in params:
        type_str = get_type_from_schema(p.get("schema"))
        marked = f"{p['name']}*" if p["required"] else p["name"]
        rendered.append(f"{marked}: {type_str}" if type_str else marked)
    return f"{component}({', '.join(rendered)})"


def _same_value_zero(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and not isinstance(a, bool) and isinstance(b, (int, float)):
        if isinstance(b, bool):
            return False
        return a == b or (a != a and b != b)  # NaN matches NaN
    if isinstance(a, bool) and isinstance(b, bool):
        return a is b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return a is b


def _check_type_mismatch(value: Any, info: ScalarTypeInfo) -> dict[str, str] | None:
    actual = js_typeof(value)
    if info.enum_values is not None:
        if actual not in _SCALAR_TYPEOFS:
            return None
        if any(_same_value_zero(v, value) for v in info.enum_values):
            return None
        return {
            "expected": "one of [" + ", ".join(json_stringify(v) or "null" for v in info.enum_values) + "]",
            "actual": json_stringify(value) or "null",
        }
    if info.expected_type and info.expected_type != actual:
        return {"expected": info.expected_type, "actual": _js_type(value)}
    return None


def _validation_message(component: str, path: str, issue: dict[str, Any]) -> str:
    code = issue["code"]
    if code == "type-mismatch":
        return f'field "{path}" expects {issue["expected"]} but got {issue["actual"]}'
    if code == "missing-required":
        sig = f" — signature: {issue['signature']}" if issue.get("signature") else ""
        return f'missing required field "{path}"{sig}'
    if code == "null-required":
        sig = f" — signature: {issue['signature']}" if issue.get("signature") else ""
        return f'required field "{path}" cannot be null{sig}'
    if code == "unknown-component":
        available = issue.get("available")
        suffix = f". Available components: {', '.join(available)}" if available else ""
        return f'Unknown component "{component}" — not found in catalog or builtins{suffix}'
    if code == "inline-reserved":
        return f"{component}() must be declared as a top-level statement, not used inline as a value"
    if code == "excess-args":
        return (
            f"{component} takes {issue['declared']} arg(s), got {issue['got']} "
            f"({issue['got'] - issue['declared']} excess dropped)"
        )
    if code == "unknown-function":
        return f'Unknown function "@{component}": not a built-in or action step. The call evaluates to null'
    if code == "query-cycle":
        return (
            f"Queries {', '.join(issue['cycle'])} read each other's results, "
            "so none of them can run first. They do not run"
        )
    if code == "no-root":
        reason = issue["reason"]
        if reason == "not-component":
            return "root does not evaluate to a component"
        if reason == "fallback":
            return (
                f"No root statement. Rendering the first statement that calls the root component {component}"
            )
        if component:
            return f"No root statement, and no statement calls the root component {component}"
        return "No root statement"
    raise ValueError(f"unknown validation issue {code}")


def push_validation_issue(ctx: MaterializeCtx, component: str, path: str, issue: dict[str, Any]) -> None:
    error: ValidationError = {
        "code": issue["code"],
        "component": component,
        "path": path,
        "message": _validation_message(component, path, issue),
    }
    if ctx.current_statement_id is not None:
        error["statementId"] = ctx.current_statement_id
    if issue["code"] == "no-root" and issue.get("reason") == "fallback":
        error["severity"] = "warning"
    ctx.errors.append(error)


def resolve_invalid_value(required: bool, default_value: Any) -> Any:
    """invalid value: default 5 -> 5; no default -> INVALID if required, else UNDEFINED (omit)."""
    if default_value is not UNDEFINED:
        return default_value
    return INVALID if required else UNDEFINED


def _validate_element_position(
    element: dict[str, Any], s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx
) -> bool:
    if _is_composite_schema(s):
        return False
    if isinstance(s.get("type"), str) or isinstance(s.get("enum"), list) or "const" in s:
        push_validation_issue(
            ctx,
            component,
            path,
            {
                "code": "type-mismatch",
                "expected": s["type"] if isinstance(s.get("type"), str) else "a literal value",
                "actual": f'component "{element["typeName"]}"',
            },
        )
        return True
    return False


def _slot_ref_names(s: dict[str, Any]) -> list[str | None]:
    options = s.get("anyOf")
    if options is None:
        options = s.get("oneOf")
    if options is None:
        options = [s]
    return [_ref_name(o) if isinstance(o, dict) else None for o in options]


def _is_only_component_slot(s: dict[str, Any], ctx: MaterializeCtx) -> bool:
    names = _slot_ref_names(s)
    return bool(names) and all(n is not None and ctx.cat is not None and n in ctx.cat for n in names)


def _validate_object_value(
    value: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx
) -> Any:
    if not isinstance(value, dict):
        push_validation_issue(
            ctx, component, path, {"code": "type-mismatch", "expected": "object", "actual": _js_type(value)}
        )
        return INVALID
    obj = value
    out: dict[str, Any] | None = None
    props = s.get("properties")
    props = props if isinstance(props, dict) else {}
    required = s.get("required")
    required = required if isinstance(required, list) else []
    invalid = False
    # Structural checks are streaming-sensitive — only run on complete input.
    if not ctx.partial:
        for key in required:
            present = key in obj
            if not present or is_nullish(obj[key]):
                fallback = get_schema_default_value(props.get(key))
                if fallback is not UNDEFINED:
                    if out is None:
                        out = dict(obj)
                    out[key] = fallback
                    continue
                push_validation_issue(
                    ctx,
                    component,
                    f"{path}/{key}",
                    {"code": "null-required" if present else "missing-required"},
                )
                invalid = True
    for key in props:
        if key not in obj:
            continue
        sub = props[key]
        nxt = validate_schema_value(obj[key], sub, component, f"{path}/{key}", ctx)
        if nxt is INVALID:
            nxt = resolve_invalid_value(key in required, get_schema_default_value(sub))
            if nxt is INVALID:
                invalid = True
                continue
        if nxt is obj[key]:
            continue
        if out is None:
            out = dict(obj)
        if nxt is UNDEFINED:
            del out[key]
        else:
            out[key] = nxt
    if invalid:
        return INVALID
    return out if out is not None else obj


def _validate_array_value(
    value: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx
) -> Any:
    if not isinstance(value, list):
        push_validation_issue(
            ctx, component, path, {"code": "type-mismatch", "expected": "array", "actual": _js_type(value)}
        )
        return INVALID
    items = s.get("items")
    if not isinstance(items, dict):
        return value
    out: list[Any] | None = None
    for i, item in enumerate(value):
        nxt = validate_schema_value(item, items, component, f"{path}/{i}", ctx)
        if nxt is not item and out is None:
            out = value[:i]
        if out is not None and nxt is not INVALID:
            out.append(nxt)
    return out if out is not None else value


def _validate_leaf_value(
    value: Any, s: dict[str, Any], component: str, path: str, ctx: MaterializeCtx
) -> bool:
    leaf = get_scalar_type_info(s)
    if leaf.expected_type is None and leaf.enum_values is None:
        return False
    # Enum membership defers while streaming; scalar type checks stay on.
    if leaf.enum_values is not None and ctx.partial:
        return False
    mismatch = _check_type_mismatch(value, leaf)
    if mismatch:
        push_validation_issue(ctx, component, path, {"code": "type-mismatch", **mismatch})
        return True
    return False


def validate_schema_value(value: Any, schema: Any, component: str, path: str, ctx: MaterializeCtx) -> Any:
    """Recursively validate a materialized value against a JSON Schema fragment.

    Reports every violation, then applies the edge rule at each recursion: schema default →
    substitute; required edge → INVALID; optional edge → UNDEFINED (prune). Array items prune.
    Never mutates: returns the value itself when unchanged, a cleaned copy, or INVALID.
    """
    if not isinstance(schema, dict):
        return value
    if is_nullish(value):
        return value
    if is_ast_node(value):
        return value
    if is_element_node(value):
        return INVALID if _validate_element_position(value, schema, component, path, ctx) else value
    if _is_composite_schema(schema):
        if not _is_only_component_slot(schema, ctx):
            return value
        actual = (
            "array"
            if isinstance(value, list)
            else "plain object"
            if isinstance(value, dict)
            else js_typeof(value)
        )
        push_validation_issue(
            ctx,
            component,
            path,
            {
                "code": "type-mismatch",
                "expected": " | ".join(n or "" for n in _slot_ref_names(schema)),
                "actual": actual,
            },
        )
        return INVALID
    t = schema.get("type")
    if t == "object":
        return _validate_object_value(value, schema, component, path, ctx)
    if t == "array":
        return _validate_array_value(value, schema, component, path, ctx)
    return INVALID if _validate_leaf_value(value, schema, component, path, ctx) else value
