"""Parser for OpenUI Lang: batch, streaming, schema compilation. Port of lang-core src/parser/parser.ts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import partial
from typing import Any

from .._js import UNDEFINED, is_nullish, js_trim, js_trim_end
from ..runtime.evaluator import EvaluationContext, evaluate
from .ast import ASTNode, Statement, is_ast_node, walk_ast
from .builtins import ACTION_DEFS, BUILTIN_CALLS, is_builtin, is_reserved_call
from .expressions import parse_expression
from .lexer import tokenize
from .materialize import materialize_expr, materialize_value, with_statement, with_statement_id
from .statements import auto_close, split
from .tokens import T
from .types import (
    ComponentDef,
    JSONSchemaDef,
    LibraryJSONSchema,
    MaterializeCtx,
    MutationStatementInfo,
    ParamDef,
    ParamMap,
    ParsedStatements,
    ParseResult,
    QueryStatementInfo,
    is_element_node,
)
from .validation import get_schema_default_value, push_validation_issue

# ─── Result building ─────────────────────────────────────────────────────────


def empty_result(incomplete: bool = True) -> ParseResult:
    return ParseResult(
        root=None,
        meta={
            "incomplete": incomplete,
            "unresolved": [],
            "orphaned": [],
            "statementCount": 0,
            "errors": [],
        },
        stateDeclarations={},
        queryStatements=[],
        mutationStatements=[],
    )


def collect_query_deps(node: Any) -> list[str]:
    """All StateRef ($variable) names referenced within an AST node."""
    if not is_ast_node(node):
        return []
    refs: dict[str, None] = {}

    def visit(current: ASTNode) -> None:
        if current["k"] == "StateRef":
            refs[current["n"]] = None

    walk_ast(node, visit)
    return list(refs)


def _collect_query_reads(nodes: list[ASTNode | None]) -> list[str]:
    reads: dict[str, None] = {}
    for node in nodes:
        if node is None:
            continue

        def visit(current: ASTNode) -> None:
            if current["k"] == "RuntimeRef" and current["refType"] == "query":
                reads[current["n"]] = None

        walk_ast(node, visit)
    return list(reads)


def _find_query_cycles(queries: list[QueryStatementInfo]) -> list[list[str]]:
    """Queries that read each other's results can never run first; each loop, in statement order."""
    order = {q["statementId"]: i for i, q in enumerate(queries)}
    reads = {q["statementId"]: q.get("waitFor") or [] for q in queries}
    done: set[str] = set()
    path: list[str] = []
    cycles: list[list[str]] = []

    def visit(qid: str) -> None:
        path.append(qid)
        for dep in reads[qid]:
            if dep in path:
                cycles.append(sorted(path[path.index(dep) :], key=lambda x: order[x]))
            elif dep in reads and dep not in done:
                visit(dep)
        path.pop()
        done.add(qid)

    for q in queries:
        if q["statementId"] not in done:
            visit(q["statementId"])
    return cycles


def _state_default(value: Any, declared: dict[str, Any]) -> Any:
    """A state default evaluates once, with the defaults above it; query results read as null."""
    if is_ast_node(value):
        if not _only_builtin_functions(value):
            return None

        def get_state(name: str) -> Any:
            v = declared.get(name)
            return None if is_nullish(v) else v

        return evaluate(value, EvaluationContext(get_state=get_state, resolve_ref=lambda _n: None))
    if isinstance(value, list):
        return [_state_default(item, declared) for item in value]
    if isinstance(value, dict) and not is_element_node(value):
        return {k: _state_default(v, declared) for k, v in value.items()}
    return value


def _only_builtin_functions(node: ASTNode) -> bool:
    ok = True

    def visit(current: ASTNode) -> None:
        nonlocal ok
        if current["k"] == "Comp":
            defn = BUILTIN_CALLS.get(current["name"])
            if defn is None or defn.get("kind") != "function":
                ok = False

    walk_ast(node, visit)
    return ok


def _classify_statement(raw_id: str, id_token_type: T, expr: ASTNode) -> Statement:
    if expr["k"] == "Comp" and expr["name"] == "Query":
        return {
            "kind": "query",
            "id": raw_id,
            "call": {"callee": "Query", "args": expr["args"]},
            "expr": expr,
        }
    if expr["k"] == "Comp" and expr["name"] == "Mutation":
        return {
            "kind": "mutation",
            "id": raw_id,
            "call": {"callee": "Mutation", "args": expr["args"]},
            "expr": expr,
        }
    if id_token_type == T.StateVar:
        return {"kind": "state", "id": raw_id, "init": expr}
    return {"kind": "value", "id": raw_id, "expr": expr}


