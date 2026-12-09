"""One runtime per message: gates, lifetimes, memoized renders. Port of
lang-core src/runtime/renderer/runtime.ts."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from ...parser.parser import StreamParser, create_streaming_parser
from ...parser.types import OpenUIError, ParseResult
from ..evaluate_tree import EvalContext, evaluate_root
from ..evaluator import EvaluationContext, evaluate
from ..query_manager import QueryManager, create_query_manager
from ..store import Store, create_store
from .actions import TriggerActionDeps, create_trigger_action
from .errors import ErrorReporter, create_error_reporter
from .functions import library_functions
from .memo import slot, step
from .response import parse_response_bundle
from .state import (
    FieldAccess,
    StoreLifecycle,
    create_apply_default,
    create_field_access,
    create_store_lifecycle,
    unwrap_field_value,
)
from .tools import create_tool_provider
from .types import RendererCallbacks, RendererOptions, RendererTree, RendererView, RenderOut


def _read(value: Any) -> Any:
    """Options getters are read live; a plain value works too."""
    return value() if callable(value) else value


def _parse(parser: StreamParser, bundle: dict[str, Any], is_streaming: bool) -> dict[str, Any]:
    """The response's parse: the result, and the parser failure when it crashed."""
    parse_error: OpenUIError | None = (
        {"source": "parser", "code": "parse-failed", "message": bundle["error"]}
        if bundle.get("error")
        else None
    )
    if not bundle.get("program"):
        return {"result": None, "parseError": parse_error}
    try:
        return {"result": parser.set(bundle["program"], not is_streaming), "parseError": parse_error}
    except Exception as e:
        parse_error = {
            "source": "parser",
            "code": "parse-exception",
            "message": f"Parser crashed: {e}",
            "hint": "The response may contain syntax the parser cannot handle",
        }
        return {"result": None, "parseError": parse_error}


def _query_errors_of(snapshot: dict[str, Any]) -> list[OpenUIError]:
    return [e for e in snapshot["__openui_errors"] if e["source"] == "query"]


@dataclass(slots=True)
class _Evaluated:
    root: dict[str, Any] | None
    result: ParseResult | None
    runtime_errors: list[OpenUIError]


@dataclass(slots=True)
class _Frame:
    view: RendererView
    program: str
    result: ParseResult | None
    parse_error: OpenUIError | None
    input_streaming: bool
    bundle_blocked: bool
    script_deps: Callable[[str], dict[str, Any] | None]
    initial_state: dict[str, Any] | None
    evaluated: _Evaluated | None = None
    query_snapshot: dict[str, Any] | None = None

    def values(self) -> list[Any]:
        return [
            self.view,
            self.program,
            self.result,
            self.parse_error,
            self.input_streaming,
            self.bundle_blocked,
            self.script_deps,
            self.initial_state,
            self.evaluated,
            self.query_snapshot,
        ]


