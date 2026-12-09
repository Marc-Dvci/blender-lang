"""AST evaluator — resolves AST nodes to runtime values. Port of lang-core src/runtime/evaluator.ts."""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast
from weakref import WeakSet

from .._js import (
    UNDEFINED,
    is_nullish,
    js_get,
    js_num,
    js_string,
    loose_equals,
    to_number,
    truthy,
)
from ..parser.ast import ASTNode, is_ast_node, to_literal_ast
from ..parser.builtins import (
    ACTION_STEPS,
    BUILTIN_CALLS,
    BUILTIN_STEPS,
    BUILTINS,
    is_step,
)
from ..parser.materialize import name_args
from ..parser.types import FunctionSchema, MaterializeCtx, ParamDef, is_element_node
from ..parser.validation import INVALID, get_schema_default_value, validate_schema_value
from ..schema import is_reactive_schema

if TYPE_CHECKING:
    from ..library import Library


@dataclass(slots=True)
class EvaluationContext:
    get_state: Callable[[str], Any]
    resolve_ref: Callable[[str], Any]
    extra_scope: dict[str, Any] | None = None
    functions: dict[str, RuntimeFunction] | None = None
    actions: dict[str, FunctionSchema] | None = None
    report_error: Callable[[str], None] | None = None


@dataclass(slots=True)
class RuntimeFunction:
    """A library function as the evaluator runs it: its schema plus its implementation."""

    params: dict[str, Any]
    fn: Callable[[dict[str, Any]], Any]
    returns: dict[str, Any] | None = None
    description: str | None = None


@dataclass(slots=True)
class SchemaContext:
    library: Library


def is_reactive_assign(value: Any) -> bool:
    return isinstance(value, dict) and value.get("__reactive") == "assign"


def strip_reactive_assign(value: Any, context: EvaluationContext) -> Any:
    """Resolve a ReactiveAssign to the current state value in a non-reactive context."""
    if not is_reactive_assign(value):
        return value
    state = context.get_state(value["target"])
    return None if is_nullish(state) else state


def _prop_schema(library: Library | None, type_name: str, key: str) -> Any:
    if library is None:
        return None
    defn = library.components.get(type_name)
    if defn is None:
        return None
    return (defn.props.get("properties") or {}).get(key)


def _string_or_empty(v: Any) -> str:
    return "" if is_nullish(v) else js_string(v)


def evaluate(node: ASTNode, context: EvaluationContext, schema_ctx: SchemaContext | None = None) -> Any:
    """Evaluate an AST node to a runtime value."""
    k = node["k"]
    if k in ("Str", "Num", "Bool"):
        return node["v"]
    if k in ("Null", "Ph"):
        return None

    if k == "StateRef":
        if context.extra_scope is not None:
            scoped = context.extra_scope.get(node["n"], UNDEFINED)
            if not is_nullish(scoped):
                return scoped
        return context.get_state(node["n"])

    if k in ("Ref", "RuntimeRef"):
        return context.resolve_ref(node["n"])

    if k == "Arr":
        return [evaluate(el, context) for el in node["els"]]
    if k == "Obj":
        return {key: evaluate(v, context) for key, v in node["entries"]}

    if k == "Comp":
        return _evaluate_comp(node, context, schema_ctx)

    if k == "BinOp":
        op = node["op"]
        if op == "&&":
            left = evaluate(node["left"], context)
            return evaluate(node["right"], context) if truthy(left) else left
        if op == "||":
            left = evaluate(node["left"], context)
            return left if truthy(left) else evaluate(node["right"], context)
        left = evaluate(node["left"], context)
        right = evaluate(node["right"], context)
        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return _string_or_empty(left) + _string_or_empty(right)
            return js_num(to_number(left) + to_number(right))
        if op == "-":
            return js_num(to_number(left) - to_number(right))
        if op == "*":
            return js_num(to_number(left) * to_number(right))
        if op == "/":
            # DSL design choice: division by zero gives 0, not Infinity/NaN.
            return 0 if to_number(right) == 0 else js_num(to_number(left) / to_number(right))
        if op == "%":
            return 0 if to_number(right) == 0 else js_num(math.fmod(to_number(left), to_number(right)))
        if op == "==":
            return loose_equals(left, right)
        if op == "!=":
            return not loose_equals(left, right)
        if op == ">":
            return to_number(left) > to_number(right)
        if op == "<":
            return to_number(left) < to_number(right)
        if op == ">=":
            return to_number(left) >= to_number(right)
        if op == "<=":
            return to_number(left) <= to_number(right)
        return None

    if k == "UnaryOp":
        if node["op"] == "!":
            return not truthy(evaluate(node["operand"], context))
        if node["op"] == "-":
            return js_num(-to_number(evaluate(node["operand"], context)))
        return None

    if k == "Ternary":
        cond = evaluate(node["cond"], context)
        return evaluate(node["then"] if truthy(cond) else node["else"], context)

    if k == "Member":
        obj = evaluate(node["obj"], context)
        if is_nullish(obj):
            return None
        if isinstance(obj, list):
            if node["field"] == "length":
                return len(obj)
            return [None if is_nullish(item) else _null_to_none(js_get(item, node["field"])) for item in obj]
        return js_get(obj, node["field"])

    if k == "Index":
        obj = evaluate(node["obj"], context)
        idx = evaluate(node["index"], context)
        if is_nullish(obj) or is_nullish(idx):
            return None
        if isinstance(obj, list):
            n = to_number(idx)
            if not math.isnan(n) and n == int(n) and 0 <= n < len(obj):
                return obj[int(n)]
            return UNDEFINED
        return js_get(obj, js_string(idx))

    if k == "Assign":
        return {"__reactive": "assign", "target": node["target"], "expr": node["value"]}

    return None


