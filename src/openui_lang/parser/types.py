"""Parser types for OpenUI Lang. Port of lang-core src/parser/types.ts.

Shapes that end up in JSON (element nodes, errors, parse results) stay dicts with their TS key
spellings; internal bookkeeping uses dataclasses.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, NotRequired, TypedDict

from .ast import ASTNode

# ─── JSON Schema shapes (dynamic dicts) ──────────────────────────────────────

JSONSchemaProperty = dict[str, Any]
JSONSchemaDef = dict[str, Any]
LibraryJSONSchema = dict[str, Any]
FunctionSchema = dict[str, Any]


class ParamDef(TypedDict):
    name: str
    required: bool
    defaultValue: NotRequired[Any]
    schema: NotRequired[Any]


class CallDef(TypedDict):
    kind: str  # "function" | "action"
    params: list[ParamDef]
    builtin: NotRequired[bool]
    lazy: NotRequired[bool]


class ComponentDef(TypedDict):
    params: list[ParamDef]


class ParamMap(dict[str, ComponentDef]):
    """Component name -> params; `call_defs` holds the call registry (TS attaches it as a property).

    A hand-built map without call_defs falls back to the built-ins, as `cat?.callDefs ?? BUILTIN_CALLS`.
    """

    __slots__ = ("call_defs",)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.call_defs: dict[str, CallDef] | None = None


# ─── Element nodes ───────────────────────────────────────────────────────────

ElementNode = dict[str, Any]


def is_element_node(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    return (
        value.get("type") == "element"
        and isinstance(value.get("typeName"), str)
        and isinstance(value.get("props"), dict)
        and isinstance(value.get("partial"), bool)
    )


# ─── Errors ──────────────────────────────────────────────────────────────────

ValidationError = dict[str, Any]
OpenUIError = dict[str, Any]


class BuiltinActionType(StrEnum):
    ContinueConversation = "continue_conversation"
    OpenUrl = "open_url"


ActionStep = dict[str, Any]
ActionPlan = dict[str, Any]
ActionEvent = dict[str, Any]


# ─── Materialization context ─────────────────────────────────────────────────


@dataclass(slots=True)
class MaterializeCtx:
    syms: dict[str, ASTNode]
    cat: ParamMap | None
    errors: list[ValidationError]
    unres: list[str]
    visited: set[str]
    partial: bool
    current_statement_id: str | None = None
    unreached: set[str] | None = None
    memo: dict[str, Any] | None = None


# ─── Query / mutation statements ─────────────────────────────────────────────


class QueryStatementInfo(TypedDict):
    statementId: str
    toolAST: ASTNode | None
    argsAST: ASTNode | None
    defaultsAST: ASTNode | None
    refreshAST: ASTNode | None
    deps: NotRequired[list[str]]
    waitFor: NotRequired[list[str]]
    complete: bool


class MutationStatementInfo(TypedDict):
    statementId: str
    toolAST: ASTNode | None
    argsAST: ASTNode | None


# ─── Parse result ────────────────────────────────────────────────────────────


@dataclass(slots=True)
class ParsedStatements:
    """Each parse result's statements as parsed, by name, and its library (for data_sources)."""

    statements: dict[str, ASTNode]
    cat: ParamMap | None


_UNCOMPUTED = object()


class ParseResult(dict[str, Any]):
    """The output of one parse: root, meta, stateDeclarations, queryStatements, mutationStatements.

    A dict so it stays JSON-shaped; `parsed` carries what TS keeps in a WeakMap beside it.
    """

    __slots__ = ("parsed", "sources_cache")

    parsed: ParsedStatements | None
    sources_cache: Any

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.parsed = None
        self.sources_cache = _UNCOMPUTED
