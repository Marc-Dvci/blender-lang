"""State field resolution for bindable props. Port of lang-core src/runtime/state-field.ts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from .._js import is_nullish
from .evaluator import EvaluationContext, evaluate, is_reactive_assign
from .store import Store


@dataclass(slots=True)
class StateField:
    name: str
    value: Any
    set_value: Callable[[Any], None]
    is_reactive: bool


def resolve_state_field(
    name: str,
    binding_value: Any,
    store: Store | None,
    evaluation_context: EvaluationContext | None,
    field_getter: Callable[[str], Any],
    field_setter: Callable[[str, Any], None],
) -> StateField:
    if is_reactive_assign(binding_value) and store is not None and evaluation_context is not None:
        target = binding_value["target"]
        expr = binding_value["expr"]

        def set_value(value: Any) -> None:
            next_value = evaluate(expr, replace(evaluation_context, extra_scope={"$value": value}))
            store.set(target, next_value)

        return StateField(name=name, value=store.get(target), set_value=set_value, is_reactive=True)

    current = field_getter(name)
    value = binding_value if is_nullish(current) else current
    return StateField(
        name=name,
        value=value,
        set_value=lambda v: field_setter(name, v),
        is_reactive=False,
    )