def _null_to_none(v: Any) -> Any:
    return None if is_nullish(v) else v


def _evaluate_comp(node: ASTNode, context: EvaluationContext, schema_ctx: SchemaContext | None) -> Any:
    name = node["name"]
    builtin = BUILTINS.get(name)
    if builtin is not None:
        if builtin.lazy:
            return _evaluate_lazy_builtin(name, node["args"], context, schema_ctx)
        assert builtin.fn is not None
        return builtin.fn(_evaluate_args(node, context))
    if is_step(name):
        return _evaluate_action_call(node, context)
    if context.functions is not None and name in context.functions:
        return _call_function(name, context.functions[name], node, context)
    if context.actions is not None and name in context.actions:
        defn = context.actions[name]
        args = _call_args(node, context, defn["params"])
        if _misses_required(args, defn["params"]):
            return {"steps": []}
        params = _check_value(args, defn["params"], name, "", context, strict=True)
        if params is INVALID:
            return {"steps": []}
        step: CustomStep = CustomStep(type="custom_action", name=name, params=params)
        _custom_steps.add(step)
        return {"steps": [step]}

    if node.get("mappedProps") is not None:
        library = schema_ctx.library if schema_ctx is not None else None
        props: dict[str, Any] = {}
        for key, val in node["mappedProps"].items():
            prop_schema = _prop_schema(library, name, key)
            if val["k"] == "StateRef" and prop_schema is not None and is_reactive_schema(prop_schema):
                props[key] = {
                    "__reactive": "assign",
                    "target": val["n"],
                    "expr": {"k": "StateRef", "n": "$value"},
                }
            elif val["k"] == "StateRef":
                props[key] = context.get_state(val["n"]) if schema_ctx is not None else val
            else:
                props[key] = evaluate(val, context, schema_ctx)
        result: dict[str, Any] = {
            "type": "element",
            "typeName": name,
            "props": props,
            "partial": False,
            "hasDynamicProps": True,
        }
        if node.get("componentId"):
            result["componentId"] = node["componentId"]
        if schema_ctx is not None:
            for key, val in props.items():
                if is_element_node(val):
                    props[key] = _evaluate_element_inline(val, context, schema_ctx)
                elif isinstance(val, list):
                    props[key] = [
                        _evaluate_element_inline(item, context, schema_ctx) if is_element_node(item) else item
                        for item in val
                    ]
        return result

    print(f"[openui] Unexpected unmapped Comp node: {name}", file=sys.stderr)
    return None


