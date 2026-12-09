"""Memo plumbing with React useMemo semantics. Port of lang-core src/runtime/renderer/memo.ts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from ..._js import object_is

T = TypeVar("T")

Deps = list[Any]


def _same_deps(a: Deps | None, b: Deps) -> bool:
    if a is None or len(a) != len(b):
        return False
    return all(object_is(x, y) for x, y in zip(a, b, strict=False))


def slot() -> Callable[[Deps, Callable[[], T]], T]:
    """One memo slot: compute runs again only when a dependency changed (Object.is)."""
    deps: Deps | None = None
    value: Any = None

    def memo(next_deps: Deps, compute: Callable[[], T]) -> T:
        nonlocal deps, value
        if _same_deps(deps, next_deps):
            return value  # type: ignore[no-any-return]
        value = compute()
        deps = list(next_deps)
        return value  # type: ignore[no-any-return]

    return memo


def step() -> Callable[[Deps, Callable[[], None]], None]:
    """One commit step: runs when its key changed; the key is recorded before running, so a
    step that throws is not retried with the same key."""
    key: Deps | None = None

    def run_step(next_deps: Deps, run: Callable[[], None]) -> None:
        nonlocal key
        if _same_deps(key, next_deps):
            return
        key = list(next_deps)
        run()

    return run_step