@dataclass(slots=True)
class PartialRef:
    """A `$name` at the very end of streamed text, which may still be growing (`$d` of `$dishes`)."""

    name: str
    stmt_ids: frozenset[int]


def _materialize_call_args(ctx: MaterializeCtx, args: list[ASTNode]) -> list[ASTNode]:
    return [materialize_expr(a, ctx) for a in args]


def _extract_statements(
    stmts: list[Statement], ctx: MaterializeCtx, partial_ref: PartialRef | None
) -> tuple[dict[str, Any], list[QueryStatementInfo], list[MutationStatementInfo]]:
    state_declarations: dict[str, Any] = {}
    query_statements: list[QueryStatementInfo] = []
    mutation_statements: list[MutationStatementInfo] = []

    for stmt in stmts:
        kind = stmt["kind"]
        if kind == "state":
            state_declarations[stmt["id"]] = _state_default(
                materialize_value(stmt["init"], ctx), state_declarations
            )
        elif kind == "query":
            args = with_statement(ctx, stmt["id"], partial(_materialize_call_args, ctx, stmt["call"]["args"]))
            # Aliases can hide state reads that the raw statement did not expose.
            deps = collect_query_deps(args[1] if len(args) > 1 else None)
            wait_for = _collect_query_reads([args[0] if args else None, args[1] if len(args) > 1 else None])
            info: QueryStatementInfo = {
                "statementId": stmt["id"],
                "toolAST": args[0] if len(args) > 0 else None,
                "argsAST": args[1] if len(args) > 1 else None,
                "defaultsAST": args[2] if len(args) > 2 else None,
                "refreshAST": args[3] if len(args) > 3 else None,
                "complete": True,
            }
            if deps:
                info["deps"] = deps
            if wait_for:
                info["waitFor"] = wait_for
            query_statements.append(info)
        elif kind == "mutation":
            args = with_statement(ctx, stmt["id"], partial(_materialize_call_args, ctx, stmt["call"]["args"]))
            mutation_statements.append(
                {
                    "statementId": stmt["id"],
                    "toolAST": args[0] if len(args) > 0 else None,
                    "argsAST": args[1] if len(args) > 1 else None,
                }
            )

    for cycle in _find_query_cycles(query_statements):
        with_statement(
            ctx,
            cycle[0],
            partial(push_validation_issue, ctx, "Query", "", {"code": "query-cycle", "cycle": cycle}),
        )

    # Auto-declare: any $var referenced but not declared gets a null default.
    for stmt in stmts:
        kind = stmt["kind"]
        if kind == "state":
            nodes = [stmt["init"]]
        elif kind == "value":
            nodes = [stmt["expr"]]
        elif kind in ("query", "mutation"):
            nodes = stmt["call"]["args"]
        else:
            nodes = []
        for node in nodes:
            for dep in collect_query_deps(node):
                if partial_ref is not None and dep == partial_ref.name and id(stmt) in partial_ref.stmt_ids:
                    continue
                if dep not in state_declarations:
                    state_declarations[dep] = None

    return state_declarations, query_statements, mutation_statements


def _is_component_call(node: ASTNode | None) -> bool:
    """A call to a library component: not an @ function, built-in, Query or Mutation."""
    return (
        node is not None
        and node["k"] == "Comp"
        and not node.get("fn")
        and not is_builtin(node["name"])
        and not is_reserved_call(node["name"])
    )


def _pick_entry(stmt_map: dict[str, Statement], root_name: str | None) -> tuple[str, bool] | None:
    if "root" in stmt_map:
        return "root", False
    for stmt in stmt_map.values():
        if stmt["kind"] == "value" and _is_component_call(stmt["expr"]) and stmt["expr"]["name"] == root_name:
            return stmt["id"], True
    return None


def _resolves_to_component_call(node: ASTNode | None, syms: dict[str, ASTNode]) -> bool:
    seen: set[str] = set()
    while node is not None and node["k"] == "Ref" and node["n"] not in seen:
        seen.add(node["n"])
        node = syms.get(node["n"])
    return _is_component_call(node)


def _contains_component(node: ASTNode) -> bool:
    found = False

    def visit(current: ASTNode) -> None:
        nonlocal found
        if _is_component_call(current):
            found = True

    walk_ast(node, visit)
    return found