def _evaluate_element_inline(
    el: dict[str, Any], context: EvaluationContext, schema_ctx: SchemaContext
) -> dict[str, Any]:
    from .evaluate_prop import PropEvalCallbacks, evaluate_prop_core

    if el.get("hasDynamicProps") is False:
        return el
    evaluated: dict[str, Any] = {}

    def recurse_element(inner: dict[str, Any]) -> dict[str, Any]:
        return _evaluate_element_inline(inner, context, schema_ctx)

    def recurse(v: Any, rs: Any) -> Any:
        return evaluate_prop_core(v, context, schema_ctx, rs, PropEvalCallbacks(recurse_element, recurse))

    for key, value in el["props"].items():
        prop_schema = _prop_schema(schema_ctx.library, el["typeName"], key)
        evaluated[key] = evaluate_prop_core(
            value, context, schema_ctx, prop_schema, PropEvalCallbacks(recurse_element, recurse)
        )
    return {**el, "props": evaluated}


def _evaluate_args(
    node: ASTNode, context: EvaluationContext, params: list[ParamDef] | None = None
) -> dict[str, Any]:
    if params is None:
        defn = BUILTIN_CALLS.get(node["name"])
        params = defn["params"] if defn is not None else []
    named = node.get("mappedProps")
    if named is None:
        named = name_args(node["args"], params)
    return {key: evaluate(val, context) for key, val in named.items()}


def _call_args(node: ASTNode, context: EvaluationContext, params: dict[str, Any]) -> dict[str, Any]:
    """A library call's args; an explicit null for an optional param is omitted so its default applies."""
    names = list((params.get("properties") or {}).keys())
    args = _evaluate_args(node, context, [{"name": n, "required": False} for n in names])
    required = params.get("required") or []
    return {key: val for key, val in args.items() if not (val is None and key not in required)}


def _check_value(
    value: Any,
    schema: Any,
    name: str,
    path: str,
    context: EvaluationContext,
    strict: bool = False,
) -> Any:
    ctx = MaterializeCtx(syms={}, cat=None, errors=[], unres=[], visited=set(), partial=False)
    checked = validate_schema_value(value, schema, name, path, ctx)
    for e in ctx.errors:
        if context.report_error is not None:
            context.report_error(f"@{name}: {e['message']}")
    return INVALID if strict and ctx.errors else checked


def _misses_required(args: dict[str, Any], params: dict[str, Any]) -> bool:
    required = params.get("required") or []
    props = params.get("properties") or {}
    return any(
        is_nullish(args.get(key)) and get_schema_default_value(props.get(key)) is UNDEFINED
        for key in required
    )


def _call_function(name: str, defn: RuntimeFunction, node: ASTNode, context: EvaluationContext) -> Any:
    raw = _call_args(node, context, defn.params)
    if _misses_required(raw, defn.params):
        return None
    args = _check_value(raw, defn.params, name, "", context)
    if args is INVALID:
        return None
    try:
        result = defn.fn(args)
    except Exception as e:
        if context.report_error is not None:
            context.report_error(f"@{name} threw: {e}")
        return None
    if defn.returns is None:
        return result
    checked = _check_value(result, defn.returns, name, "/returns", context)
    if checked is INVALID:
        return None
    return None if is_nullish(checked) else checked


class CustomStep(dict[str, Any]):
    """A custom action step made by a real call; identity-marked so data cannot pose as one."""

    def __hash__(self) -> int:  # type: ignore[override]
        return object.__hash__(self)


_custom_steps: WeakSet[CustomStep] = WeakSet()


def is_action_plan(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("steps"), list)


def own_steps(plan: dict[str, Any]) -> dict[str, Any]:
    """Drop the custom steps no real call made, so data cannot pose as a custom action."""

    def own(s: Any) -> bool:
        return (
            not isinstance(s, dict)
            or s.get("type") != "custom_action"
            or (isinstance(s, CustomStep) and s in _custom_steps)
        )

    steps = plan["steps"]
    if all(own(s) for s in steps):
        return plan
    return {**plan, "steps": [s for s in steps if own(s)]}


def _flatten_plans(values: list[Any]) -> dict[str, Any]:
    steps: list[Any] = []
    for v in values:
        if is_action_plan(v):
            steps.extend(v["steps"])
        elif isinstance(v, dict) and "type" in v:
            steps.append(v)
    return own_steps({"steps": steps})


def _evaluate_action_call(node: ASTNode, context: EvaluationContext) -> dict[str, Any]:
    name = node["name"]
    args = node["args"]
    if name == "Action":
        listed = evaluate(args[0], context) if args else []
        return _flatten_plans(listed if isinstance(listed, list) else [])
    defn = BUILTIN_STEPS[name]
    step = (
        defn.step(_evaluate_args(node, context)) if defn.step is not None else _evaluate_lazy_step(name, args)
    )
    return {"steps": [step] if step is not None else []}


