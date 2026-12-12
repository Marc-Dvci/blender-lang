"""Reactive data fetching: Query() and Mutation(). Port of lang-core src/runtime/queryManager.ts."""

from __future__ import annotations

import asyncio
import inspect
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from .._js import UNDEFINED, is_nullish, json_stringify, strict_equals
from ..parser.types import OpenUIError, QueryStatementInfo
from .evaluator import EvaluationContext, evaluate
from .mcp import McpToolError
from .tool_provider import ToolNotFoundError


class ToolProvider(Protocol):
    """Runs Query() and Mutation() tools: an MCP client, a function map, or any backend."""

    def call_tool(self, tool_name: str, args: dict[str, Any]) -> Any: ...


# ── Public node shapes (dicts, TS key spellings) ─────────────────────────────


@dataclass(slots=True)
class _QueryEntry:
    tool_name: str
    args: Any
    defaults: Any
    cache_key: str
    prev_cache_key: str | None = None
    loading: bool = False
    ever_fetched: bool = False
    refresh_interval: float = 0.0
    timer: asyncio.TimerHandle | None = None
    needs_refetch: bool = False
    waiting: bool = False
    wait_for: list[str] | None = None
    error: OpenUIError | None = None


@dataclass(slots=True)
class _MutationEntry:
    tool_name: str
    result: dict[str, Any]
    error: OpenUIError | None = None


@dataclass(slots=True)
class _CacheEntry:
    data: Any = UNDEFINED
    in_flight: bool = False
    failed: bool = False


def _stable_value(value: Any) -> Any:
    """The JSON.stringify replacer: sorted keys, markers for values JSON drops or merges."""
    if value is UNDEFINED or callable(value):
        return "__undefined__"
    if isinstance(value, float):
        if math.isnan(value):
            return "__NaN__"
        if value == math.inf:
            return "__Inf__"
        if value == -math.inf:
            return "__-Inf__"
    if isinstance(value, dict):
        return {k: _stable_value(value[k]) for k in sorted(value.keys())}
    if isinstance(value, list):
        return [_stable_value(v) for v in value]
    return value


def _stable_stringify(value: Any) -> str:
    return json_stringify(_stable_value(value)) or "null"


def _build_cache_key(tool_name: str, args: Any, deps: Any) -> str:
    deps_key = "::" + _stable_stringify(deps) if not is_nullish(deps) else ""
    return f"{tool_name}::{_stable_stringify(args)}{deps_key}"


