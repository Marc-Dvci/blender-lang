"""The event loop that runs OpenUI's queries, mutations and actions inside Blender.

Blender owns the main thread and has no asyncio loop of its own. This module keeps one loop and
steps it from a ``bpy.app.timers`` callback, so coroutines from the OpenUI runtime run on the main
thread between redraws, where ``bpy`` is safe to use. Worker threads (the model stream) hand
results back with :func:`call_soon_threadsafe`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import bpy

# Seconds between steps while work is pending, and while the loop is idle.
_BUSY_INTERVAL = 1 / 60
_IDLE_INTERVAL = 1 / 10

_loop: asyncio.AbstractEventLoop | None = None
# Called after every step; a hook returns True while it needs fast steps (an answer is streaming).
_tick_hooks: list[Callable[[], bool]] = []


def get_loop() -> asyncio.AbstractEventLoop:
    """The extension's event loop. Created on first use."""
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    return _loop


def call_soon_threadsafe(fn: Callable[..., Any], *args: Any) -> None:
    """Run ``fn(*args)`` on the main thread at the next step. Safe from any thread."""
    get_loop().call_soon_threadsafe(fn, *args)


def spawn(coro: Any) -> asyncio.Task[Any]:
    """Schedule a coroutine on the extension's loop."""
    return get_loop().create_task(coro)


def add_tick_hook(fn: Callable[[], bool]) -> None:
    """Call ``fn`` after every loop step (the session uses it to re-render streamed answers)."""
    if fn not in _tick_hooks:
        _tick_hooks.append(fn)


def remove_tick_hook(fn: Callable[[], bool]) -> None:
    if fn in _tick_hooks:
        _tick_hooks.remove(fn)


def _next_interval(loop: asyncio.AbstractEventLoop, hooks_busy: bool) -> float:
    """How soon to step again: at once when callbacks are ready, in time for the next timer, else idle.

    CPython's event loop keeps ready callbacks in ``_ready`` and timers in ``_scheduled``; asyncio has no
    public way to ask. A test runs this on every Blender version CI covers, so a change in a future Python
    shows up as a failure there, and until then the timer only falls back to the idle interval.
    """
    if hooks_busy or getattr(loop, "_ready", None):
        return _BUSY_INTERVAL
    scheduled = getattr(loop, "_scheduled", None)
    if scheduled:
        # Wake up in time for the next timer (a query's refresh interval, for example).
        return min(_IDLE_INTERVAL, max(_BUSY_INTERVAL, scheduled[0].when() - loop.time()))
    return _IDLE_INTERVAL


def _step() -> float:
    loop = get_loop()
    # Run every callback that is ready now, then return to Blender.
    loop.call_soon(loop.stop)
    loop.run_forever()
    hooks_busy = False
    for hook in list(_tick_hooks):
        hooks_busy = hook() or hooks_busy
    return _next_interval(loop, hooks_busy)


def register() -> None:
    get_loop()
    if not bpy.app.timers.is_registered(_step):
        bpy.app.timers.register(_step, first_interval=0.0, persistent=True)


def unregister() -> None:
    global _loop
    if bpy.app.timers.is_registered(_step):
        bpy.app.timers.unregister(_step)
    _tick_hooks.clear()
    if _loop is not None and not _loop.is_closed():
        for task in asyncio.all_tasks(_loop):
            task.cancel()
        _loop.call_soon(_loop.stop)
        _loop.run_forever()
        _loop.close()
    _loop = None
