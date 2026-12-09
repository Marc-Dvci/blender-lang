"""Shared helpers for the core test ports: JSON comparison, the fixture library, async driving."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any, TypeVar

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from openui_lang._js import UNDEFINED, json_parse, json_stringify  # noqa: E402
from openui_lang.library import Library, LibraryDefinition, define_component  # noqa: E402
from openui_lang.schema import any_, mark_reactive, object_  # noqa: E402

FIXTURES = Path(
    os.environ.get("OPENUI_FIXTURES", Path(__file__).resolve().parents[1] / "fixtures" / "openui-1.0")
)

T = TypeVar("T")


def read_fixture(*parts: str) -> str:
    return (FIXTURES.joinpath(*parts)).read_text(encoding="utf-8")


def fixture_dirs(*parts: str) -> list[str]:
    base = FIXTURES.joinpath(*parts)
    return sorted(p.name for p in base.iterdir() if p.is_dir())


def load_spec() -> dict[str, Any]:
    return json.loads(read_fixture("library.json"))


def js_roundtrip(v: Any) -> Any:
    """JSON.parse(JSON.stringify(v)); undefined stays undefined (TS parity)."""
    if v is UNDEFINED:
        return UNDEFINED
    text = json_stringify(v)
    return UNDEFINED if text is None else json_parse(text)


def deep_same(a: Any, b: Any) -> bool:
    """isDeepStrictEqual on JSON-roundtripped values (bool is not a number)."""
    a, b = js_roundtrip(a), js_roundtrip(b)
    return _deep_equal(a, b)


def _deep_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_deep_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_deep_equal(x, y) for x, y in zip(a, b, strict=False))
    return a == b


def bindable_props(signature: str) -> set[str]:
    return set(re.findall(r"(\w+)\??: \$binding<", signature))


def make_fixture_library(spec: dict[str, Any], with_actions: bool = False) -> Library:
    """The test library: prop keys with reactive marks on bindable props; the fixture schema as-is.

    Parsing uses library.json's schema; evaluation only needs each component's prop keys.
    """
    from openui_lang.functions import define_action

    schema = spec["schema"]

    class FixtureLibrary(Library):
        def to_json_schema(self) -> dict[str, Any]:
            return schema

    components = []
    for name, comp in spec["components"].items():
        bindable = bindable_props(comp["signature"])
        props = {}
        for key in schema["$defs"][name].get("properties") or {}:
            s = any_()
            if key in bindable:
                mark_reactive(s)
            props[key] = s
        components.append(
            define_component(name=name, description=comp["description"], props=object_(props), component=None)
        )

    actions = []
    if with_actions:
        for name, action in (schema.get("actions") or {}).items():
            params = object_({key: any_() for key in (action["params"].get("properties") or {})})
            actions.append(define_action(name=name, description="", params=params))

    return FixtureLibrary(LibraryDefinition(components=components, actions=actions, root=spec.get("root")))


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Drive an async test body; the package itself never calls asyncio.run."""
    return asyncio.run(coro)


def loop_test(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Run a sync test body with a live event loop, so call_soon/create_task have a loop to use."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        async def main() -> None:
            fn(*args, **kwargs)

        asyncio.run(main())

    return wrapper


def match_object(actual: Any, expected: Any) -> bool:
    """vitest toMatchObject: recursive subset match (lists match element-wise, same length)."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(k in actual and match_object(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False
        return all(match_object(a, e) for a, e in zip(actual, expected, strict=False))
    return deep_same(actual, expected)


class CallSpy:
    """A callable that records its calls (vi.fn)."""

    def __init__(self, fn: Any) -> None:
        self._fn = fn
        self.calls: list[Any] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(args[0] if len(args) == 1 and not kwargs else (args, kwargs))
        return self._fn(*args, **kwargs)

    @property
    def called(self) -> bool:
        return bool(self.calls)