def _to_query_node(
    statement: QueryStatementInfo,
    context: EvaluationContext,
    extra_deps: Callable[[str], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    tool_name = evaluate(statement["toolAST"], context) if statement["toolAST"] is not None else ""
    deps: dict[str, Any] = {}
    for ref in statement.get("deps") or []:
        deps[ref] = context.get_state(ref)
    if extra_deps is not None:
        deps.update(extra_deps(tool_name) or {})
    return {
        "statementId": statement["statementId"],
        "toolName": tool_name,
        "args": evaluate(statement["argsAST"], context) if statement["argsAST"] is not None else None,
        "defaults": evaluate(statement["defaultsAST"], context)
        if statement["defaultsAST"] is not None
        else None,
        "refreshInterval": (
            evaluate(statement["refreshAST"], context) if statement["refreshAST"] is not None else UNDEFINED
        ),
        "deps": deps if deps else UNDEFINED,
        "complete": statement["complete"],
        "waitFor": statement.get("waitFor"),
    }


class QueryManager:
    """One manager per message: queries, mutations, their cache and subscriptions."""

    def __init__(
        self, tool_provider: ToolProvider | None, loop: asyncio.AbstractEventLoop | None = None
    ) -> None:
        self._tool_provider = tool_provider
        self._loop = loop
        self._queries: dict[str, _QueryEntry] = {}
        self._mutations: dict[str, _MutationEntry] = {}
        self._cache: dict[str, _CacheEntry] = {}
        self._listeners: list[Callable[[], None]] = []
        self._snapshot: dict[str, Any] = {
            "__openui_loading": [],
            "__openui_refetching": [],
            "__openui_errors": [],
        }
        self._snapshot_json = json_stringify(self._snapshot)
        self._disposed = False
        self._generation = 0
        self._statements: list[QueryStatementInfo] = []
        self._to_node: Callable[[QueryStatementInfo], dict[str, Any]] | None = None
        self._nodes: dict[str, dict[str, Any]] = {}
        self._seen: dict[str, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()

    def _get_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        return self._loop

    # ── Snapshot & notification ──────────────────────────────────────────────

    def _rebuild_snapshot(self) -> bool:
        out: dict[str, Any] = {"__openui_loading": [], "__openui_refetching": [], "__openui_errors": []}
        for sid, q in self._queries.items():
            out[sid] = self.get_result(sid)
            if self._is_pending(sid):
                out["__openui_loading"].append(sid)
                if q.ever_fetched:
                    out["__openui_refetching"].append(sid)
            if q.error is not None:
                out["__openui_errors"].append(q.error)
        for sid, m in self._mutations.items():
            out[sid] = m.result
            if m.error is not None:
                out["__openui_errors"].append(m.error)
        try:
            out_json = json_stringify(out)
            if out_json == self._snapshot_json:
                return False
            self._snapshot = out
            self._snapshot_json = out_json
        except ValueError:
            self._snapshot = out
            self._snapshot_json = ""
        return True

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    # ── Fetch execution ──────────────────────────────────────────────────────

    def _execute_fetch(self, cache_key: str, statement_id: str) -> None:
        if self._tool_provider is None:
            return
        q = self._queries.get(statement_id)
        if q is None:
            return
        entry = self._cache.get(cache_key)
        if entry is None:
            entry = _CacheEntry(in_flight=True)
            self._cache[cache_key] = entry
        else:
            entry.in_flight = True
        q.loading = True
        self._rebuild_snapshot()
        self._notify()
        task = self._get_loop().create_task(
            self._fetch_async(cache_key, statement_id, entry, q.tool_name, q.args)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _fetch_async(
        self, fetch_key: str, statement_id: str, entry: _CacheEntry, tool_name: str, args: Any
    ) -> None:
        try:
            try:
                result = self._tool_provider.call_tool(tool_name, args if args is not None else {})  # type: ignore[union-attr]
                data = await result if inspect.isawaitable(result) else result
                if self._disposed:
                    return
                current = self._queries.get(statement_id)
                if current is None or current.cache_key != fetch_key:
                    entry.in_flight = False
                    return
                entry.data = None if is_nullish(data) else data
                entry.failed = False
                current.ever_fetched = True
                for q in self._queries.values():
                    if q.cache_key == fetch_key:
                        q.error = None
                if current.prev_cache_key and current.prev_cache_key != fetch_key:
                    prev_key = current.prev_cache_key
                    current.prev_cache_key = None
                    self._cleanup_cache_entry(prev_key)
            except Exception as err:
                if isinstance(err, ToolNotFoundError):
                    failure: dict[str, Any] = {
                        "code": "tool-not-found",
                        "message": f'Query tool "{tool_name}" not found',
                    }
                    if err.available_tools:
                        failure["hint"] = f"Available tools: {', '.join(err.available_tools)}"
                elif isinstance(err, McpToolError):
                    failure = {
                        "code": "mcp-error",
                        "message": f'Query "{tool_name}" returned an error: {err.tool_error_text}',
                    }
                else:
                    failure = {"code": "tool-error", "message": f'Query "{tool_name}" failed: {err}'}
                for sid, q in self._queries.items():
                    if q.cache_key != fetch_key:
                        continue
                    q.error = {
                        "source": "query",
                        "statementId": sid,
                        "component": "Query",
                        "toolName": tool_name,
                        **failure,
                    }
                    entry.failed = True
        finally:
            entry.in_flight = False
            current = self._queries.get(statement_id)
            if current is not None and current.cache_key == fetch_key:
                current.loading = False
                if self._rebuild_snapshot():
                    self._notify()
                if current.needs_refetch:
                    current.needs_refetch = False
                    self._execute_fetch(current.cache_key, statement_id)
            else:
                if self._rebuild_snapshot():
                    self._notify()
            self._reevaluate_readers()

    def _cleanup_cache_entry(self, cache_key: str) -> None:
        for q in self._queries.values():
            if q.cache_key == cache_key or q.prev_cache_key == cache_key:
                return
        self._cache.pop(cache_key, None)

    # ── Query evaluation ─────────────────────────────────────────────────────

    def _build_node(self, statement: QueryStatementInfo) -> dict[str, Any]:
        reads: dict[str, Any] = {}
        for qid in statement.get("waitFor") or []:
            reads[qid] = self._get_data(qid)
        assert self._to_node is not None
        node = self._to_node(statement)
        self._seen[statement["statementId"]] = reads
        self._nodes[statement["statementId"]] = node
        return node

    def evaluate_statements(
        self,
        statements: list[QueryStatementInfo],
        context: EvaluationContext,
        extra_deps: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        """Run ParseResult.queryStatements; readers wait for the results they read."""
        if self._disposed:
            return
        self._statements = statements
        self._to_node = lambda statement: _to_query_node(statement, context, extra_deps)
        self._nodes.clear()
        self._seen.clear()
        self._apply_nodes([self._build_node(s) for s in statements])
        self._reevaluate_readers()

    def _reevaluate_readers(self) -> None:
        """Re-evaluate readers whose waited-on result changed; each round follows one link."""
        for _round in range(len(self._statements) + 1):
            if self._disposed or self._to_node is None:
                return
            stale = []
            for s in self._statements:
                seen_reads = self._seen.get(s["statementId"], {})
                if any(
                    not strict_equals(self._get_data(qid), seen_reads.get(qid, UNDEFINED))
                    for qid in s.get("waitFor") or []
                ):
                    stale.append(s)
            if not stale:
                return
            stale_ids = {s["statementId"] for s in stale}
            self._apply_nodes(
                [
                    self._build_node(s) if s["statementId"] in stale_ids else self._nodes[s["statementId"]]
                    for s in self._statements
                ]
            )

    def evaluate_queries(self, query_nodes: list[dict[str, Any]]) -> None:
        """Run already-evaluated queries; they do not wait for each other."""
        self._statements = []
        self._to_node = None
        self._nodes.clear()
        self._seen.clear()
        self._apply_nodes(query_nodes)

    def _apply_nodes(self, query_nodes: list[dict[str, Any]]) -> None:
        if self._disposed:
            return
        active_ids = {n["statementId"] for n in query_nodes}

        for sid in list(self._queries):
            if sid not in active_ids:
                q = self._queries.pop(sid)
                if q.timer is not None:
                    q.timer.cancel()
                self._cleanup_cache_entry(q.cache_key)
                if q.prev_cache_key:
                    self._cleanup_cache_entry(q.prev_cache_key)

        for node in query_nodes:
            if not node["complete"]:
                continue
            sid = node["statementId"]
            cache_key = _build_cache_key(node["toolName"], node["args"], node.get("deps"))
            existing = self._queries.get(sid)
            if existing is not None:
                if existing.cache_key != cache_key:
                    existing.prev_cache_key = existing.cache_key
                existing.tool_name = node["toolName"]
                existing.args = node["args"]
                existing.defaults = node["defaults"]
                existing.cache_key = cache_key
            else:
                existing = _QueryEntry(
                    tool_name=node["toolName"],
                    args=node["args"],
                    defaults=node["defaults"],
                    cache_key=cache_key,
                )
                self._queries[sid] = existing
            q = existing

            q.wait_for = node.get("waitFor")
            q.waiting = any(self._get_data(dep) is UNDEFINED for dep in q.wait_for or [])
            if q.waiting:
                continue

            entry = self._cache.get(cache_key)
            settled = entry is not None and (entry.data is not UNDEFINED or entry.failed)
            if self._tool_provider is not None and not settled and not (entry and entry.in_flight):
                self._execute_fetch(cache_key, sid)

            raw_interval = node.get("refreshInterval")
            new_interval = 0.0 if is_nullish(raw_interval) else float(raw_interval or 0)
            if new_interval != q.refresh_interval:
                if q.timer is not None:
                    q.timer.cancel()
                    q.timer = None
                if new_interval > 0:
                    q.timer = self._start_timer(q, sid, new_interval)
                q.refresh_interval = new_interval

        if self._rebuild_snapshot():
            self._notify()

    def _start_timer(self, q: _QueryEntry, statement_id: str, interval: float) -> asyncio.TimerHandle:
        loop = self._get_loop()
        handle: asyncio.TimerHandle | None = None

        def tick() -> None:
            nonlocal handle
            if not (self._disposed or self._tool_provider is None or q.waiting):
                entry = self._cache.get(q.cache_key)
                if entry is None or not entry.in_flight:
                    self._execute_fetch(q.cache_key, statement_id)
            handle = loop.call_later(interval, tick)
            q.timer = handle

        handle = loop.call_later(interval, tick)
        return handle

    # ── Query accessors ──────────────────────────────────────────────────────

    def _get_data(self, statement_id: str) -> Any:
        """Fetched result, or the previous one while refetching; UNDEFINED before the first."""
        q = self._queries.get(statement_id)
        if q is None:
            return UNDEFINED
        entry = self._cache.get(q.cache_key)
        data = entry.data if entry is not None else UNDEFINED
        if data is not UNDEFINED or not q.prev_cache_key:
            return data
        prev = self._cache.get(q.prev_cache_key)
        return prev.data if prev is not None else UNDEFINED

    def _is_pending(self, statement_id: str, seen: set[str] | None = None) -> bool:
        seen = seen if seen is not None else set()
        q = self._queries.get(statement_id)
        if q is None or statement_id in seen:
            return False
        seen.add(statement_id)
        return q.loading or (q.waiting and any(self._is_pending(dep, seen) for dep in q.wait_for or []))

    def get_result(self, statement_id: str) -> Any:
        q = self._queries.get(statement_id)
        if q is None:
            return None
        data = self._get_data(statement_id)
        return data if data is not UNDEFINED else q.defaults

    def get_call(self, statement_id: str) -> dict[str, Any] | None:
        q = self._queries.get(statement_id)
        return {"toolName": q.tool_name, "args": q.args} if q is not None else None

    def is_loading(self, statement_id: str) -> bool:
        return self._is_pending(statement_id)

    def is_any_loading(self) -> bool:
        return any(q.loading for q in self._queries.values())

    def invalidate(self, statement_ids: list[str] | None = None) -> None:
        if self._disposed or self._tool_provider is None:
            return
        targets = (
            [sid for sid in statement_ids if sid in self._queries] if statement_ids else list(self._queries)
        )
        for sid in targets:
            q = self._queries.get(sid)
            if q is None or q.waiting:
                continue
            entry = self._cache.get(q.cache_key)
            if entry is not None and entry.in_flight:
                q.needs_refetch = True
            else:
                self._execute_fetch(q.cache_key, sid)

    # ── Mutation methods ─────────────────────────────────────────────────────

    def register_mutations(self, nodes: list[dict[str, Any]]) -> None:
        active_ids = {n["statementId"] for n in nodes}
        for sid in list(self._mutations):
            if sid not in active_ids:
                del self._mutations[sid]
        for node in nodes:
            existing = self._mutations.get(node["statementId"])
            if existing is not None:
                if existing.tool_name != node["toolName"]:
                    existing.tool_name = node["toolName"]
                    existing.result = {"status": "idle", "data": None, "error": None}
                    existing.error = None
            else:
                self._mutations[node["statementId"]] = _MutationEntry(
                    tool_name=node["toolName"], result={"status": "idle"}
                )
        if self._rebuild_snapshot():
            self._notify()

    async def fire_mutation(
        self,
        statement_id: str,
        evaluated_args: dict[str, Any],
        refresh_query_ids: list[str] | None = None,
    ) -> bool:
        if self._disposed or self._tool_provider is None:
            return False
        m = self._mutations.get(statement_id)
        if m is None:
            return False
        if m.result["status"] == "loading":
            return False

        gen = self._generation
        m.result = {"status": "loading"}
        self._rebuild_snapshot()
        self._notify()

        success = False
        try:
            invoke = getattr(self._tool_provider, "call_mutation", self._tool_provider.call_tool)
            result = invoke(m.tool_name, evaluated_args)
            data = await result if inspect.isawaitable(result) else result
            if self._disposed or gen != self._generation:
                return False
            m.result = {"status": "success", "data": data}
            m.error = None
            success = True
        except Exception as err:
            if self._disposed or gen != self._generation:
                return False
            msg = str(err)
            m.result = {"status": "error", "error": msg}
            if isinstance(err, ToolNotFoundError):
                m.error = {
                    "source": "mutation",
                    "code": "tool-not-found",
                    "message": f'Mutation tool "{m.tool_name}" not found',
                    "statementId": statement_id,
                    "component": "Mutation",
                    "toolName": m.tool_name,
                }
                if err.available_tools:
                    m.error["hint"] = f"Available tools: {', '.join(err.available_tools)}"
            elif isinstance(err, McpToolError):
                m.error = {
                    "source": "mutation",
                    "code": "mcp-error",
                    "message": f'Mutation "{m.tool_name}" returned an error: {err.tool_error_text}',
                    "statementId": statement_id,
                    "component": "Mutation",
                    "toolName": m.tool_name,
                }
            else:
                m.error = {
                    "source": "mutation",
                    "code": "tool-error",
                    "message": f'Mutation "{m.tool_name}" failed: {msg}',
                    "statementId": statement_id,
                    "component": "Mutation",
                    "toolName": m.tool_name,
                }

        self._rebuild_snapshot()
        self._notify()

        if success and refresh_query_ids:
            self.invalidate(refresh_query_ids)
        return success

    def get_mutation_result(self, statement_id: str) -> dict[str, Any] | None:
        m = self._mutations.get(statement_id)
        return m.result if m is not None else None

    # ── Pub/sub & lifecycle ──────────────────────────────────────────────────

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def get_snapshot(self) -> dict[str, Any]:
        return self._snapshot

    def activate(self) -> None:
        self._disposed = False

    def dispose(self) -> None:
        self._disposed = True
        self._generation += 1
        self._listeners.clear()
        # Keep cache and queries for a Strict Mode re-attach.
        for q in self._queries.values():
            if q.timer is not None:
                q.timer.cancel()
                q.timer = None
            q.refresh_interval = 0
            q.loading = False
            q.needs_refetch = False
        self._mutations.clear()


def create_query_manager(
    tool_provider: ToolProvider | None, loop: asyncio.AbstractEventLoop | None = None
) -> QueryManager:
    return QueryManager(tool_provider, loop)
