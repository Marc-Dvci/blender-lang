"""Port of lang-core src/runtime/__tests__/queryManager.test.ts (refresh interval lifecycle).

vitest's fake timers become a controllable-clock event loop: call_later timers fire when the
loop's time() passes their deadline, so advancing the clock and yielding drives them.
"""

from __future__ import annotations

import asyncio

from openui_lang.runtime.query_manager import create_query_manager


class FakeLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        super().__init__()
        self._now = 0.0

    def time(self) -> float:
        return self._now


def node(statement_id, refresh_interval=0):
    return {
        "statementId": statement_id,
        "toolName": "get_data",
        "args": {},
        "defaults": {},
        "deps": None,
        "refreshInterval": refresh_interval,
        "complete": True,
    }


async def flush() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def advance(loop: FakeLoop, seconds: float) -> None:
    loop._now += seconds
    for _ in range(10):
        await asyncio.sleep(0)


class Spy:
    def __init__(self) -> None:
        self.calls = 0

    async def call_tool(self, tool_name, args):
        self.calls += 1
        return {"ok": True}


def run(body):
    loop = FakeLoop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(body(loop))
    finally:
        loop.close()
        asyncio.set_event_loop(None)


def test_fires_refresh_timer_periodically():
    async def body(loop):
        spy = Spy()
        qm = create_query_manager(spy, loop=loop)
        qm.evaluate_queries([node("q1", 5)])
        await flush()
        after_mount = spy.calls
        await advance(loop, 5.0)
        await flush()
        assert spy.calls > after_mount
        after_first_tick = spy.calls
        await advance(loop, 5.0)
        await flush()
        assert spy.calls > after_first_tick
        qm.dispose()

    run(body)


def test_recreates_timer_after_dispose_and_reevaluate():
    async def body(loop):
        spy = Spy()
        qm = create_query_manager(spy, loop=loop)
        qm.evaluate_queries([node("q1", 5)])
        await flush()
        qm.dispose()
        qm.activate()
        qm.evaluate_queries([node("q1", 5)])
        await flush()
        before = spy.calls
        await advance(loop, 5.0)
        await flush()
        assert spy.calls > before
        qm.dispose()

    run(body)


def test_clears_timer_when_interval_removed():
    async def body(loop):
        spy = Spy()
        qm = create_query_manager(spy, loop=loop)
        qm.evaluate_queries([node("q1", 5)])
        await flush()
        qm.evaluate_queries([node("q1", 0)])
        await flush()
        before = spy.calls
        await advance(loop, 30.0)
        await flush()
        assert spy.calls == before
        qm.dispose()

    run(body)
