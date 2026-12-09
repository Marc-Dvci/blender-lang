"""Evaluate ElementNode prop trees. Port of lang-core src/runtime/evaluate-tree.ts."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ..parser.types import OpenUIError, ParseResult, is_element_node
from .evaluate_prop import PropEvalCallbacks, evaluate_prop_core
from .evaluator import EvaluationContext, SchemaContext, evaluate
from .store import Store

if TYPE_CHECKING:
    from ..library import Library


@dataclass(slots=True)
class EvalContext:
    ctx: EvaluationContext
    library: Library
    store: Store | None
    errors: list[OpenUIError] | None = None


def evaluate_element_props(el: dict[str, Any], eval_ctx: EvalContext) -> dict[str, Any]:
    """Evaluate all AST nodes in an ElementNode tree's props, schema-aware."""
    if el.get("hasDynamicProps") is False:
        return el

    schema_ctx = SchemaContext(library=eval_ctx.library)
    defn = eval_ctx.library.components.get(el["typeName"])
    shape = (defn.props.get("properties") or {}) if defn is not None else {}
    evaluated: dict[str, Any] = {}

    key = ""

    def report(msg: str) -> None:
        if eval_ctx.errors is not None:
            error: OpenUIError = {
                "source": "runtime",
                "code": "runtime-error",
                "component": el["typeName"],
                "message": f'Evaluating prop "{key}" on {el["typeName"]} failed: {msg}',
                "hint": f'Check the expression used for prop "{key}"',
            }
            if el.get("statementId") is not None:
                error["statementId"] = el["statementId"]
            eval_ctx.errors.append(error)

    # Library function calls and actions that fail report why here.
    prop_ctx = eval_ctx
    if eval_ctx.ctx.functions or eval_ctx.ctx.actions:
        prop_ctx = replace(eval_ctx, ctx=replace(eval_ctx.ctx, report_error=report))

    def recurse_element(inner: dict[str, Any]) -> dict[str, Any]:
        return evaluate_element_props(inner, prop_ctx)

    def recurse(v: Any, rs: Any) -> Any:
        return evaluate_prop_core(
            v, prop_ctx.ctx, schema_ctx, rs, PropEvalCallbacks(recurse_element, recurse)
        )

    for prop_key, value in el["props"].items():
        key = prop_key
        prop_schema = shape.get(prop_key)
        try:
            evaluated[prop_key] = evaluate_prop_core(
                value, prop_ctx.ctx, schema_ctx, prop_schema, PropEvalCallbacks(recurse_element, recurse)
            )
        except Exception as e:
            # Use the raw value as fallback for this prop, collect a structured error.
            evaluated[prop_key] = value
            report(str(e))

    return {**el, "props": evaluated}


def evaluate_root(result: ParseResult, eval_ctx: EvalContext) -> dict[str, Any] | None:
    """Evaluate `root`, or the component a runtime entry (rootExpression) picks; None if none."""
    if result.get("root") is not None:
        return evaluate_element_props(result["root"], eval_ctx)
    root_expression = result.get("rootExpression")
    if root_expression is None:
        return None
    value = evaluate(root_expression, eval_ctx.ctx, SchemaContext(library=eval_ctx.library))
    if is_element_node(value):
        return evaluate_element_props(value, eval_ctx)
    if eval_ctx.errors is not None:
        eval_ctx.errors.append(
            {
                "source": "runtime",
                "code": "no-root",
                "statementId": "root",
                "message": "root does not evaluate to a component",
            }
        )
    return None
