"""ElementNode → OpenUI Lang source serializer. Port of lang-core src/parser/serialize.ts."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .._js import is_nullish, json_stringify, number_to_string
from .ast import ASTNode, is_ast_node
from .builtins import get_call_defs
from .parser import compile_schema
from .types import CallDef, ElementNode, ParamMap, is_element_node

if TYPE_CHECKING:
    from ..library import Library

# Operator precedence (mirrors expressions.ts).
_PRECEDENCE = {
    "||": 2,
    "&&": 3,
    "==": 4,
    "!=": 4,
    ">": 5,
    "<": 5,
    ">=": 5,
    "<=": 5,
    "+": 6,
    "-": 6,
    "*": 7,
    "/": 7,
    "%": 7,
}

_NAME_KEY = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


class _StatementCollector:
    def __init__(self) -> None:
        self.statements: list[tuple[str, str]] = []
        self._registered: set[str] = set()

    def register(self, sid: str, text: str) -> None:
        if sid in self._registered:
            return
        self._registered.add(sid)
        self.statements.append((sid, text))

    def has(self, sid: str) -> bool:
        return sid in self._registered


def serialize_ast_node(node: ASTNode, calls: dict[str, CallDef]) -> str:
    """`calls` are the library's call names (built-ins, functions, actions), written with @."""
    k = node["k"]
    if k == "Str":
        return json_stringify(node["v"]) or "null"
    if k == "Num":
        return number_to_string(node["v"])
    if k == "Bool":
        return "true" if node["v"] else "false"
    if k == "Null":
        return "null"
    if k in ("Ph", "StateRef", "RuntimeRef", "Ref"):
        return str(node["n"])
    if k == "Arr":
        return "[" + ", ".join(serialize_ast_node(el, calls) for el in node["els"]) + "]"
    if k == "Obj":
        entries = [
            f"{key if _NAME_KEY.match(key) else json_stringify(key)}: {serialize_ast_node(v, calls)}"
            for key, v in node["entries"]
        ]
        return "{" + ", ".join(entries) + "}"
    if k == "BinOp":
        prec = _PRECEDENCE.get(node["op"], 0)
        # Left-associative: a right operand that binds no tighter needs its parens.
        return (
            f"{_operand(node['left'], prec, calls)} {node['op']} {_operand(node['right'], prec + 1, calls)}"
        )
    if k == "UnaryOp":
        return f"{node['op']}{_operand(node['operand'], 8, calls)}"
    if k == "Ternary":
        return (
            f"{_operand(node['cond'], 2, calls)} ? {_operand(node['then'], 2, calls)} "
            f": {_operand(node['else'], 2, calls)}"
        )
    if k == "Member":
        return f"{_operand(node['obj'], 9, calls)}.{node['field']}"
    if k == "Index":
        return f"{_operand(node['obj'], 9, calls)}[{serialize_ast_node(node['index'], calls)}]"
    if k == "Assign":
        return f"{node['target']} = {serialize_ast_node(node['value'], calls)}"
    if k == "Comp":
        args = ", ".join(serialize_ast_node(arg, calls) for arg in node["args"])
        if node["name"] in calls and node["name"] != "Action":
            return f"@{node['name']}({args})"
        return f"{node['name']}({args})"
    return "null"


def _operand(node: ASTNode, min_prec: int, calls: dict[str, CallDef]) -> str:
    inner = serialize_ast_node(node, calls)
    k = node["k"]
    if k == "Ternary":
        prec = 1
    elif k == "BinOp":
        prec = _PRECEDENCE.get(node["op"], 0)
    elif k == "UnaryOp":
        prec = 8
    else:
        prec = 10
    return f"({inner})" if prec < min_prec else inner


def _serialize_value(value: Any, param_map: ParamMap, collector: _StatementCollector) -> str:
    if is_nullish(value):
        return "null"
    if isinstance(value, str):
        return json_stringify(value) or "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return number_to_string(value)
    if is_element_node(value):
        return _serialize_element_value(value, param_map, collector)
    if is_ast_node(value):
        return serialize_ast_node(value, get_call_defs(param_map))
    if isinstance(value, list):
        return "[" + ", ".join(_serialize_value(el, param_map, collector) for el in value) + "]"
    if isinstance(value, dict):
        entries = [f"{k}: {_serialize_value(v, param_map, collector)}" for k, v in value.items()]
        return "{" + ", ".join(entries) + "}"
    return "null"


def _serialize_element_value(node: ElementNode, param_map: ParamMap, collector: _StatementCollector) -> str:
    sid = node.get("statementId")
    if sid:
        if not collector.has(sid):
            # Depth-first: children register before their parent.
            expr = _serialize_element_expr(node, param_map, collector)
            collector.register(sid, f"{sid} = {expr}")
        return str(sid)
    return _serialize_element_expr(node, param_map, collector)


def _serialize_element_expr(node: ElementNode, param_map: ParamMap, collector: _StatementCollector) -> str:
    defn = param_map.get(node["typeName"])
    if defn is not None:
        args = [_serialize_value(node["props"].get(p["name"]), param_map, collector) for p in defn["params"]]
        # Trim trailing nulls for optional props.
        while args:
            if args[-1] != "null":
                break
            param = defn["params"][len(args) - 1]
            if param["required"]:
                break
            args.pop()
        return f"{node['typeName']}({', '.join(args)})"
    fallback = [_serialize_value(v, param_map, collector) for v in node["props"].values()]
    return f"{node['typeName']}({', '.join(fallback)})"


def json_to_openui(json: ElementNode, library: Library, options: dict[str, Any] | None = None) -> str:
    """Convert an ElementNode tree back to OpenUI Lang source text (compatible with merge)."""
    param_map = compile_schema(library.to_json_schema())
    collector = _StatementCollector()

    root_expr = _serialize_element_expr(json, param_map, collector)
    root_id = json.get("statementId") or "root"

    lines = [f"{root_id} = {root_expr}"]
    for sid, text in collector.statements:
        if sid == root_id:
            continue
        lines.append(text)

    state_declarations = (options or {}).get("stateDeclarations")
    if state_declarations:
        for name, value in state_declarations.items():
            # Auto-declared null defaults can be omitted for cleaner output.
            if value is None:
                continue
            lines.append(f"{name} = {_serialize_value(value, param_map, collector)}")

    return "\n".join(lines)