class RendererRuntime:
    """Views call render/commit; they never branch on its state."""

    def __init__(self, options: RendererOptions) -> None:
        self._options = options
        self._library = options.library
        self._loop: asyncio.AbstractEventLoop | None = options.loop

        self._schema = self._library.to_json_schema()
        self._parser = create_streaming_parser(self._schema, self._library.root)
        self._functions = library_functions(self._schema, self._library.functions)
        self._store: Store = create_store()
        self._fields: FieldAccess = create_field_access(self._store, self._on_state_update)
        # Stable bound-method references: memo deps compare by identity.
        self._get_field_value = self._fields.get_field_value
        self._set_field_value = self._fields.set_field_value
        # One stable adapter reading the current provider on every call.
        self._tool_provider = create_tool_provider(lambda: _read(options.tool_provider))

        self._lifecycle: StoreLifecycle = create_store_lifecycle()
        self._reporter: ErrorReporter = create_error_reporter()
        self._settled: dict[str, Any] = {"revision": None, "names": set()}
        self._runtime_errors: list[OpenUIError] = []
        self._last: _Frame | None = None
        self._last_out: RenderOut | None = None
        self._committed_out: RenderOut | None = None
        self._evaluated_snapshots: dict[str, Any] | None = None

        self._memo_bundle = slot()
        self._memo_parsed = slot()
        self._memo_query_manager = slot()
        self._memo_context = slot()
        self._memo_script_deps = slot()
        self._memo_trigger = slot()
        self._memo_apply_default = slot()
        self._memo_view = slot()
        self._memo_evaluated = slot()
        self._memo_query_errors = slot()
        self._memo_tree = slot()
        self._memo_out = slot()

        self._mounted = False
        self._listeners: list[Callable[[], None]] = []
        self._attached: dict[str, Any] | None = None
        self._release_store: Callable[[], None] | None = None
        self._stop_listening: Callable[[], None] | None = None
        self._steps: dict[str, Any] = {
            "init_state": step(),
            "sync_queries": step(),
            "sync_mutations": step(),
            "errors": step(),
            "parse_result": step(),
        }
        self._committed: _Frame | None = None
        self._report_queued = False
        self._report_skipped = False

    # ─── Live reads ──────────────────────────────────────────────────────────

    def _callbacks(self) -> RendererCallbacks:
        raw = _read(self._options.callbacks)
        if raw is None:
            return RendererCallbacks()
        if isinstance(raw, dict):
            return RendererCallbacks(**raw)
        return cast(RendererCallbacks, raw)

    def _on_state_update(self) -> Callable[[dict[str, Any]], None] | None:
        return self._callbacks().on_state_update

    def _get_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        return self._loop

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    # ─── Evaluation ──────────────────────────────────────────────────────────

    def _evaluate_tree(self, frame: _Frame) -> _Evaluated:
        result = frame.result
        if result is None or (result.get("root") is None and result.get("rootExpression") is None):
            return _Evaluated(
                result.get("root") if result is not None else None, result, self._runtime_errors
            )
        errors: list[OpenUIError] = []
        eval_ctx = EvalContext(
            ctx=frame.view.evaluation_context, library=self._library, store=self._store, errors=errors
        )
        try:
            evaluated_root = evaluate_root(result, eval_ctx)
            self._runtime_errors = errors
            merged = ParseResult(**{**result, "root": evaluated_root})
            return _Evaluated(evaluated_root, merged, errors)
        except Exception as e:
            errors.append(
                {"source": "runtime", "code": "runtime-error", "message": f"Prop evaluation failed: {e}"}
            )
            self._runtime_errors = errors
            return _Evaluated(result.get("root"), result, errors)

    def _evaluate_frame(self, frame: _Frame) -> tuple[_Evaluated, RendererTree, dict[str, Any]]:
        query_manager = frame.view.query_manager
        evaluation_context = frame.view.evaluation_context
        snapshot = query_manager.get_snapshot()
        self._evaluated_snapshots = {"store": self._store.get_snapshot(), "queries": snapshot}
        evaluated = self._memo_evaluated(
            [frame.result, evaluation_context, self._store.get_snapshot(), snapshot],
            lambda: self._evaluate_tree(frame),
        )
        is_query_loading = len(snapshot["__openui_loading"]) > 0 or (
            frame.input_streaming
            and frame.bundle_blocked
            and len(frame.result["queryStatements"] if frame.result is not None else []) > 0
        )
        query_errors = self._memo_query_errors([snapshot], lambda: _query_errors_of(snapshot))
        tree = self._memo_tree(
            [evaluated, is_query_loading, query_errors],
            lambda: RendererTree(
                root=evaluated.root, is_query_loading=is_query_loading, query_errors=query_errors
            ),
        )
        return evaluated, tree, snapshot

    # ─── render ──────────────────────────────────────────────────────────────

    def render(self, response: str | None, is_streaming: bool) -> RenderOut:
        bundle = self._memo_bundle(
            [response, is_streaming], lambda: parse_response_bundle(response, is_streaming)
        )
        blocked = is_streaming or not bundle["complete"] or bool(bundle.get("error"))
        # Bare DSL keeps its manager, cached results and imperative actions while streaming.
        bundle_blocked = bundle["isBundle"] and blocked
        if not blocked:
            self._settled = {"revision": bundle.get("scriptRevision"), "names": bundle["scripts"]}
        scripts = self._settled
        parsed = self._memo_parsed(
            [bundle["program"], bundle.get("error"), is_streaming],
            lambda: _parse(self._parser, bundle, is_streaming),
        )
        provider = self._tool_provider if _read(self._options.tool_provider) is not None else None
        query_manager = self._memo_query_manager(
            [provider], lambda: create_query_manager(provider, loop=self._loop)
        )

        def make_context() -> EvaluationContext:
            def resolve_ref(name: str) -> Any:
                mut_result = query_manager.get_mutation_result(name)
                if mut_result is not None:
                    return mut_result
                return query_manager.get_result(name)

            return EvaluationContext(
                get_state=lambda name: unwrap_field_value(self._store.get(name)),
                resolve_ref=resolve_ref,
                functions=self._functions,
                actions=self._schema.get("actions"),
            )

        evaluation_context = self._memo_context([query_manager], make_context)

        def make_script_deps() -> Callable[[str], dict[str, Any] | None]:
            revision, names = scripts["revision"], scripts["names"]

            def script_deps(tool_name: str) -> dict[str, Any] | None:
                return {"__openuiScriptRevision": revision} if tool_name in names else None

            return script_deps

        script_deps = self._memo_script_deps([scripts["revision"], scripts["names"]], make_script_deps)

        def make_trigger() -> Callable[..., Any]:
            return create_trigger_action(
                TriggerActionDeps(
                    bundle_blocked=bundle_blocked,
                    query_manager=query_manager,
                    evaluation_context=evaluation_context,
                    store=self._store,
                    actions=self._schema.get("actions"),
                    get_form_payload=self._fields.get_form_payload,
                    on_action=lambda: self._callbacks().on_action,
                    get_parse_result=lambda: self._last.result if self._last is not None else None,
                )
            )

        trigger_action = self._memo_trigger([bundle_blocked, query_manager, evaluation_context], make_trigger)
        apply_default = self._memo_apply_default(
            [blocked], lambda: create_apply_default(blocked, self._set_field_value)
        )
        view = RendererView(
            is_streaming=blocked,
            store=self._store,
            query_manager=query_manager,
            evaluation_context=evaluation_context,
            trigger_action=trigger_action,
            get_field_value=self._get_field_value,
            set_field_value=self._set_field_value,
            apply_default=apply_default,
        )
        frame = _Frame(
            view=self._memo_view(
                [
                    view.is_streaming,
                    view.store,
                    view.query_manager,
                    view.evaluation_context,
                    view.trigger_action,
                    view.get_field_value,
                    view.set_field_value,
                    view.apply_default,
                ],
                lambda: view,
            ),
            program=bundle["program"],
            result=parsed["result"],
            parse_error=parsed["parseError"],
            input_streaming=is_streaming,
            bundle_blocked=bundle_blocked,
            script_deps=script_deps,
            initial_state=_read(self._options.initial_state),
        )
        evaluated, tree, snapshot = self._evaluate_frame(frame)
        frame.evaluated = evaluated
        frame.query_snapshot = snapshot
        self._last = frame
        self._last_out = self._memo_out(
            [tree, *frame.values()], lambda: RenderOut(view=frame.view, tree=tree)
        )
        return self._last_out

    # ─── Lifecycle: keyed commit steps ───────────────────────────────────────

    def _reconcile_queries(self, query_manager: QueryManager) -> None:
        if self._attached is not None and self._attached["queryManager"] is query_manager:
            return
        if self._attached is not None:
            self._attached["release"]()
        query_manager.activate()
        unsubscribe = query_manager.subscribe(self._notify)

        def release() -> None:
            unsubscribe()
            query_manager.dispose()

        self._attached = {"queryManager": query_manager, "release": release}

    def _deliver_parse_result(self, frame: _Frame) -> None:
        callback = self._callbacks().on_parse_result
        if callback is not None:
            callback(frame.result)

    def commit(self) -> None:
        frame = self._last
        if not self._mounted or frame is None:
            return
        try:
            self._commit_frame(frame)
        finally:
            # Attached even when a callback threw: restored state and declared defaults fire
            # no onStateUpdate after the first commit's initialization.
            if self._mounted and self._stop_listening is None:
                self._stop_listening = self._lifecycle.listen(self._store, self._on_state_update)

    def _commit_frame(self, frame: _Frame) -> None:
        view = frame.view
        result = frame.result
        self._reconcile_queries(view.query_manager)
        self._steps["init_state"](
            [result["stateDeclarations"] if result is not None else None, frame.initial_state],
            lambda: self._lifecycle.initialize(
                self._store,
                result["stateDeclarations"] if result is not None else None,
                frame.initial_state,
            ),
        )

        def sync_queries() -> None:
            # Keep the existing query lifecycle until streaming finishes and the bundle is ready.
            if view.is_streaming:
                return
            view.query_manager.evaluate_statements(
                result["queryStatements"] if result is not None else [],
                view.evaluation_context,
                frame.script_deps,
            )

        self._steps["sync_queries"](
            [
                view.is_streaming,
                result["queryStatements"] if result is not None else None,
                view.query_manager,
                view.evaluation_context,
                frame.script_deps,
                self._store.get_snapshot(),
            ],
            sync_queries,
        )

        def sync_mutations() -> None:
            if view.is_streaming:
                return
            nodes = [
                {
                    "statementId": mn["statementId"],
                    "toolName": evaluate(mn["toolAST"], view.evaluation_context)
                    if mn["toolAST"] is not None
                    else "",
                }
                for mn in (result["mutationStatements"] if result is not None else [])
            ]
            view.query_manager.register_mutations(nodes)

        self._steps["sync_mutations"](
            [
                view.is_streaming,
                result["mutationStatements"] if result is not None else None,
                view.evaluation_context,
                view.query_manager,
            ],
            sync_mutations,
        )
        self._committed = frame
        self._committed_out = self._last_out
        assert frame.evaluated is not None
        self._steps["errors"](
            [
                frame.input_streaming,
                frame.program,
                result,
                frame.evaluated.result,
                frame.query_snapshot,
            ],
            lambda: self._report_for(frame),
        )
        # A re-report skipped for a render not yet committed: this commit delivers it.
        if self._report_skipped:
            self._report_skipped = False
            self._report_for(frame)
        self._steps["parse_result"]([result], lambda: self._deliver_parse_result(frame))

    def _registered_since_render(self, frame: _Frame) -> bool:
        """A query the render read before it was registered (its reference read null)."""
        read = frame.query_snapshot
        now = frame.view.query_manager.get_snapshot()
        if read is None or now is read:
            return False
        return any(
            q["statementId"] not in read and q["statementId"] in now
            for q in (frame.result["queryStatements"] if frame.result is not None else [])
        )

    def _report_for(self, frame: _Frame) -> None:
        assert frame.evaluated is not None and frame.query_snapshot is not None
        self._reporter.report(
            {
                "response": frame.program,
                "isStreaming": frame.input_streaming,
                "result": frame.result,
                "library": self._library,
                "parseError": frame.parse_error,
                "runtimeErrors": frame.evaluated.runtime_errors,
                "queryErrors": frame.query_snapshot["__openui_errors"],
                "settled": not self._registered_since_render(frame),
            },
            self._callbacks().on_error,
        )

    def _render_errors_changed(self) -> None:
        if not self._mounted or self._report_queued:
            return
        self._report_queued = True

        def run() -> None:
            self._report_queued = False
            if not self._mounted or self._committed is None:
                return
            if self._last_out is not self._committed_out:
                self._report_skipped = True
            else:
                self._report_for(self._committed)

        self._get_loop().call_soon(run)

    def mount(self) -> None:
        if self._mounted:
            return
        self._mounted = True
        self._release_store = self._store.subscribe(self._notify)
        # A write made between the last render and this subscription notified nobody: notify.
        if (
            self._last is not None
            and self._evaluated_snapshots is not None
            and (
                self._evaluated_snapshots["store"] is not self._store.get_snapshot()
                or self._evaluated_snapshots["queries"] is not self._last.view.query_manager.get_snapshot()
            )
        ):
            self._notify()
        self.commit()

    def unmount(self) -> None:
        if not self._mounted:
            return
        self._mounted = False
        if self._attached is not None:
            self._attached["release"]()
        self._attached = None
        # A later mount with the same render must sync queries and mutations again.
        self._steps["sync_queries"] = step()
        self._steps["sync_mutations"] = step()
        if self._stop_listening is not None:
            self._stop_listening()
        self._stop_listening = None
        if self._release_store is not None:
            self._release_store()
        self._release_store = None
        self._committed = None
        self._committed_out = None
        self._report_skipped = False
        self._reporter.clear_render_errors()

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def retry(self) -> None:
        """Refetch the failed queries."""
        if self._last is None or self._last.bundle_blocked:
            return
        query_manager = self._last.view.query_manager
        query_manager.invalidate(
            [e["statementId"] for e in _query_errors_of(query_manager.get_snapshot()) if e.get("statementId")]
        )

    def get_parse_result(self) -> ParseResult | None:
        return self._last.result if self._last is not None else None

    def set_render_error(self, owner: Any, failure: dict[str, Any] | None) -> None:
        # Skip during streaming: render errors are transient until streaming stops.
        streaming = bool(self._last.input_streaming) if self._last is not None else False
        if self._reporter.set_render_error(owner, failure, streaming):
            self._render_errors_changed()

    def report_on_server(self) -> None:
        if self._last is None:
            return
        self._deliver_parse_result(self._last)
        self._report_for(self._last)


def create_renderer_runtime(options: RendererOptions) -> RendererRuntime:
    return RendererRuntime(options)
