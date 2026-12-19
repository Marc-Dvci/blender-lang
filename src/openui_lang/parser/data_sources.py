"""Where a program's data comes from. Port of lang-core src/parser/data-sources.ts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

from .ast import ASTNode, walk_ast
from .builtins import RESERVED_CALLS, get_call_defs
from .serialize import serialize_ast_node
from .types import _UNCOMPUTED, ParseResult

_KEYS = ("queries", "via", "state", "components")


@dataclass(slots=True)
class _Found:
    """Names in the order they were found, as a JavaScript Set keeps them (dicts with no values)."""

    queries: dict[str, None] = field(default_factory=dict)
    via: dict[str, None] = field(default_factory=dict)
    state: dict[str, None] = field(default_factory=dict)
    components: dict[str, None] = field(default_factory=dict)
    leads: bool = False


_NOTHING = _Found()

# name -> (the @Each list AST, the bindings outside the loop)
Bindings = dict[str, tuple[ASTNode, "Bindings"]]
_NO_BINDINGS: Bindings = {}


def _bound_name(arg: ASTNode) -> str | None:
    if arg["k"] == "Ref":
        return str(arg["n"])
    if arg["k"] == "Str":
        return str(arg["v"])
    return None


def data_sources(result: ParseResult) -> dict[str, Any] | None:
    """Each component and prop's queries, the statements in between and the $variables read.

    None when `result` is not one the parser returned, or has no statements yet.
    """
    if result.sources_cache is _UNCOMPUTED:
        result.sources_cache = _build(result)
    return cast("dict[str, Any] | None", result.sources_cache)


def _build(result: ParseResult) -> dict[str, Any] | None:
    parsed = result.parsed
    if parsed is None:
        return None
    statements = parsed.statements
    calls = get_call_defs(parsed.cat)

    def text(node: ASTNode) -> str:
        return serialize_ast_node(node, calls)

    def is_component(node: ASTNode) -> bool:
        return not node.get("fn") and node["name"] not in calls and node["name"] not in RESERVED_CALLS

    def is_action(node: ASTNode) -> bool:
        if node["k"] != "Comp":
            return False
        defn = calls.get(node["name"])
        return node["name"] == "Action" or (defn is not None and defn.get("kind") == "action")

    def is_loop(node: ASTNode) -> bool:
        defn = calls.get(node["name"])
        return (
            defn is not None
            and defn.get("kind") == "function"
            and bool(defn.get("lazy"))
            and len(node["args"]) >= 3
        )

    def resolve(name: str) -> ASTNode | None:
        target = statements.get(name)
        seen = {name}
        while target is not None and target["k"] == "Ref" and target["n"] not in seen:
            seen.add(target["n"])
            target = statements.get(target["n"])
        return target

    def renders(name: str) -> bool:
        target = resolve(name)
        return target is not None and target["k"] == "Comp" and is_component(target)

    reached: dict[str, _Found | None] = {}

    def follow(name: str) -> _Found:
        if name in reached:
            return reached[name] or _NOTHING
        reached[name] = None
        out = _Found()
        target = statements.get(name)
        if target is not None and target["k"] == "Comp" and target["name"] == "Query":
            out.queries[name] = None
            for arg in target["args"][:2]:
                walk(arg, frozenset(), _NO_BINDINGS, out)
            out.leads = True
        elif target is not None and not (target["k"] == "Comp" and target["name"] == "Mutation"):
            # Another statement: a step of the formula, unless it only lists components.
            leads = walk(target, frozenset(), _NO_BINDINGS, out)
            if leads or not out.components:
                out.via[name] = None
        reached[name] = out
        return out

    def walk(start: ASTNode, scope: frozenset[str], binds: Bindings, out: _Found) -> bool:
        skipped: set[int] = set()

        def skip(node: ASTNode) -> None:
            walk_ast(node, lambda n: skipped.add(id(n)))

        def visit(node: ASTNode) -> None:
            if id(node) in skipped:
                return
            if is_action(node):
                skip(node)
                return
            if node["k"] == "Comp" and is_component(node):
                if node.get("componentId"):
                    out.components[node["componentId"]] = None
                skip(node)
                return
            if node["k"] == "Comp" and is_loop(node):
                name = _bound_name(node["args"][1])
                inner = scope | {name} if name else scope
                # The list is read outside the loop, so its own name does not shadow it.
                for i, arg in enumerate(node["args"]):
                    if i != 1:
                        walk(arg, scope if i == 0 else inner, binds, out)
                skip(node)
                return
            if node["k"] == "StateRef" and node["n"] in result["stateDeclarations"]:
                out.state[node["n"]] = None
            if node["k"] != "Ref" or node["n"] in scope:
                return
            # A component statement, or an alias of one, renders under the name written here.
            if node["n"] not in binds and renders(node["n"]):
                out.components[node["n"]] = None
                return
            binding = binds.get(node["n"])
            if binding is not None:
                walk(binding[0], frozenset(), binding[1], out)
                return
            src = follow(node["n"])
            for key in _KEYS:
                getattr(out, key).update(getattr(src, key))
            if src.leads:
                out.leads = True

        walk_ast(start, visit)
        return out.leads

    def collect(src: ASTNode, bound: Bindings) -> dict[str, list[str]]:
        out = _Found()
        walk(src, frozenset(), bound, out)
        return {key: list(getattr(out, key)) for key in _KEYS}

    components: dict[str, Any] = {}

    def add(node: ASTNode, cid: str, bound: Bindings) -> None:
        defn = parsed.cat.get(node["name"]) if parsed.cat is not None else None
        names = [p["name"] for p in defn["params"]] if defn is not None else []
        props: dict[str, Any] = {}
        for i, name in enumerate(names):
            if i < len(node["args"]):
                arg = node["args"][i]
                props[name] = {**collect(arg, bound), "expr": text(arg)}
        components[cid] = {
            key: list(dict.fromkeys(n for prop in props.values() for n in prop[key]))
            for key in ("queries", "via", "state")
        } | {"props": props}

    def visit(start: ASTNode, bound: Bindings) -> None:
        skipped: set[int] = set()

        def on_node(node: ASTNode) -> None:
            if id(node) in skipped:
                return
            if node["k"] != "Comp":
                return
            if is_loop(node):
                name = _bound_name(node["args"][1])
                inner = dict(bound)
                if name:
                    inner[name] = (node["args"][0], bound)
                for i, arg in enumerate(node["args"]):
                    if i != 1:
                        visit(arg, bound if i == 0 else inner)
                walk_ast(node, lambda n: skipped.add(id(n)))
                return
            cid = node.get("componentId") if is_component(node) else None
            try:
                if cid:
                    add(node, cid, bound)
            except RecursionError:
                # A chain of statements too long to walk: leave this component out.
                pass

        walk_ast(start, on_node)

    try:
        orphaned = set(result["meta"]["orphaned"])
        for name, expr in statements.items():
            is_data = expr["k"] == "Comp" and expr["name"] in RESERVED_CALLS
            if name not in orphaned and not is_data:
                visit(expr, _NO_BINDINGS)
        # `card = other` renders `other`'s component under the name `card`.
        for name, expr in statements.items():
            target = resolve(name)
            if (
                name not in orphaned
                and target is not expr
                and target is not None
                and target["k"] == "Comp"
                and target.get("componentId")
            ):
                entry = components.get(target["componentId"])
                if entry is not None:
                    components[name] = entry
        # A component also shows what the components in its props read.
        deep: set[int] = set()

        def gather(entry: dict[str, Any]) -> None:
            if id(entry) in deep:
                return
            deep.add(id(entry))
            for prop in entry["props"].values():
                for child in prop["components"]:
                    inner = components.get(child)
                    if inner is None:
                        continue
                    gather(inner)
                    for key in ("queries", "via", "state"):
                        entry[key] = list(dict.fromkeys([*entry[key], *inner[key]]))

        for entry in components.values():
            gather(entry)
        formulas: dict[str, str] = {}
        for entry in components.values():
            for name in entry["via"]:
                if name not in formulas:
                    formulas[name] = text(statements[name])
        return {"components": components, "formulas": formulas}
    except RecursionError:
        # A program too deeply nested to walk.
        return None
