"""Renderer runtime public types. Port of lang-core src/runtime/renderer/types.ts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...parser.types import ActionEvent, ElementNode, OpenUIError, ParseResult
from ..evaluator import EvaluationContext
from ..query_manager import QueryManager
from ..store import Store

if TYPE_CHECKING:
    from ...library import Library


@dataclass(slots=True)
class RendererCallbacks:
    on_action: Callable[[ActionEvent], None] | None = None
    on_state_update: Callable[[dict[str, Any]], None] | None = None
    on_error: Callable[[list[OpenUIError]], None] | None = None
    on_parse_result: Callable[[ParseResult | None], None] | None = None


@dataclass(slots=True)
class RendererOptions:
    """What one message's runtime is created with. Getters are read live (a value works too)."""

    library: Library
    initial_state: Any = None
    tool_provider: Any = None
    callbacks: Any = None
    loop: Any = None


@dataclass(slots=True)
class RendererView:
    """What components read. Keeps its identity while text streams in."""

    is_streaming: bool
    store: Store
    query_manager: QueryManager
    evaluation_context: EvaluationContext
    trigger_action: Callable[..., Any]
    get_field_value: Callable[[str | None, str], Any]
    set_field_value: Callable[..., None]
    apply_default: Callable[[dict[str, Any]], None]


@dataclass(slots=True)
class RendererTree:
    """What the renderer draws."""

    root: ElementNode | None
    is_query_loading: bool
    query_errors: list[OpenUIError] = field(default_factory=list)


@dataclass(slots=True)
class RenderOut:
    view: RendererView
    tree: RendererTree
