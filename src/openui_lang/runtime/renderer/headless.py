"""Framework-free driver for one message. Port of lang-core src/runtime/renderer/__tests__/headless.ts.

This is the driver a native renderer (e.g. Blender) uses: getters for initialState and
toolProvider, a permanent subscription that renders again, render → mount/commit.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ...library import Library
from .runtime import RendererRuntime, create_renderer_runtime
from .types import RendererCallbacks, RendererOptions, RendererTree, RendererView, RenderOut


@dataclass(slots=True)
class HeadlessInputs:
    response: str | None
    is_streaming: bool
    library: Library
    initial_state: dict[str, Any] | None = None
    tool_provider: Any = None


class HeadlessRenderer:
    def __init__(self, callbacks: Any, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._read: Callable[[], Any] = callbacks if callable(callbacks) else lambda: callbacks
        self._loop = loop
        self._inputs: HeadlessInputs | None = None
        self._runtime: RendererRuntime | None = None
        self._library: Library | None = None
        self._stop: Callable[[], None] = lambda: None
        self._out: RenderOut | None = None
        self._mounted = False
        self._ended = False
        self._pending: asyncio.Task[None] | None = None

    @property
    def runtime(self) -> RendererRuntime:
        assert self._runtime is not None
        return self._runtime

    def _get_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        return self._loop

    def _schedule(self) -> None:
        if self._ended or self._pending is not None:
            return

        async def run() -> None:
            self._pending = None
            if not self._ended and self._inputs is not None:
                self._render()

        self._pending = self._get_loop().create_task(run())

    def _start(self, next_library: Library) -> RendererRuntime:
        """The library is fixed for a runtime's life: a new library gets a new runtime."""
        self._stop()
        if self._runtime is not None:
            self._runtime.unmount()
        self._library = next_library
        self._mounted = False
        created = create_renderer_runtime(
            RendererOptions(
                library=next_library,
                initial_state=lambda: self._inputs.initial_state if self._inputs is not None else None,
                tool_provider=lambda: self._inputs.tool_provider if self._inputs is not None else None,
                callbacks=self._read,
                loop=self._loop,
            )
        )
        self._stop = created.subscribe(self._schedule)
        self._runtime = created
        return created

    def _render(self) -> RendererTree:
        assert self._inputs is not None
        inputs = self._inputs
        rt = (
            self._runtime
            if self._library is inputs.library and self._runtime is not None
            else self._start(inputs.library)
        )
        self._out = rt.render(inputs.response, inputs.is_streaming)
        if not self._mounted:
            self._mounted = True
            rt.mount()
        else:
            rt.commit()
        self._out = rt.render(inputs.response, inputs.is_streaming)
        return self._out.tree

    def update(self, inputs: HeadlessInputs) -> RendererTree:
        """Render new inputs, then mount (first time) or commit."""
        if self._ended:
            assert self._out is not None
            return self._out.tree
        self._inputs = inputs
        return self._render()

    def view(self) -> RendererView | None:
        return self._out.view if self._out is not None else None

    def tree(self) -> RendererTree | None:
        return self._out.tree if self._out is not None else None

    async def settled(self) -> None:
        """Resolve after the re-render a store or query change scheduled, if any."""
        while self._pending is not None:
            await self._pending

    def unmount(self) -> None:
        """Release the message. Later updates do nothing."""
        if self._ended:
            return
        self._ended = True
        self._stop()
        if self._runtime is not None:
            self._runtime.unmount()


def create_headless_renderer(
    callbacks: RendererCallbacks | dict[str, Any] | Callable[[], Any],
    loop: asyncio.AbstractEventLoop | None = None,
) -> HeadlessRenderer:
    return HeadlessRenderer(callbacks, loop)
