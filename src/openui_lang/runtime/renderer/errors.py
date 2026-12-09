"""Error collection and delivery. Port of lang-core src/runtime/renderer/errors.ts."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

from ..._js import js_string, json_stringify
from ...library import Library
from ...parser.enrich_errors import enrich_errors
from ...parser.types import OpenUIError, ParseResult

_RELIABILITY_DOCS_URL = "https://www.openui.com/docs/openui-lang/reliability"


def _render_error_of(failure: dict[str, Any]) -> OpenUIError:
    error = failure.get("error")
    detail = str(error) if isinstance(error, BaseException) else js_string(error)
    return {
        "source": "runtime",
        "code": "render-error",
        "component": failure["component"],
        "message": f"Component {failure['component']} render failed: {detail}",
    }


def _format_errors_message(errors: list[OpenUIError]) -> str:
    lines = [f"  - {e['source']}/{e['code']}: {e['message']}" for e in errors]
    plural = "" if len(errors) == 1 else "s"
    return "\n".join(
        [
            f"[openui] Rendered with {len(errors)} error{plural}:",
            *lines,
            f"See {_RELIABILITY_DOCS_URL} for how to fix and prevent these errors.",
        ]
    )


class ErrorReporter:
    """Collect, deduplicate against the last delivery, and deliver to on_error."""

    def __init__(self) -> None:
        self._last_error_key = ""
        # One render error per element boundary, listed after the runtime errors.
        self._render_errors: dict[int, OpenUIError] = {}
        self._owners: dict[int, Any] = {}
        # Boundaries that failed while streaming and have not rendered since.
        self._failed_while_streaming: set[int] = set()
        # Render errors of those boundaries' first attempts after the stream.
        self._after_stream: set[int] = set()

    def report(
        self, input_data: dict[str, Any], on_error: Callable[[list[OpenUIError]], None] | None
    ) -> None:
        if input_data["isStreaming"]:
            # Clear stale errors so correction-loop consumers get a clean signal.
            if self._last_error_key != "":
                self._last_error_key = ""
                if on_error is not None:
                    on_error([])
            return

        errors: list[OpenUIError] = []
        parse_error = input_data.get("parseError")
        result: ParseResult | None = input_data.get("result")
        library: Library = input_data["library"]
        response = input_data.get("response")

        if parse_error is not None:
            errors.append(parse_error)

        # A missing or unusable entry is reported by the parser as no-root.
        if response and not (result and result["meta"]["statementCount"]) and parse_error is None:
            errors.append(
                {
                    "source": "parser",
                    "code": "parse-failed",
                    "message": "Response could not be parsed as valid openui-lang",
                    "hint": (
                        "The entire response must be valid openui-lang code starting with "
                        f"root = {library.root or 'Root'}(...)"
                    ),
                }
            )

        if result is not None and result["meta"]["errors"]:
            errors.extend(
                enrich_errors(result["meta"]["errors"], library.to_json_schema(), list(library.components))
            )

        errors.extend(input_data.get("runtimeErrors") or [])
        settled = input_data["settled"]
        for owner_id, error in self._render_errors.items():
            if settled or owner_id not in self._after_stream:
                errors.append(error)
        if settled:
            self._after_stream.clear()
        errors.extend(input_data.get("queryErrors") or [])

        error_key = json_stringify(errors) or ""
        if error_key == self._last_error_key:
            return
        self._last_error_key = error_key
        if on_error is not None:
            on_error(errors)
        elif errors:
            print(_format_errors_message(errors), file=sys.stderr)

    def set_render_error(self, owner: Any, failure: dict[str, Any] | None, is_streaming: bool) -> bool:
        oid = id(owner)
        self._owners[oid] = owner
        if failure is None:
            self._failed_while_streaming.discard(oid)
            self._after_stream.discard(oid)
            return self._render_errors.pop(oid, None) is not None
        if is_streaming:
            self._failed_while_streaming.add(oid)
            self._after_stream.discard(oid)
            return self._render_errors.pop(oid, None) is not None
        if oid in self._failed_while_streaming:
            self._failed_while_streaming.discard(oid)
            self._after_stream.add(oid)
        error = _render_error_of(failure)
        existing = self._render_errors.get(oid)
        if existing is not None and existing["message"] == error["message"]:
            return False
        self._render_errors[oid] = error
        return True

    def clear_render_errors(self) -> None:
        self._render_errors.clear()
        self._failed_while_streaming.clear()
        self._after_stream.clear()


def create_error_reporter() -> ErrorReporter:
    return ErrorReporter()
