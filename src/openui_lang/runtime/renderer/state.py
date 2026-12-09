"""Form field access and store lifecycle. Port of lang-core src/runtime/renderer/state.ts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..._js import UNDEFINED, json_stringify
from ..store import Store


def unwrap_field_value(v: Any) -> Any:
    """Unwrap the {value, componentType} wrapper from form field entries."""
    if isinstance(v, dict) and "value" in v:
        return v["value"]
    return v


class FieldAccess:
    """Field reads and writes over the store; on_state_update is read live on every write."""

    def __init__(
        self, store: Store, on_state_update: Callable[[], Callable[[dict[str, Any]], None] | None]
    ) -> None:
        self._store = store
        self._on_state_update = on_state_update

    def get_field_value(self, form_name: str | None, name: str) -> Any:
        if not form_name:
            return unwrap_field_value(self._store.get(name))
        form_data = self._store.get(form_name)
        if not isinstance(form_data, dict):
            return UNDEFINED
        return unwrap_field_value(form_data.get(name, UNDEFINED))

    def set_field_value(
        self,
        form_name: str | None,
        component_type: str | None,
        name: str,
        value: Any,
        should_trigger_save_callback: bool = True,
    ) -> None:
        wrapped = {
            "value": value,
            "componentType": component_type if component_type is not None else UNDEFINED,
        }
        if not form_name:
            self._store.set(name, wrapped)
        else:
            raw = self._store.get(form_name)
            form_data = raw if isinstance(raw, dict) else {}
            self._store.set(form_name, {**form_data, name: wrapped})
        if should_trigger_save_callback:
            callback = self._on_state_update()
            if callback is not None:
                callback(self._store.get_snapshot())

    def get_form_payload(self, form_name: str | None = None) -> dict[str, Any]:
        """The form state an action event carries: the named form, or the whole store."""
        if form_name:
            raw = self._store.get(form_name)
            if isinstance(raw, dict):
                return {form_name: raw}
        return self._store.get_snapshot()


def create_field_access(
    store: Store, on_state_update: Callable[[], Callable[[dict[str, Any]], None] | None]
) -> FieldAccess:
    return FieldAccess(store, on_state_update)


def create_apply_default(
    blocked: bool, set_field_value: Callable[..., None]
) -> Callable[[dict[str, Any]], None]:
    """The set-default rule, gated on what components see as streaming (blocked)."""

    def apply_default(request: dict[str, Any]) -> None:
        existing = request.get("existingValue", UNDEFINED)
        default = request.get("defaultValue", UNDEFINED)
        if not blocked and existing is UNDEFINED and default is not UNDEFINED:
            set_field_value(
                request.get("formName"),
                request.get("componentType"),
                request["name"],
                default,
                request.get("shouldTriggerSaveCallback", False),
            )

    return apply_default


class StoreLifecycle:
    """Declared defaults and restored state, and the onStateUpdate listener."""

    def __init__(self) -> None:
        self._initializing = False
        self._init_key: Any = object()
        self._last_init_snapshot: dict[str, Any] | None = None

    def initialize(
        self,
        store: Store,
        state_declarations: dict[str, Any] | None,
        initial_state: dict[str, Any] | None,
    ) -> None:
        """Adopt declarations and initialState; declared defaults fire no onStateUpdate."""
        if state_declarations is None and initial_state is None:
            return
        key = f"{json_stringify(state_declarations)}::{json_stringify(initial_state)}"
        if self._init_key == key:
            return
        self._init_key = key

        self._initializing = True
        # $-prefixed keys are bindings, everything else is form state.
        binding_defaults: dict[str, Any] = {}
        if initial_state:
            for k, value in initial_state.items():
                if k.startswith("$"):
                    binding_defaults[k] = value
                else:
                    # Form state: restore as-is (preserves the {value, componentType} wrapper).
                    store.set(k, value)
        store.initialize(state_declarations or {}, binding_defaults)
        self._initializing = False

    def listen(
        self,
        store: Store,
        on_state_update: Callable[[], Callable[[dict[str, Any]], None] | None],
    ) -> Callable[[], None]:
        self._last_init_snapshot = store.get_snapshot()

        def on_change() -> None:
            current = store.get_snapshot()
            if self._initializing or current is self._last_init_snapshot:
                return
            self._last_init_snapshot = None
            callback = on_state_update()
            if callback is not None:
                callback(current)

        return store.subscribe(on_change)


def create_store_lifecycle() -> StoreLifecycle:
    return StoreLifecycle()