def _stamp_component_ids(expr: ASTNode, stmt_id: str) -> None:
    """Component calls get ids: the statement's own call its name, an inline one `name.n`."""
    n = 0

    def visit(node: ASTNode) -> None:
        nonlocal n
        if _is_component_call(node):
            if node is expr:
                node["componentId"] = stmt_id
            else:
                node["componentId"] = f"{stmt_id}.{n}"
                n += 1

    walk_ast(expr, visit)


def _build_result(
    stmt_map: dict[str, Statement],
    typed_stmts: list[Statement],
    was_incomplete: bool,
    stmt_count: int,
    cat: ParamMap | None,
    root_name: str | None = None,
    partial_ref: PartialRef | None = None,
) -> ParseResult:
    entry = _pick_entry(stmt_map, root_name)

    syms: dict[str, ASTNode] = {}
    for stmt_id, stmt in stmt_map.items():
        expr = stmt["init"] if stmt["kind"] == "state" else stmt["expr"]
        syms[stmt_id] = expr
        # Stamping is deterministic, so a reused completed expression keeps its ids.
        _stamp_component_ids(expr, stmt_id)

    unres: list[str] = []
    errors: list[dict[str, Any]] = []
    unreached: set[str] = set()
    for stmt_id, stmt in stmt_map.items():
        if entry is not None and stmt_id == entry[0]:
            continue
        if stmt["kind"] in ("state", "query", "mutation"):
            continue
        unreached.add(stmt_id)

    ctx = MaterializeCtx(
        syms=syms,
        cat=cat,
        errors=errors,
        unres=unres,
        visited=set(),
        partial=was_incomplete,
        current_statement_id=entry[0] if entry is not None else None,
        unreached=unreached,
    )

    root: dict[str, Any] | None = None
    root_expression: ASTNode | None = None
    if entry is not None:
        materialized = materialize_value(syms[entry[0]], ctx)
        if is_element_node(materialized):
            root = with_statement_id(materialized, entry[0])
        elif is_ast_node(materialized) and _contains_component(materialized):
            root_expression = materialized

    state_declarations, query_statements, mutation_statements = _extract_statements(
        typed_stmts, ctx, partial_ref
    )

    # Streaming consumers drop parser errors until the stream ends: this reads as a stream-end check.
    ctx.current_statement_id = entry[0] if entry is not None else None
    component = root_name or ""
    if entry is None:
        push_validation_issue(ctx, component, "", {"code": "no-root", "reason": "missing"})
    elif (
        root is None and root_expression is None and not _resolves_to_component_call(syms.get(entry[0]), syms)
    ):
        push_validation_issue(ctx, component, "", {"code": "no-root", "reason": "not-component"})
    elif entry[1]:
        push_validation_issue(
            ctx, component, "", {"code": "no-root", "reason": "fallback" if root is not None else "missing"}
        )

    # With no entry nothing is reachable; no-root alone describes the problem.
    orphaned = [sid for sid in stmt_map if sid in unreached] if entry is not None else []

    result = ParseResult(
        root=root,
        meta={
            "incomplete": was_incomplete,
            "unresolved": unres,
            "orphaned": orphaned,
            "statementCount": stmt_count,
            "errors": errors,
        },
        stateDeclarations=state_declarations,
        queryStatements=query_statements,
        mutationStatements=mutation_statements,
    )
    if root_expression is not None:
        result["rootExpression"] = root_expression
    result.parsed = ParsedStatements(statements=syms, cat=cat)
    return result


# ─── Preprocessing ───────────────────────────────────────────────────────────

_JS_WS = "[ \t\n\r\f\v\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]"
# Text that starts an OpenUI Lang statement (`name =` or `$name =`).
_STATEMENT_START = re.compile(rf"^{_JS_WS}*\$?[A-Za-z_][A-Za-z0-9_]*{_JS_WS}*=(?!=)")
# A line that starts with ```, then an optional tag and the rest of the line.
_FENCE_LINE = re.compile(r"^[ \t]*```[ \t]*([A-Za-z0-9_.+-]*)[ \t]*(.*?)[ \t]*\r?$")
_LEADING_COMMENTS = re.compile(rf"^({_JS_WS}*(?://|#)[^\n]*\n)+")


def _opener_code(tag: str, rest: str) -> str | None:
    """Code on a fence opener's line (```openui root = ... or ```root = ...), or None."""
    if _STATEMENT_START.search(rest):
        return rest
    if tag and re.match(r"=(?!=)", rest):
        return tag + " " + rest
    return None


