"""Shared prop value evaluation. Port of lang-core src/runtime/evaluate-prop.ts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from .._js import is_nullish
from ..parser.ast import is_ast_node
from ..parser.types import is_element_node
from ..schema import is_reactive_schema
from .evaluator import (
    EvaluationContext,
    SchemaContext,
    evaluate,
    is_action_plan,
    is_reactive_assign,
    own_steps,
)


@dataclass(slots=True)
class PropEvalCallbacks:
    recurse_element: Callable[[dict[str, Any]], dict[str, Any]]
    recurse: Callable[[Any, Any], Any]


def evaluate_prop_core(
    value: Any,
    context: EvaluationContext,
    schema_ctx: SchemaContext,
    reactive_schema: Any,
    callbacks: PropEvalCallbacks,
) -> Any:
    """Evaluate one prop value with schema awareness; only real calls keep custom action steps."""
    result = _evaluate_prop_value(value, context, schema_ctx, reactive_schema, callbacks)
    return own_steps(result) if is_action_plan(result) else result


def _evaluate_prop_value(
    value: Any,
    context: EvaluationContext,
    schema_ctx: SchemaContext,
    reactive_schema: Any,
    callbacks: PropEvalCallbacks,
) -> Any:
    if value is None:
        return value
    if not isinstance(value, (dict, list)):
        return value

    # A dynamic root can revisit already-evaluated bindings: keep the expression deferred
    # until the input supplies $value, just as for an AST-produced binding.
    if is_reactive_assign(value):
        if reactive_schema is not None and is_reactive_schema(reactive_schema):
            return value
        state = context.get_state(cast("dict[str, Any]", value)["target"])
        return None if is_nullish(state) else state

    if is_ast_node(value):
        node = cast("dict[str, Any]", value)
        if node["k"] == "StateRef" and reactive_schema is not None and is_reactive_schema(reactive_schema):
            return {
                "__reactive": "assign",
                "target": node["n"],
                "expr": {"k": "StateRef", "n": "$value"},
            }
        result = evaluate(node, context, schema_ctx)
        if is_element_node(result):
            return callbacks.recurse_element(result)
        if isinstance(result, list):
            return [callbacks.recurse_element(item) if is_element_node(item) else item for item in result]
        if is_reactive_assign(result) and not (
            reactive_schema is not None and is_reactive_schema(reactive_schema)
        ):
            state = context.get_state(result["target"])
            return None if is_nullish(state) else state
        return result

    # A string on a reactive schema passes through (the component's state field resolves it).
    if isinstance(value, str):
        return value

    if isinstance(value, list):
        return [callbacks.recurse(v, reactive_schema) for v in value]

    if is_element_node(value):
        return callbacks.recurse_element(value)

    if is_action_plan(value):
        return value

    # Plain data object: recurse when it holds nested objects, passing the reactive schema through.
    if any(isinstance(v, (dict, list)) for v in value.values()):
        return {k: callbacks.recurse(v, reactive_schema) for k, v in value.items()}
    return value
