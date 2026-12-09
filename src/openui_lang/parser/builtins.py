"""Built-in functions and action steps, and reserved calls. Port of lang-core src/parser/builtins.ts."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cmp_to_key
from typing import Any

from .._js import (
    UNDEFINED,
    is_nullish,
    js_get,
    js_num,
    js_round,
    js_string,
    locale_compare,
    loose_equals,
    string_to_number,
    to_number,
)
from ..functions import define_action  # noqa: F401  (re-exported for step definitions)
from ..schema import Schema, any_, array, enum_, literal, number, object_, optional, record_, string, union
from ..signature import action_ref, tag_prompt_name
from .types import CallDef, ParamMap

__all__ = [
    "ACTION_DEFS",
    "ACTION_STEPS",
    "BUILTINS",
    "BUILTIN_CALLS",
    "BUILTIN_STEPS",
    "RESERVED_CALLS",
    "action",
    "define_action",
    "get_call_defs",
    "is_builtin",
    "is_reserved_call",
    "is_step",
    "steps",
    "to_number",
]


def _string_or_empty(v: Any) -> str:
    return "" if is_nullish(v) else js_string(v)


def _resolve_field(obj: Any, path: str) -> Any:
    """Resolve a field path on a value; dot-paths walk nested objects. Missing reads are undefined."""
    if not path or is_nullish(obj):
        return UNDEFINED
    if "." not in path:
        return js_get(obj, path)
    cur = obj
    for part in path.split("."):
        if is_nullish(cur):
            return UNDEFINED
        cur = js_get(cur, part)
    return cur


def _is_numeric(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    return isinstance(v, str) and v != "" and not math.isnan(string_to_number(v))


def _sum_of(arr: list[Any]) -> float:
    total = 0.0
    for item in arr:
        total += to_number(item)
    return total


def _elementwise(value: Any, fn: Callable[[float], float]) -> Any:
    """Apply a numeric function to a number, or to each element of a list (nested lists too)."""
    if isinstance(value, list):
        return [_elementwise(item, fn) for item in value]
    return js_num(fn(to_number(value)))


def _sort(array_value: Any, field: Any, direction: Any) -> Any:
    if not isinstance(array_value, list):
        return array_value
    f = _string_or_empty(field)
    desc = _string_or_empty("asc" if is_nullish(direction) else direction) == "desc"

    def cmp(a: Any, b: Any) -> int:
        av = _resolve_field(a, f) if f else a
        bv = _resolve_field(b, f) if f else b
        if _is_numeric(av) and _is_numeric(bv):
            diff = to_number(av) - to_number(bv)
            result = (diff > 0) - (diff < 0)
        else:
            result = locale_compare(_string_or_empty(av), _string_or_empty(bv))
        return -result if desc else result

    return sorted(array_value, key=cmp_to_key(cmp))


def _filter(array_value: Any, field: Any, operator: Any, value: Any) -> list[Any]:
    if not isinstance(array_value, list):
        return []
    f = _string_or_empty(field)
    o = _string_or_empty("==" if is_nullish(operator) else operator)

    def keep(item: Any) -> bool:
        v = _resolve_field(item, f) if f else item
        if o == "==":
            return loose_equals(v, value)
        if o == "!=":
            return not loose_equals(v, value)
        if o == ">":
            return to_number(v) > to_number(value)
        if o == "<":
            return to_number(v) < to_number(value)
        if o == ">=":
            return to_number(v) >= to_number(value)
        if o == "<=":
            return to_number(v) <= to_number(value)
        if o == "contains":
            return _string_or_empty(value) in _string_or_empty(v)
        return False

    return [item for item in array_value if keep(item)]


def _round(number_value: Any, decimals: Any) -> Any:
    d = to_number(decimals) if not is_nullish(decimals) else 0.0
    factor = 10.0**d
    return _elementwise(number_value, lambda n: js_round(n * factor) / factor)


def _first(arr: Any) -> Any:
    if isinstance(arr, list) and arr:
        return None if is_nullish(arr[0]) else arr[0]
    return None


def _last(arr: Any) -> Any:
    if isinstance(arr, list) and arr:
        return None if is_nullish(arr[-1]) else arr[-1]
    return None


def _extreme(arr: Any, pick: Callable[[list[float]], float], zero_sign: float) -> Any:
    if isinstance(arr, list) and arr:
        vals = [to_number(x) for x in arr]
        m = pick(vals)
        # Math.min(-0, 0) is -0; Math.max(-0, 0) is 0.
        if m == 0 and any(math.copysign(1.0, v) == zero_sign for v in vals if v == 0):
            m = math.copysign(0.0, zero_sign)
        return js_num(m)
    return 0


def _min(arr: Any) -> Any:
    return _extreme(arr, min, -1.0)


def _max(arr: Any) -> Any:
    return _extreme(arr, max, 1.0)


@dataclass(slots=True)
class BuiltinFunction:
    name: str
    description: str
    params: Schema
    returns: Schema | None = None
    fn: Callable[[dict[str, Any]], Any] | None = None
    lazy: bool = False


def _array_param() -> Schema:
    return object_({"array": array(any_())})


def _numbers_param() -> Schema:
    return object_({"numbers": array(number())})


def _number_or_list() -> Schema:
    return union(number(), array(number()))


_BUILTIN_LIST: list[BuiltinFunction] = [
    BuiltinFunction(
        name="Count",
        description="Returns array length",
        params=_array_param(),
        returns=number(),
        fn=lambda a: len(a["array"]) if isinstance(a.get("array"), list) else 0,
    ),
    BuiltinFunction(
        name="First",
        description="Returns first element of array",
        params=_array_param(),
        returns=any_(),
        fn=lambda a: _first(a.get("array")),
    ),
    BuiltinFunction(
        name="Last",
        description="Returns last element of array",
        params=_array_param(),
        returns=any_(),
        fn=lambda a: _last(a.get("array")),
    ),
    BuiltinFunction(
        name="Sum",
        description="Sum of numeric array",
        params=_numbers_param(),
        returns=number(),
        fn=lambda a: js_num(_sum_of(a["numbers"])) if isinstance(a.get("numbers"), list) else 0,
    ),
    BuiltinFunction(
        name="Avg",
        description="Average of numeric array",
        params=_numbers_param(),
        returns=number(),
        fn=lambda a: (
            js_num(_sum_of(a["numbers"]) / len(a["numbers"]))
            if isinstance(a.get("numbers"), list) and a["numbers"]
            else 0
        ),
    ),
    BuiltinFunction(
        name="Min",
        description="Minimum value in array",
        params=_numbers_param(),
        returns=number(),
        fn=lambda a: _min(a.get("numbers")),
    ),
    BuiltinFunction(
        name="Max",
        description="Maximum value in array",
        params=_numbers_param(),
        returns=number(),
        fn=lambda a: _max(a.get("numbers")),
    ),
    BuiltinFunction(
        name="Sort",
        description='Sort array by field. Direction: "asc" (default) or "desc"',
        params=object_(
            {
                "array": array(any_()),
                "field": string(),
                "direction": optional(enum_("asc", "desc")),
            }
        ),
        returns=array(any_()),
        fn=lambda a: _sort(a.get("array"), a.get("field"), a.get("direction")),
    ),
    BuiltinFunction(
        name="Filter",
        description="Filter array by field value",
        params=object_(
            {
                "array": array(any_()),
                "field": string(),
                "operator": enum_("==", "!=", ">", "<", ">=", "<=", "contains"),
                "value": any_(),
            }
        ),
        returns=array(any_()),
        fn=lambda a: _filter(a.get("array"), a.get("field"), a.get("operator"), a.get("value")),
    ),
    BuiltinFunction(
        name="Round",
        description="Round to N decimal places (default 0)",
        params=object_({"number": _number_or_list(), "decimals": optional(number())}),
        returns=_number_or_list(),
        fn=lambda a: _round(a.get("number"), a.get("decimals")),
    ),
    BuiltinFunction(
        name="Abs",
        description="Absolute value",
        params=object_({"number": _number_or_list()}),
        returns=_number_or_list(),
        fn=lambda a: _elementwise(a.get("number"), abs),
    ),
    BuiltinFunction(
        name="Floor",
        description="Round down to nearest integer",
        params=object_({"number": _number_or_list()}),
        returns=_number_or_list(),
        fn=lambda a: _elementwise(a.get("number"), math.floor),
    ),
    BuiltinFunction(
        name="Ceil",
        description="Round up to nearest integer",
        params=object_({"number": _number_or_list()}),
        returns=_number_or_list(),
        fn=lambda a: _elementwise(a.get("number"), math.ceil),
    ),
    BuiltinFunction(
        name="Each",
        description=(
            "Evaluate template for each element. varName is the loop variable — use it ONLY inside "
            "the template expression (inline). Do NOT create a separate statement for the template."
        ),
        params=object_({"array": array(any_()), "varName": string(), "template": any_()}),
        lazy=True,
    ),
]

BUILTINS: dict[str, BuiltinFunction] = {b.name: b for b in _BUILTIN_LIST}

# Parser-level action step names → runtime step type values. Single source of truth.
ACTION_STEPS = {
    "Run": "run",
    "ToAssistant": "continue_conversation",
    "OpenUrl": "open_url",
    "Set": "set",
    "Reset": "reset",
}


def _named(id: str) -> Schema:
    """A schema that only names its type in prompt signatures, e.g. `$variable`."""
    schema = any_()
    tag_prompt_name(schema, id)
    return schema


def _open_url_data() -> Schema:
    return object_({"type": literal("open_url"), "url": string()})


def _to_assistant_data() -> Schema:
    return object_({"type": literal("continue_conversation"), "context": optional(string())})


_ACTION_SCHEMA = union(
    _open_url_data(),
    _to_assistant_data(),
    object_({"type": string(), "params": optional(record_(string(), any_()))}),
)
tag_prompt_name(_ACTION_SCHEMA, "ActionExpression")


def action() -> Schema:
    """A component's action prop schema, tagged ActionExpression. The same schema on every call."""
    return _ACTION_SCHEMA


