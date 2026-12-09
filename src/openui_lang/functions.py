"""Library functions and actions. Port of lang-core src/functions.ts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .schema import Schema, literal, object_
from .signature import action_ref, assert_v4_schema


def _assert_params_object(params: Any, name: str) -> None:
    assert_v4_schema(params, name)
    if not isinstance(params, dict) or params.get("type") != "object":
        raise ValueError(f'[OpenUI] "{name}" params must be a z.object().')


@dataclass(slots=True)
class DefinedFunction:
    """define_function(name="Percent", params, fn) -> called as @Percent(done, total)."""

    name: str
    description: str
    params: Schema
    fn: Callable[[dict[str, Any]], Any]
    returns: Schema | None = None


def define_function(
    *,
    name: str,
    description: str,
    params: Schema,
    fn: Callable[[dict[str, Any]], Any],
    returns: Schema | None = None,
) -> DefinedFunction:
    _assert_params_object(params, name)
    if returns is not None:
        assert_v4_schema(returns, name)
    return DefinedFunction(name=name, description=description, params=params, fn=fn, returns=returns)


@dataclass(slots=True)
class DefinedAction:
    """A library action step, delivered to on_action as {type: name, params} on click."""

    name: str
    description: str
    params: Schema
    ref: Schema


def define_action(*, name: str, description: str, params: Schema) -> DefinedAction:
    _assert_params_object(params, name)
    # copy.ref in JSON: {type: "CopyToClipboard", params: {text: string}}
    data = object_({"type": literal(name), "params": params})
    return DefinedAction(name=name, description=description, params=params, ref=action_ref(name, data))