def _evaluate_lazy_step(name: str, args: list[ASTNode]) -> dict[str, Any] | None:
    """The steps whose args are refs, read as AST."""
    if name == "Run":
        ref_node = args[0] if args else None
        if ref_node is None or ref_node["k"] != "RuntimeRef":
            return None
        return {"type": ACTION_STEPS["Run"], "statementId": ref_node["n"], "refType": ref_node["refType"]}
    if name == "Set":
        if len(args) < 2 or args[0]["k"] != "StateRef":
            return None
        return {"type": ACTION_STEPS["Set"], "target": args[0]["n"], "valueAST": args[1]}
    if name == "Reset":
        targets = [a["n"] for a in args if a["k"] == "StateRef"]
        if not targets:
            return None
        return {"type": ACTION_STEPS["Reset"], "targets": targets}
    return None


def _substitute_ref(node: ASTNode, var_name: str, value: Any) -> ASTNode:
    """Replace Ref(varName) nodes with a literal value, so deferred expressions capture the item."""
    k = node["k"]
    if k == "Ref":
        return to_literal_ast(value) if node["n"] == var_name else node
    if k == "Member":
        if is_ast_node(node["obj"]):
            sub_obj = _substitute_ref(node["obj"], var_name, value)
            if sub_obj["k"] == "Obj":
                for key, entry in sub_obj["entries"]:
                    if key == node["field"]:
                        return cast(ASTNode, entry)
            return {**node, "obj": sub_obj}
        return node
    if k == "Index":
        return {
            **node,
            "obj": _substitute_ref(node["obj"], var_name, value) if is_ast_node(node["obj"]) else node["obj"],
            "index": (
                _substitute_ref(node["index"], var_name, value)
                if is_ast_node(node["index"])
                else node["index"]
            ),
        }
    if k == "BinOp":
        return {
            **node,
            "left": _substitute_ref(node["left"], var_name, value),
            "right": _substitute_ref(node["right"], var_name, value),
        }
    if k == "UnaryOp":
        return {**node, "operand": _substitute_ref(node["operand"], var_name, value)}
    if k == "Ternary":
        return {
            **node,
            "cond": _substitute_ref(node["cond"], var_name, value),
            "then": _substitute_ref(node["then"], var_name, value),
            "else": _substitute_ref(node["else"], var_name, value),
        }
    if k == "Arr":
        return {**node, "els": [_substitute_ref(e, var_name, value) for e in node["els"]]}
    if k == "Obj":
        return {**node, "entries": [[key, _substitute_ref(v, var_name, value)] for key, v in node["entries"]]}
    if k == "Comp":
        result = {**node, "args": [_substitute_ref(a, var_name, value) for a in node["args"]]}
        if node.get("mappedProps") is not None:
            result["mappedProps"] = {
                key: _substitute_ref(v, var_name, value) for key, v in node["mappedProps"].items()
            }
        return result
    if k == "Assign":
        return {**node, "value": _substitute_ref(node["value"], var_name, value)}
    return node


def _evaluate_lazy_builtin(
    name: str, args: list[ASTNode], context: EvaluationContext, schema_ctx: SchemaContext | None
) -> Any:
    if name != "Each":
        return None
    if len(args) < 3:
        return []
    arr = evaluate(args[0], context)
    if not isinstance(arr, list):
        return []
    var_arg = args[1]
    var_name = var_arg["n"] if var_arg["k"] == "Ref" else var_arg["v"] if var_arg["k"] == "Str" else None
    if not var_name:
        return []
    template = args[2]

    results = []
    for item in arr:
        substituted = _substitute_ref(template, var_name, item)

        def resolve_ref(ref_name: str, item: Any = item) -> Any:
            if ref_name == var_name:
                return item
            return context.resolve_ref(ref_name)

        child_ctx = replace(context, resolve_ref=resolve_ref)
        result = evaluate(substituted, child_ctx, schema_ctx)
        if schema_ctx is not None and is_element_node(result):
            result = _evaluate_element_inline(result, child_ctx, schema_ctx)
        results.append(result)
    return results
