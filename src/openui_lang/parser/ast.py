"""AST node types for OpenUI Lang. Port of lang-core src/parser/ast.ts.

Nodes are plain dicts (they end up in JSON): the `k` key is the discriminant.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .._js import UNDEFINED

ASTNode = dict[str, Any]

# Typed statement: kind known at parse time ("value" | "state" | "query" | "mutation").
Statement = dict[str, Any]

_RUNTIME_EXPR_KINDS = frozenset(
    ["StateRef", "RuntimeRef", "BinOp", "UnaryOp", "Ternary", "Member", "Index", "Assign"]
)

_AST_KINDS = frozenset(
    [
        "Comp",
        "Ref",
        "StateRef",
        "RuntimeRef",
        "BinOp",
        "UnaryOp",
        "Ternary",
        "Member",
        "Index",
        "Assign",
        "Str",
        "Num",
        "Bool",
        "Null",
        "Arr",
        "Obj",
        "Ph",
    ]
)


def is_runtime_expr(node: ASTNode) -> bool:
    """True for nodes that survive parser lowering and are resolved by the evaluator."""
    return node["k"] in _RUNTIME_EXPR_KINDS


def is_ast_node(value: Any) -> bool:
    return isinstance(value, dict) and value.get("k") in _AST_KINDS


def walk_ast(node: ASTNode, visit: Callable[[ASTNode], None]) -> None:
    visit(node)
    k = node["k"]
    if k == "Comp":
        for arg in node["args"]:
            walk_ast(arg, visit)
        for value in (node.get("mappedProps") or {}).values():
            walk_ast(value, visit)
    elif k == "Arr":
        for el in node["els"]:
            walk_ast(el, visit)
    elif k == "Obj":
        for _, value in node["entries"]:
            walk_ast(value, visit)
    elif k == "BinOp":
        walk_ast(node["left"], visit)
        walk_ast(node["right"], visit)
    elif k == "UnaryOp":
        walk_ast(node["operand"], visit)
    elif k == "Ternary":
        walk_ast(node["cond"], visit)
        walk_ast(node["then"], visit)
        walk_ast(node["else"], visit)
    elif k == "Member":
        walk_ast(node["obj"], visit)
    elif k == "Index":
        walk_ast(node["obj"], visit)
        walk_ast(node["index"], visit)
    elif k == "Assign":
        walk_ast(node["value"], visit)


def to_literal_ast(value: Any) -> ASTNode:
    """{n: [1]} -> {k: "Obj", entries: [["n", {k: "Arr", els: [{k: "Num", v: 1}]}]]}."""
    if value is None or value is UNDEFINED:
        return {"k": "Null"}
    if isinstance(value, str):
        return {"k": "Str", "v": value}
    if isinstance(value, bool):
        return {"k": "Bool", "v": value}
    if isinstance(value, (int, float)):
        return {"k": "Num", "v": value}
    if isinstance(value, list):
        return {"k": "Arr", "els": [to_literal_ast(item) for item in value]}
    if isinstance(value, dict):
        return {"k": "Obj", "entries": [[k, to_literal_ast(v)] for k, v in value.items()]}
    return {"k": "Null"}


def literal_value(node: ASTNode) -> dict[str, Any] | None:
    """{k: "Arr", els: [Num 1]} -> {"v": [1]}; a Ref or call -> None (TS undefined)."""
    k = node["k"]
    if k in ("Str", "Num", "Bool"):
        return {"v": node["v"]}
    if k == "Null":
        return {"v": None}
    if k == "Arr":
        items = []
        for el in node["els"]:
            lit = literal_value(el)
            if lit is None:
                return None
            items.append(lit["v"])
        return {"v": items}
    if k == "Obj":
        obj: dict[str, Any] = {}
        for key, el in node["entries"]:
            lit = literal_value(el)
            if lit is None:
                return None
            obj[key] = lit["v"]
        return {"v": obj}
    return None