@dataclass(slots=True)
class StepRef:
    ref: Schema


steps: dict[str, StepRef] = {
    "OpenUrl": StepRef(action_ref("OpenUrl", _open_url_data())),
    "ToAssistant": StepRef(action_ref("ToAssistant", _to_assistant_data())),
}

ACTION_DEFS: dict[str, Schema] = {
    "ActionExpression": _ACTION_SCHEMA,
    "OpenUrl": steps["OpenUrl"].ref,
    "ToAssistant": steps["ToAssistant"].ref,
}


@dataclass(slots=True)
class BuiltinStep:
    name: str
    description: str
    params: Schema
    ref: Schema | None = None
    step: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    lazy: bool = False


def _to_assistant_step(args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": ACTION_STEPS["ToAssistant"],
        "message": _string_or_empty(args.get("message")),
    }
    context = args.get("context")
    if not is_nullish(context):
        out["context"] = context
    return out


_BUILTIN_STEP_LIST: list[BuiltinStep] = [
    BuiltinStep(
        name="Run",
        description="Execute a Mutation or re-fetch a Query (ref must be a declared Query/Mutation)",
        params=object_({"ref": _named("Query | Mutation")}),
        lazy=True,
    ),
    BuiltinStep(
        name="ToAssistant",
        description=(
            'Send a message to the assistant (for conversational buttons like "Tell me more", '
            '"Explain this"). The optional context is any value (object, array, string, number) '
            'passed to the assistant as hidden data, e.g. @ToAssistant("Show details", {orderId: 42})'
        ),
        params=object_({"message": string(), "context": optional(any_())}),
        ref=steps["ToAssistant"].ref,
        step=_to_assistant_step,
    ),
    BuiltinStep(
        name="OpenUrl",
        description="Navigate to a URL",
        params=object_({"url": string()}),
        ref=steps["OpenUrl"].ref,
        step=lambda a: {"type": ACTION_STEPS["OpenUrl"], "url": _string_or_empty(a.get("url"))},
    ),
    BuiltinStep(
        name="Set",
        description="Set a $variable to a specific value",
        params=object_({"variable": _named("$variable"), "value": any_()}),
        lazy=True,
    ),
    BuiltinStep(
        name="Reset",
        description=(
            "Reset $variables to their declared defaults; pass several to reset each "
            '(e.g. @Reset($title, $priority) restores $title="" and $priority="medium")'
        ),
        params=object_({"variable": _named("$variable")}),
        lazy=True,
    ),
]

