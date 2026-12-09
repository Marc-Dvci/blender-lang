"""Edit/merge for OpenUI Lang. Port of lang-core src/parser/merge.ts."""

from __future__ import annotations

from .._js import js_trim_end
from .ast import ASTNode, walk_ast
from .expressions import parse_expression
from .lexer import tokenize
from .parser import strip_fences
from .statements import split


def _parse_statements(input_text: str) -> list[tuple[str, ASTNode, str]]:
    """Split with the parser's own split() and keep each statement's source text."""
    out = []
    for stmt in split(tokenize(input_text)):
        raw = js_trim_end(input_text[stmt.start : stmt.end])
        out.append((stmt.id, parse_expression(stmt.tokens), raw))
    return out


def _collect_refs(node: ASTNode, out: set[str]) -> None:
    def visit(current: ASTNode) -> None:
        if current["k"] in ("Ref", "RuntimeRef"):
            out.add(current["n"])

    walk_ast(node, visit)


def _gc_unreachable(
    order: list[str], merged: dict[str, str], asts: dict[str, ASTNode], root_id: str
) -> None:
    """Remove statements unreachable from root; $state variables are always kept."""
    if root_id not in asts:
        return

    reachable = {root_id}
    queue = [root_id]
    while queue:
        qid = queue.pop()
        ast = asts.get(qid)
        if ast is None:
            continue
        refs: set[str] = set()
        _collect_refs(ast, refs)
        for ref in refs:
            if ref not in reachable and ref in asts:
                reachable.add(ref)
                queue.append(ref)

    for sid in order:
        if sid.startswith("$"):
            reachable.add(sid)

    for i in range(len(order) - 1, -1, -1):
        if order[i] not in reachable:
            merged.pop(order[i], None)
            del order[i]


def merge_statements(existing: str, patch: str, root_id: str = "root") -> str:
    """Merge a patch into a program by name; unreachable statements are garbage-collected."""
    existing_stmts = _parse_statements(existing)
    patch_stmts = _parse_statements(strip_fences(patch))

    if not existing_stmts:
        return "\n".join(raw for _, _, raw in patch_stmts)
    if not patch_stmts:
        return existing

    merged: dict[str, str] = {}
    asts: dict[str, ASTNode] = {}
    order: list[str] = []

    for sid, ast, raw in existing_stmts:
        if sid not in merged:
            order.append(sid)
        merged[sid] = raw
        asts[sid] = ast

    for sid, ast, raw in patch_stmts:
        if ast["k"] == "Null":
            # `name = null` in a patch means "delete this statement".
            merged.pop(sid, None)
            asts.pop(sid, None)
            if sid in order:
                order.remove(sid)
            continue
        if sid not in merged:
            order.append(sid)
        merged[sid] = raw
        asts[sid] = ast

    _gc_unreachable(order, merged, asts, root_id)

    return "\n".join(merged[sid] for sid in order if sid in merged)
