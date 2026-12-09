"""Schema-aware materialization — single-pass lowering. Port of lang-core src/parser/materialize.ts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from .._js import UNDEFINED, is_nullish, strict_equals
from .ast import ASTNode, is_ast_node, is_runtime_expr, literal_value, to_literal_ast
from .builtins import get_call_defs, is_reserved_call
from .types import CallDef, ElementNode, MaterializeCtx, ParamDef, is_element_node
from .validation import (
    INVALID,
    build_params_signature,
    push_validation_issue,
    resolve_invalid_value,
    validate_schema_value,
)

R = TypeVar("R")


def contains_dynamic_value(v: Any) -> bool:
    """True when a prop value holds AST nodes that need runtime evaluation."""
    if not isinstance(v, (dict, list)):
        return False
    if is_ast_node(v):
        return True
    if isinstance(v, list):
        return any(contains_dynamic_value(item) for item in v)
    if is_element_node(v):
        dynamic = v.get("hasDynamicProps")
        return dynamic if dynamic is not None else any(contains_dynamic_value(p) for p in v["props"].values())
    # A {steps: [...]} literal is evaluated too, so data cannot pose as custom action steps.
    if isinstance(v.get("steps"), list):
        return True
    return any(contains_dynamic_value(p) for p in v.values())


def with_statement_id(el: ElementNode, id: str) -> ElementNode:
    """Tag an element with its statement; an element tagged with another statement is shared — copy it."""
    if el.get("statementId") is None or el["statementId"] == id:
        el["statementId"] = id
        return el
    return {**el, "statementId": id}


def with_statement(ctx: MaterializeCtx, id: str, fn: Callable[[], R]) -> R:
    """Run fn with ctx.current_statement_id set, so the issues it reports name that statement."""
    prev = ctx.current_statement_id
    ctx.current_statement_id = id
    try:
        return fn()
    finally:
        ctx.current_statement_id = prev


def _resolve_ref(name: str, ctx: MaterializeCtx, mode: str) -> Any:
    """Resolve a Ref: inline from the symbol table, detect cycles, emit RuntimeRef for Query/Mutation.

    Memoized per pass; a result that met an unresolved or cyclic ref depends on the path, so it
    is not memoized. Validation copies on write, so a shared result is never pruned in place.
    """
    if name in ctx.visited or name not in ctx.syms:
        ctx.unres.append(name)
        return {"k": "Ph", "n": name} if mode == "expr" else None
    target = ctx.syms[name]
    if ctx.unreached is not None:
        ctx.unreached.discard(name)
    if target["k"] == "Comp" and is_reserved_call(target["name"]):
        ref_type = "mutation" if target["name"] == "Mutation" else "query"
        return {"k": "RuntimeRef", "n": name, "refType": ref_type}
    key = f"{mode}:{name}"
    if ctx.memo is None:
        ctx.memo = {}
    if key in ctx.memo:
        return ctx.memo[key]
    ctx.visited.add(name)
    try:
        unres_before = len(ctx.unres)

        def run() -> Any:
            value = materialize_value(target, ctx) if mode == "value" else materialize_expr(target, ctx)
            if mode == "value" and is_element_node(value):
                value = with_statement_id(value, name)
            if len(ctx.unres) == unres_before:
                ctx.memo[key] = value  # type: ignore[index]
            return value

        return with_statement(ctx, name, run)
    finally:
        ctx.visited.discard(name)


def _is_runtime_call(name: str, ctx: MaterializeCtx) -> bool:
    """Registry calls (functions and steps) and reserved calls stay AST for the runtime."""
    return name in get_call_defs(ctx.cat) or is_reserved_call(name)


def name_args(args: list[ASTNode], params: list[ParamDef]) -> dict[str, ASTNode]:
    """[Num 1, Ref x] with params [a, b] -> {a: Num 1, b: Ref x}; extra args dropped."""
    return {params[i]["name"]: args[i] for i in range(min(len(params), len(args)))}


def map_call_args(
    name: str, args: list[ASTNode], defn: CallDef, ctx: MaterializeCtx
) -> dict[str, ASTNode] | None:
    """@Percent("x", 4) -> type-mismatch at parse time, call becomes null."""
    params = defn["params"]
    if len(args) > len(params):
        push_validation_issue(
            ctx, name, "", {"code": "excess-args", "declared": len(params), "got": len(args)}
        )
    mapped = name_args(args, params)
    invalid = False
    errors_before = len(ctx.errors)
    for p in params:
        arg = mapped.get(p["name"])
        lit = literal_value(arg) if arg is not None else {"v": UNDEFINED}
        if lit is None:
            continue
        if is_nullish(lit["v"]):
            if not p["required"] or "defaultValue" in p:
                continue
            push_validation_issue(
                ctx,
                name,
                f"/{p['name']}",
                {
                    "code": "null-required" if arg is not None else "missing-required",
                    "signature": build_params_signature(name, params),
                },
            )
            invalid = True
            continue
        nxt = validate_schema_value(lit["v"], p.get("schema"), name, f"/{p['name']}", ctx)
        if nxt is INVALID:
            nxt = resolve_invalid_value(p["required"], p.get("defaultValue", UNDEFINED))
        if nxt is INVALID:
            invalid = True
        elif nxt is UNDEFINED:
            del mapped[p["name"]]
        elif not strict_equals(nxt, lit["v"]):
            mapped[p["name"]] = to_literal_ast(nxt)
    # An action never runs with a value the model did not write.
    if defn["kind"] == "action" and len(ctx.errors) > errors_before:
        invalid = True
    return None if invalid else mapped


def _materialize_call(
    node: ASTNode, ctx: MaterializeCtx, materialize_arg: Callable[[ASTNode], ASTNode]
) -> ASTNode:
    args = [materialize_arg(a) for a in node["args"]]
    defn = get_call_defs(ctx.cat).get(node["name"])
    if defn is None or defn.get("lazy"):
        return {**node, "args": args}
    # Built-ins coerce their args, so only library calls are checked.
    mapped = (
        name_args(args, defn["params"])
        if defn.get("builtin")
        else map_call_args(node["name"], args, defn, ctx)
    )
    if mapped is not None:
        return {**node, "args": args, "mappedProps": mapped}
    # An invalid action step is an empty plan, a no-op.
    if defn["kind"] == "action":
        return {"k": "Comp", "name": "Action", "args": [{"k": "Arr", "els": []}]}
    return {"k": "Null"}


def _materialize_lazy_builtin(
    node: ASTNode, ctx: MaterializeCtx, scoped_refs: frozenset[str]
) -> ASTNode | None:
    """Scope the iterator variable of a lazy builtin (@Each) so template refs resolve."""
    defn = get_call_defs(ctx.cat).get(node["name"])
    if defn is None or defn.get("kind") != "function" or not defn.get("lazy") or len(node["args"]) < 3:
        return None
    var_arg = node["args"][1]
    var_name = var_arg["n"] if var_arg["k"] == "Ref" else var_arg["v"] if var_arg["k"] == "Str" else None
    if not var_name:
        return None
    next_scoped = scoped_refs | {var_name}
    # Skip args[1] (the iterator declaration) but preserve scoped refs elsewhere.
    recursed = [
        a if i == 1 else _materialize_expr_internal(a, ctx, next_scoped) for i, a in enumerate(node["args"])
    ]
    return {**node, "args": recursed}


def _materialize_expr_internal(node: ASTNode, ctx: MaterializeCtx, scoped_refs: frozenset[str]) -> ASTNode:
    k = node["k"]
    if k == "Ref":
        return node if node["n"] in scoped_refs else _resolve_ref(node["n"], ctx, "expr")
    if k == "Ph":
        return node
    if k == "Comp":
        if node.get("fn") and not _is_runtime_call(node["name"], ctx):
            push_validation_issue(ctx, node["name"], "", {"code": "unknown-function"})
            return {"k": "Null"}
        lazy = _materialize_lazy_builtin(node, ctx, scoped_refs)
        if lazy is not None:
            return lazy
        if _is_runtime_call(node["name"], ctx):
            return _materialize_call(node, ctx, lambda a: _materialize_expr_internal(a, ctx, scoped_refs))
        recursed = [_materialize_expr_internal(a, ctx, scoped_refs) for a in node["args"]]
        defn = ctx.cat.get(node["name"]) if ctx.cat is not None else None
        if defn is not None:
            mapped = {
                defn["params"][i]["name"]: recursed[i] for i in range(min(len(defn["params"]), len(recursed)))
            }
            return {**node, "args": recursed, "mappedProps": mapped}
        push_validation_issue(
            ctx,
            node["name"],
            "",
            {
                "code": "unknown-component",
                "available": list(ctx.cat.keys()) if ctx.cat is not None else None,
            },
        )
        return {**node, "args": recursed}
    if k == "Arr":
        return {**node, "els": [_materialize_expr_internal(e, ctx, scoped_refs) for e in node["els"]]}
    if k == "Obj":
        return {
            **node,
            "entries": [[key, _materialize_expr_internal(v, ctx, scoped_refs)] for key, v in node["entries"]],
        }
    if k == "BinOp":
        return {
            **node,
            "left": _materialize_expr_internal(node["left"], ctx, scoped_refs),
            "right": _materialize_expr_internal(node["right"], ctx, scoped_refs),
        }
    if k == "UnaryOp":
        return {**node, "operand": _materialize_expr_internal(node["operand"], ctx, scoped_refs)}
    if k == "Ternary":
        return {
            **node,
            "cond": _materialize_expr_internal(node["cond"], ctx, scoped_refs),
            "then": _materialize_expr_internal(node["then"], ctx, scoped_refs),
            "else": _materialize_expr_internal(node["else"], ctx, scoped_refs),
        }
    if k == "Member":
        return {**node, "obj": _materialize_expr_internal(node["obj"], ctx, scoped_refs)}
    if k == "Index":
        return {
            **node,
            "obj": _materialize_expr_internal(node["obj"], ctx, scoped_refs),
            "index": _materialize_expr_internal(node["index"], ctx, scoped_refs),
        }
    if k == "Assign":
        return {**node, "value": _materialize_expr_internal(node["value"], ctx, scoped_refs)}
    # Literals, StateRef, RuntimeRef pass through unchanged.
    return node


def materialize_expr(node: ASTNode, ctx: MaterializeCtx) -> ASTNode:
    """Normalize an AST node for runtime evaluation: resolve Refs, add mappedProps to catalog Comps."""
    return _materialize_expr_internal(node, ctx, frozenset())


def materialize_value(node: ASTNode, ctx: MaterializeCtx) -> Any:
    """Schema-aware materialization: refs, named props, validation, defaults, literals to values.

    Returns an ElementNode for components, an ASTNode for builtins/runtime expressions, plain
    values for literals and collections, null for placeholders.
    """
    k = node["k"]
    if k == "Ref":
        return _resolve_ref(node["n"], ctx, "value")
    if k in ("Str", "Num", "Bool"):
        return node["v"]
    if k in ("Null", "Ph"):
        return None

    if k == "Arr":
        items: list[Any] = []
        for e in node["els"]:
            if e["k"] == "Ph":
                continue
            value = materialize_value(e, ctx)
            # Drop null entries from component/ref resolution; explicit null literals stay.
            if value is None and e["k"] in ("Comp", "Ref"):
                continue
            items.append(value)
        return items

    if k == "Obj":
        return {key: materialize_value(v, ctx) for key, v in node["entries"]}

    if k == "Comp":
        name = node["name"]
        args = node["args"]
        if node.get("fn") and not _is_runtime_call(name, ctx):
            push_validation_issue(ctx, name, "", {"code": "unknown-function"})
            return None
        if is_reserved_call(name):
            push_validation_issue(ctx, name, "", {"code": "inline-reserved"})
            return None
        if _is_runtime_call(name, ctx):
            lazy = _materialize_lazy_builtin(node, ctx, frozenset())
            if lazy is not None:
                return lazy
            return _materialize_call(node, ctx, lambda a: materialize_expr(a, ctx))

        defn = ctx.cat.get(name) if ctx.cat is not None else None
        props: dict[str, Any] = {}
        if defn is not None:
            params = defn["params"]
            drop_component = False
            for i in range(min(len(params), len(args))):
                param = params[i]
                value = materialize_value(args[i], ctx)
                props[param["name"]] = value
                if param.get("schema") is None:
                    continue
                nxt = validate_schema_value(value, param["schema"], name, f"/{param['name']}", ctx)
                if nxt is INVALID:
                    nxt = resolve_invalid_value(param["required"], param.get("defaultValue", UNDEFINED))
                    if nxt is INVALID:
                        drop_component = True
                    elif nxt is UNDEFINED:
                        del props[param["name"]]
                if nxt is not INVALID and nxt is not UNDEFINED:
                    props[param["name"]] = nxt

            if len(args) > len(params):
                push_validation_issue(
                    ctx, name, "", {"code": "excess-args", "declared": len(params), "got": len(args)}
                )

            missing = [
                p for p in params if p["required"] and (p["name"] not in props or props[p["name"]] is None)
            ]
            if missing:
                still_invalid = []
                for p in missing:
                    if "defaultValue" in p:
                        props[p["name"]] = p["defaultValue"]
                    else:
                        still_invalid.append(p)
                if still_invalid:
                    for p in still_invalid:
                        push_validation_issue(
                            ctx,
                            name,
                            f"/{p['name']}",
                            {
                                "code": "null-required" if p["name"] in props else "missing-required",
                                "signature": build_params_signature(name, params),
                            },
                        )
                    return None
            if drop_component:
                return None
        else:
            push_validation_issue(
                ctx,
                name,
                "",
                {
                    "code": "unknown-component",
                    "available": list(ctx.cat.keys()) if ctx.cat is not None else None,
                },
            )
            return None

        element: ElementNode = {
            "type": "element",
            "typeName": name,
            "props": props,
            "partial": ctx.partial,
            "hasDynamicProps": any(contains_dynamic_value(v) for v in props.values()),
        }
        if node.get("componentId"):
            element["componentId"] = node["componentId"]
        return element

    if is_runtime_expr(node):
        return materialize_expr(node, ctx)
    return node