def _scan_code(line: str, state: dict[str, Any]) -> None:
    """String and bracket state after a line of code: an open "..." string, and bracket depth."""
    i = 0
    while i < len(line):
        c = line[i]
        if state["open"]:
            if c == "\\":
                i += 1
            elif c == '"':
                state["open"] = False
        elif c == '"':
            state["open"] = True
        elif c in "([{":
            state["depth"] += 1
        elif c in ")]}" and state["depth"] > 0:
            state["depth"] -= 1
        i += 1


def _starts_program(block: str) -> bool:
    return _STATEMENT_START.search(_LEADING_COMMENTS.sub("", block)) is not None


def strip_fences(input_text: str) -> str:
    """Extract the program from markdown code fences, or return the input when no fence holds one."""
    if "```" not in input_text:
        return input_text
    blocks: list[str] = []
    outside: list[str] = []
    body: list[str] | None = None
    script = False
    scan: dict[str, Any] = {"open": False, "depth": 0}
    for line in input_text.split("\n"):
        fence = None if scan["open"] else _FENCE_LINE.match(line)
        if fence is None:
            if script:
                continue
            (body if body is not None else outside).append(line)
            # Code lines are scanned for strings: every line inside a fence, and outside one a
            # statement and its continuation lines, so a quote in prose like `5"` is harmless.
            if scan["open"] or scan["depth"] > 0 or body is not None or _STATEMENT_START.search(line):
                _scan_code(line, scan)
            continue
        scan["depth"] = 0  # a fence line ends any statement
        tag, rest = fence.group(1), fence.group(2)
        if body is not None:
            # Any fence line closes an open fence; what follows it on that line is ignored.
            if not script:
                blocks.append("\n".join(body))
            body = None
            script = False
            continue
        if "```" in rest:
            continue  # a ``` pair on one line is inline code in prose
        code = _opener_code(tag, rest)
        script = tag.lower() == "openui-js"
        body = [] if code is None else [code]
    if body is not None and not script:
        blocks.append("\n".join(body))  # unterminated (streaming)
    if any(_starts_program(b) for b in blocks):
        return "\n".join(blocks)
    # No fence starts a program: use an unfenced program (a stray closing ```, or ```js helpers).
    unfenced = any(_STATEMENT_START.search(line) for line in outside)
    if unfenced or all(js_trim(b) == "" for b in blocks):
        return "\n".join(outside)
    return "\n".join(blocks)


def _strip_comments(input_text: str) -> str:
    """Strip // and # line comments outside of strings (both " and ' delimiters)."""
    in_str: str | None = None
    out: list[str] = []
    for line in input_text.split("\n"):
        i = 0
        cut: str | None = None
        while i < len(line):
            c = line[i]
            if in_str:
                if c == "\\" and i + 1 < len(line):
                    i += 1
                elif c == in_str:
                    in_str = None
            elif c in "\"'":
                in_str = c
            elif c == "#" or line.startswith("//", i):
                cut = js_trim_end(line[:i])
                break
            i += 1
        out.append(cut if cut is not None else line)
    return "\n".join(out)


def _preprocess(input_text: str) -> str:
    return js_trim(_strip_comments(strip_fences(js_trim(input_text))))


# ─── Public API ──────────────────────────────────────────────────────────────


def parse(input_text: str, cat: ParamMap, root_name: str | None = None) -> ParseResult:
    """Parse a complete OpenUI Lang string in one pass (may be partial/streaming text)."""
    trimmed = _preprocess(input_text)
    if not trimmed:
        return empty_result()

    text, was_incomplete = auto_close(trimmed)
    stmts = split(tokenize(text))
    if not stmts:
        return empty_result(was_incomplete)

    stmt_map: dict[str, Statement] = {}
    for s in stmts:
        expr = parse_expression(s.tokens)
        stmt_map[s.id] = _classify_statement(s.id, s.id_token_type, expr)
    typed_stmts = list(stmt_map.values())

    return _build_result(stmt_map, typed_stmts, was_incomplete, len(stmt_map), cat, root_name)