BUILTIN_STEPS: dict[str, BuiltinStep] = {s.name: s for s in _BUILTIN_STEP_LIST}


def _call_def(kind: str, params: Schema, lazy: bool) -> CallDef:
    out: CallDef = {
        "kind": kind,
        "params": [{"name": name, "required": False} for name in params.get("properties", {})],
        "builtin": True,
    }
    if lazy:
        out["lazy"] = True
    return out


def _builtin_calls() -> dict[str, CallDef]:
    calls: dict[str, CallDef] = {}
    for b in _BUILTIN_LIST:
        calls[b.name] = _call_def("function", b.params, b.lazy)
    for s in _BUILTIN_STEP_LIST:
        calls[s.name] = _call_def("action", s.params, s.lazy)
    calls["Action"] = {
        "kind": "action",
        "params": [{"name": "steps", "required": True}],
        "builtin": True,
        "lazy": True,
    }
    return calls


BUILTIN_CALLS: dict[str, CallDef] = _builtin_calls()


def get_call_defs(cat: ParamMap | None) -> dict[str, CallDef]:
    if cat is not None and cat.call_defs is not None:
        return cat.call_defs
    return BUILTIN_CALLS


def is_builtin(name: str) -> bool:
    """True for a built-in function, step, or Action (not a component)."""
    return name in BUILTIN_CALLS


def is_step(name: str, actions: dict[str, Any] | None = None) -> bool:
    """True for a step call: a built-in step, Action, or one of `actions`."""
    defn = BUILTIN_CALLS.get(name)
    return (defn is not None and defn.get("kind") == "action") or (actions is not None and name in actions)


RESERVED_CALLS = {"Query": "Query", "Mutation": "Mutation"}


def is_reserved_call(name: str) -> bool:
    return name in RESERVED_CALLS
