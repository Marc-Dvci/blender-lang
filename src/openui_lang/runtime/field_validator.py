"""Form field validation. Port of lang-core src/runtime/field-validator.ts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from ..utils.validation import validate


class FieldErrorsCell(Protocol):
    """Where a framework keeps the errors: read the current value, replace or update it."""

    def get(self) -> dict[str, Any]: ...

    def update(self, next: Any) -> None: ...


class FieldValidator:
    """Validation for one form; the errors live in the framework's own cell."""

    def __init__(self, cell: FieldErrorsCell) -> None:
        self._cell = cell
        self._fields: dict[str, tuple[list[dict[str, Any]], Callable[[], Any]]] = {}

    def get_field_error(self, name: str) -> str | None:
        return self._cell.get().get(name)

    def validate_field(self, name: str, value: Any, rules: list[dict[str, Any]]) -> bool:
        error = validate(value, rules)

        def updater(prev: dict[str, Any]) -> dict[str, Any]:
            if prev.get(name) == error:
                return prev
            return {**prev, name: error}

        self._cell.update(updater)
        return error is None

    def register_field(self, name: str, rules: list[dict[str, Any]], get_value: Callable[[], Any]) -> None:
        self._fields[name] = (rules, get_value)

    def unregister_field(self, name: str) -> None:
        self._fields.pop(name, None)

    def validate_form(self) -> bool:
        all_valid = True
        new_errors: dict[str, Any] = {}
        for name, (rules, get_value) in self._fields.items():
            value = get_value()
            # Form state stores {value, componentType}: extract the actual value.
            if isinstance(value, dict) and "value" in value and "componentType" in value:
                value = value["value"]
            error = validate(value, rules)
            new_errors[name] = error
            if error:
                all_valid = False
        self._cell.update(new_errors)
        return all_valid

    def clear_field_error(self, name: str) -> None:
        def updater(prev: dict[str, Any]) -> dict[str, Any]:
            if prev.get(name) is None:
                return prev
            return {**prev, name: None}

        self._cell.update(updater)


def create_field_validator(cell: FieldErrorsCell) -> FieldValidator:
    return FieldValidator(cell)