class StreamParser:
    """Feed chunks (push) or full text (set); completed statements are parsed once and kept."""

    def __init__(self, cat: ParamMap, root_name: str | None = None) -> None:
        self._cat = cat
        self._root_name = root_name
        self._buf = ""
        self._cleaned = ""
        self._completed_end = 0
        self._completed_stmt_map: dict[str, Statement] = {}
        self._completed_count = 0

    def _add_stmt(self, text: str) -> None:
        t = js_trim(text)
        if not t:
            return
        for s in split(tokenize(t)):
            expr = parse_expression(s.tokens)
            self._completed_stmt_map[s.id] = _classify_statement(s.id, s.id_token_type, expr)
            self._completed_count += 1

    def _refresh_cleaned(self) -> None:
        nxt = _preprocess(self._buf)
        if not nxt.startswith(self._cleaned[: self._completed_end]):
            self._completed_end = 0
            self._completed_stmt_map.clear()
            self._completed_count = 0
        self._cleaned = nxt

    def _scan_new_completed(self) -> int:
        depth = 0
        ternary_depth = 0
        in_str: str | None = None
        esc = False
        stmt_start = self._completed_end
        cleaned = self._cleaned

        i = self._completed_end
        while i < len(cleaned):
            c = cleaned[i]
            if esc:
                esc = False
                i += 1
                continue
            if c == "\\" and in_str:
                esc = True
                i += 1
                continue
            if in_str:
                if c == in_str:
                    in_str = None
                i += 1
                continue
            if c in "\"'":
                in_str = c
                i += 1
                continue

            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(0, depth - 1)
            elif c == "?" and depth == 0:
                ternary_depth += 1
            elif c == ":" and depth == 0 and ternary_depth > 0:
                ternary_depth -= 1
            elif c == "\n" and depth <= 0 and ternary_depth <= 0:
                peek = i + 1
                while peek < len(cleaned) and cleaned[peek] in " \t\r\n":
                    peek += 1
                if peek < len(cleaned) and (
                    cleaned[peek] == "?" or (cleaned[peek] == ":" and ternary_depth > 0)
                ):
                    i += 1
                    continue
                t = js_trim(cleaned[stmt_start:i])
                if t:
                    self._add_stmt(t)
                stmt_start = i + 1
                self._completed_end = i + 1
            i += 1

        return stmt_start

    def _current_result(self, complete: bool = False) -> ParseResult:
        self._refresh_cleaned()
        pending_start = self._scan_new_completed()
        pending_text = js_trim(self._cleaned[pending_start:])

        if not pending_text:
            if self._completed_count == 0:
                return empty_result()
            return _build_result(
                self._completed_stmt_map,
                list(self._completed_stmt_map.values()),
                False,
                self._completed_count,
                self._cat,
                self._root_name,
            )

        closed, was_incomplete = auto_close(pending_text)
        stmts = split(tokenize(closed))

        if not stmts:
            if self._completed_count == 0:
                return empty_result(was_incomplete)
            return _build_result(
                self._completed_stmt_map,
                list(self._completed_stmt_map.values()),
                was_incomplete,
                self._completed_count,
                self._cat,
                self._root_name,
            )

        # New ids render progressively; existing ids are replaced only when the pending
        # expression no longer needs automatic closing.
        all_stmt_map = dict(self._completed_stmt_map)
        pending_stmts: list[Statement] = []
        for s in stmts:
            if s.id in self._completed_stmt_map and was_incomplete:
                continue
            expr = parse_expression(s.tokens)
            stmt = _classify_statement(s.id, s.id_token_type, expr)
            all_stmt_map[s.id] = stmt
            pending_stmts.append(stmt)

        # A $name ending the raw text may still be growing: skip it unless the stream is
        # complete or the same name already appears in full in the pending text.
        tail_match = re.search(r"\$[A-Za-z0-9_]+\Z", self._buf) if not complete else None
        tail = tail_match.group(0) if tail_match else None
        tail_name: str | None = None
        if tail and pending_text.endswith(tail):
            before = pending_text[: -len(tail)]
            if not re.search(re.escape(tail) + r"(?![A-Za-z0-9_])", before):
                tail_name = tail

        partial_ref = (
            PartialRef(name=tail_name, stmt_ids=frozenset(id(s) for s in pending_stmts))
            if tail_name
            else None
        )
        return _build_result(
            all_stmt_map,
            list(all_stmt_map.values()),
            was_incomplete,
            self._completed_count + len(stmts),
            self._cat,
            self._root_name,
            partial_ref,
        )

    def _reset(self) -> None:
        self._buf = ""
        self._cleaned = ""
        self._completed_end = 0
        self._completed_stmt_map.clear()
        self._completed_count = 0

    def push(self, chunk: str, complete: bool = False) -> ParseResult:
        """Feed the next stream chunk and get the latest ParseResult."""
        self._buf += chunk
        return self._current_result(complete)

    def set(self, full_text: str, complete: bool = False) -> ParseResult:
        """Set the full text; diffs against the buffer, resets when the text was replaced."""
        if len(full_text) < len(self._buf) or not full_text.startswith(self._buf):
            self._reset()
        delta = full_text[len(self._buf) :]
        if delta:
            self._buf += delta
        return self._current_result(complete)

    def get_result(self, complete: bool = False) -> ParseResult:
        """The latest ParseResult without consuming new data."""
        return self._current_result(complete)


