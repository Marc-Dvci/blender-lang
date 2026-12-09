"""Reactive state store. Port of lang-core src/runtime/store.ts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .._js import UNDEFINED, object_is


class Store:
    """A flat map from $name to value, scoped to one rendered program."""

    def __init__(self) -> None:
        self._state: dict[str, Any] = {}
        # Keys still holding their declared default; a later parse may replace it.
        self._pristine: set[str] = set()
        self._listeners: list[Callable[[], None]] = []
        self._snapshot: dict[str, Any] = {}

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _rebuild_snapshot(self) -> None:
        self._snapshot = dict(self._state)

    def get(self, name: str) -> Any:
        return self._state.get(name)

    def set(self, name: str, value: Any, pristine: bool = False) -> None:
        """`pristine=True` restores a declared default that a later parse may still replace."""
        if pristine:
            self._pristine.add(name)
        else:
            self._pristine.discard(name)
        existing = self._state.get(name)
        if object_is(existing, value):
            return
        # Shallow-compare plain objects (form data).
        if isinstance(value, dict) and isinstance(existing, dict):
            nk = list(value.keys())
            ok = list(existing.keys())
            if len(nk) == len(ok) and all(object_is(value[k], existing.get(k, UNDEFINED)) for k in nk):
                return
        self._state[name] = value
        self._rebuild_snapshot()
        self._notify()

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def get_snapshot(self) -> dict[str, Any]:
        return self._snapshot

    def initialize(self, defaults: dict[str, Any], persisted: dict[str, Any]) -> None:
        """Defaults replace a pristine value; user-set and persisted values are never overwritten.

        Keys are never deleted: declarations can briefly disappear while streaming.
        """
        changed = False
        for key, value in persisted.items():
            self._pristine.discard(key)
            if key not in self._state or not object_is(self._state[key], value):
                self._state[key] = value
                changed = True
        for key, value in defaults.items():
            if key not in self._state:
                self._state[key] = value
                self._pristine.add(key)
                changed = True
            elif key in self._pristine and not object_is(self._state[key], value):
                self._state[key] = value
                changed = True
        if changed:
            self._rebuild_snapshot()
            self._notify()

    def dispose(self) -> None:
        self._state.clear()
        self._pristine.clear()
        self._listeners.clear()
        self._snapshot = {}


def create_store() -> Store:
    return Store()