def create_stream_parser(cat: ParamMap, root_name: str | None = None) -> StreamParser:
    return StreamParser(cat, root_name)


# ─── Schema compilation ──────────────────────────────────────────────────────

DataDefs = dict[str, Any]


def _inline_data_refs(node: Any, defs: DataDefs, inlining: frozenset[str] = frozenset()) -> Any:
    """{$ref: "#/$defs/Format", default: "x"} -> its body plus the keys beside the $ref.

    A named type that refers to itself stays a $ref inside its own body, so inlining ends.
    """
    if isinstance(node, dict):
        ref = node.get("$ref")
        beside = {k: v for k, v in node.items() if k != "$ref"}
        if isinstance(ref, str):
            if ref not in defs or ref in inlining:
                return node
            body = _inline_data_refs(defs[ref], defs, inlining | {ref})
            return {**(body if isinstance(body, dict) else {}), **beside}
        copy = dict(node)
        changed = False
        for key, value in node.items():
            copy[key] = _inline_data_refs(value, defs, inlining)
            changed = changed or copy[key] is not value
        return copy if changed else node
    if isinstance(node, list):
        copy_list = [_inline_data_refs(v, defs, inlining) for v in node]
        changed = any(a is not b for a, b in zip(copy_list, node, strict=False))
        return copy_list if changed else node
    return node


def _compile_params(defn: JSONSchemaDef, defs: DataDefs) -> list[ParamDef]:
    properties = defn.get("properties") or {}
    required = defn.get("required") or []
    params: list[ParamDef] = []
    for key in properties:
        schema = _inline_data_refs(properties[key], defs) if defs else properties[key]
        param: ParamDef = {"name": key, "required": key in required, "schema": schema}
        default = get_schema_default_value(schema)
        if default is not UNDEFINED:
            param["defaultValue"] = default
        params.append(param)
    return params


def compile_schema(schema: LibraryJSONSchema) -> ParamMap:
    """Compile a library JSON Schema document into the parser's param map and call registry."""
    map_ = ParamMap()
    properties = schema.get("properties")
    components = set(properties.keys()) if properties is not None else None
    # Action $defs and named prop types are data shapes, never components.
    defs: DataDefs = {}
    action_names = set(ACTION_DEFS) | set((schema.get("actions") or {}).keys())
    all_defs = schema.get("$defs") or {}
    for name, body in all_defs.items():
        # zod names an untagged recursive type __schema0; validation does not follow it.
        if re.fullmatch(r"__schema\d+", name):
            continue
        is_data = (name not in components) if components is not None else (name in action_names)
        if is_data:
            defs[f"#/$defs/{name}"] = body
    for name, defn in all_defs.items():
        if components is not None:
            if name not in components:
                continue
        elif f"#/$defs/{name}" in defs:
            continue
        map_[name] = ComponentDef(params=_compile_params(defn, defs))

    map_.call_defs = dict(BUILTIN_CALLS)
    for name, fn in (schema.get("functions") or {}).items():
        map_.call_defs[name] = {"kind": "function", "params": _compile_params(fn["params"], defs)}
    for name, action in (schema.get("actions") or {}).items():
        map_.call_defs[name] = {"kind": "action", "params": _compile_params(action["params"], defs)}
    return map_


class Parser:
    """A parser bound to one library schema."""

    def __init__(self, schema: LibraryJSONSchema, root_name: str | None = None) -> None:
        self._param_map = compile_schema(schema)
        self._root_name = root_name

    def parse(self, input_text: str) -> ParseResult:
        return parse(input_text, self._param_map, self._root_name)


def create_parser(schema: LibraryJSONSchema, root_name: str | None = None) -> Parser:
    """Create a parser from a library JSON Schema document (library.to_json_schema())."""
    return Parser(schema, root_name)


def create_streaming_parser(schema: LibraryJSONSchema, root_name: str | None = None) -> StreamParser:
    """Create a streaming parser from a library JSON Schema document."""
    return create_stream_parser(compile_schema(schema), root_name)
