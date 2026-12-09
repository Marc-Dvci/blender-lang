"""Port of lang-core src/runtime/renderer/__tests__/runtime.test.ts."""

from __future__ import annotations

import asyncio

import pytest
from conftest import loop_test, match_object, run_async

from openui_lang._js import UNDEFINED
from openui_lang.library import create_library, define_component
from openui_lang.parser.builtins import action
from openui_lang.reactive import is_reactive_schema, reactive
from openui_lang.runtime.field_validator import create_field_validator
from openui_lang.runtime.renderer.headless import HeadlessInputs, create_headless_renderer
from openui_lang.runtime.renderer.runtime import create_renderer_runtime
from openui_lang.runtime.renderer.types import RendererCallbacks, RendererOptions
from openui_lang.runtime.renders_same import renders_same
from openui_lang.runtime.state_field import resolve_state_field
from openui_lang.schema import any_, array, mark_reactive, object_, optional, string, union

Text = define_component(name="Text", props=object_({"text": any_()}), description="", component=None)
Button = define_component(
    name="Button",
    props=object_({"label": string(), "action": optional(action())}),
    description="",
    component=None,
)
Stack = define_component(
    name="Stack",
    props=object_({"children": array(union(Text.ref, Button.ref))}),
    description="",
    component=None,
)
library = create_library(root="Stack", components=[Stack, Text, Button])

COUNTER = "\n".join(
    [
        "$count = 0",
        "root = Stack([t, b])",
        't = Text("Count: " + $count)',
        'b = Button("Add", @Set($count, $count + 1))',
    ]
)


class Spy:
    def __init__(self, fn=None):
        self.fn = fn
        self.calls = []

    def __call__(self, *a, **k):
        self.calls.append((a, k))
        return self.fn(*a, **k) if self.fn else None

    @property
    def call_count(self):
        return len(self.calls)

    @property
    def called(self):
        return bool(self.calls)

    @property
    def last(self):
        return self.calls[-1][0] if self.calls else None


async def flush():
    await asyncio.sleep(0)


async def wait_for(pred, tries=400):
    for _ in range(tries):
        if pred():
            return
        await asyncio.sleep(0)
    raise AssertionError("wait_for timed out")


def inputs(**over):
    base = {"response": COUNTER, "is_streaming": False, "library": library}
    base.update(over)
    return HeadlessInputs(**base)


def create(callbacks=None, tools=None, initial_state=None):
    tools = tools if tools is not None else {}
    return create_renderer_runtime(
        RendererOptions(
            library=library,
            initial_state=lambda: initial_state,
            tool_provider=lambda: tools.get("current"),
            callbacks=lambda: callbacks if callbacks is not None else RendererCallbacks(),
        )
    )


def child(root, i):
    return root["props"]["children"][i]


def test_render_is_pure_and_memoized():
    async def body():
        on_state_update = Spy()
        rt = create(RendererCallbacks(on_state_update=on_state_update))
        notified = Spy()
        rt.subscribe(notified)
        a = rt.render(COUNTER, False)
        b = rt.render(COUNTER, False)
        assert b is a
        assert a.view.store.get_snapshot() == {}
        assert not notified.called
        assert not on_state_update.called

    run_async(body())


def test_keeps_view_while_streaming_and_after_store_change():
    rt = create()
    first = rt.render(COUNTER[:30], True)
    second = rt.render(COUNTER[:60], True)
    assert second is not first
    assert second.view is first.view
    done = rt.render(COUNTER, False)
    assert done.view is not first.view
    done.view.set_field_value(None, None, "$count", 5, False)
    after = rt.render(COUNTER, False)
    assert after.view is done.view
    assert after.tree is not done.tree


def test_does_nothing_on_commit_before_mount():
    on_parse_result = Spy()
    rt = create(RendererCallbacks(on_parse_result=on_parse_result))
    rt.render(COUNTER, False)
    rt.commit()
    assert not on_parse_result.called


def test_commit_keyed_delivers_parse_result_once():
    on_parse_result = Spy()
    rt = create(RendererCallbacks(on_parse_result=on_parse_result))
    rt.render(COUNTER, False)
    rt.mount()
    rt.commit()
    rt.commit()
    assert on_parse_result.call_count == 1
    assert on_parse_result.last[0] is rt.get_parse_result()


def test_reads_callbacks_live():
    calls = []
    callbacks = RendererCallbacks(on_parse_result=lambda _r: None)
    rt = create(callbacks)
    rt.render(COUNTER, False)
    rt.mount()
    callbacks.on_parse_result = lambda _r: calls.append(1)
    rt.render(COUNTER + "\n", False)
    rt.commit()
    assert len(calls) == 1


def test_ignores_render_errors_while_streaming_reports_after():
    async def body():
        onError = Spy()
        rt = create(RendererCallbacks(on_error=onError))
        failure = {"component": "Chart", "error": Exception("boom")}
        rt.render(COUNTER, True)
        rt.mount()
        rt.set_render_error({}, failure)
        rt.render(COUNTER, False)
        rt.commit()
        assert not any(
            any(e.get("message") == "Component Chart render failed: boom" for e in c[0][0])
            for c in onError.calls
        )
        rt.set_render_error({}, failure)
        rt.render(COUNTER + "\n", False)
        rt.commit()
        assert any(e.get("message") == "Component Chart render failed: boom" for e in onError.last[0])

    run_async(body())


def test_remount_registers_mutations_and_queries_again():
    async def body():
        program = "\n".join(
            [
                "root = Stack([t])",
                'q = Query("load", {}, {n: 0})',
                'm = Mutation("save", {})',
                't = Text("n=" + q.n)',
            ]
        )
        load = Spy(lambda *_a: _async_result({"n": 1}))
        save = Spy(lambda *_a: _async_result({"ok": True}))
        rt = create(tools={"current": {"load": load, "save": save}})
        view = rt.render(program, False).view
        rt.mount()
        rt.unmount()
        rt.mount()
        assert await view.query_manager.fire_mutation("m", {}) is True
        assert save.call_count == 1
        view.query_manager.invalidate()
        await wait_for(lambda: load.call_count == 2)
        rt.unmount()

    run_async(body())


async def _async_result(value):
    return value


def test_edit_removing_failed_query_reports_old_error_then_empty():
    async def body():
        log = []
        msg = create_headless_renderer(
            RendererCallbacks(
                on_error=lambda errors: log.append("onError " + ",".join(e["code"] for e in errors)),
                on_parse_result=lambda _r: log.append("onParseResult"),
            )
        )
        msg.update(inputs(response='q = Query("missing", {}, {n: 0})', tool_provider={}))
        await wait_for(lambda: log and log[-1] == "onError no-root,tool-not-found")
        log.clear()
        msg.update(inputs(response="root = Stack([])", tool_provider={}))
        await msg.settled()
        assert log == ["onError tool-not-found", "onParseResult", "onError "]
        msg.unmount()

    run_async(body())


@loop_test
def test_applies_state_defaults_at_mount_without_on_state_update():
    on_state_update = Spy()
    msg = create_headless_renderer(RendererCallbacks(on_state_update=on_state_update))
    tree = msg.update(inputs())
    assert child(tree.root, 0)["props"]["text"] == "Count: 0"
    assert not on_state_update.called
    msg.unmount()


def test_runs_action_and_rerenders_after_store_change():
    async def body():
        on_state_update = Spy()
        msg = create_headless_renderer(RendererCallbacks(on_state_update=on_state_update))
        tree = msg.update(inputs())
        button = child(tree.root, 1)
        await msg.view().trigger_action("Add", None, button["props"]["action"])
        await msg.settled()
        assert child(msg.tree().root, 0)["props"]["text"] == "Count: 1"
        assert on_state_update.call_count == 1
        assert match_object(on_state_update.last[0], {"$count": 1})
        msg.unmount()

    run_async(body())


def test_keeps_static_elements_identical_across_store_change():
    async def body():
        msg = create_headless_renderer(RendererCallbacks())
        before = msg.update(inputs())
        button = child(before.root, 1)
        await msg.view().trigger_action("Add", None, button["props"]["action"])
        await msg.settled()
        after = msg.tree()
        assert renders_same(child(after.root, 1), button) is True
        assert renders_same(child(after.root, 0), child(before.root, 0)) is False
        msg.unmount()

    run_async(body())


def test_query_tool_once_rerenders_and_reads_swapped_provider():
    async def body():
        program = "\n".join(
            ["root = Stack([t])", 'data = Query("load", {}, {n: 0})', 't = Text("n=" + data.n)']
        )
        first = Spy(lambda *_a: _async_result({"n": 1}))
        second = Spy(lambda *_a: _async_result({"n": 2}))
        msg = create_headless_renderer(RendererCallbacks())
        msg.update(inputs(response=program, tool_provider={"load": first}))
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=1")
        assert first.call_count == 1
        manager = msg.view().query_manager
        msg.update(inputs(response=program, tool_provider={"load": second}))
        assert msg.view().query_manager is manager
        assert not second.called
        manager.invalidate()
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=2")
        assert first.call_count == 1
        assert second.call_count == 1
        msg.unmount()

    run_async(body())


@loop_test
def test_ignores_updates_after_unmount():
    on_parse_result = Spy()
    msg = create_headless_renderer(RendererCallbacks(on_parse_result=on_parse_result))
    tree = msg.update(inputs())
    msg.unmount()
    assert msg.update(inputs(response=COUNTER + "\n")) is tree
    assert on_parse_result.call_count == 1


@loop_test
def test_apply_default_writes_once_never_while_streaming():
    on_state_update = Spy()
    msg = create_headless_renderer(RendererCallbacks(on_state_update=on_state_update))
    streaming = create_headless_renderer(RendererCallbacks())
    request = {
        "formName": "f",
        "componentType": "Input",
        "name": "x",
        "existingValue": UNDEFINED,
        "defaultValue": "d",
    }
    streaming.update(inputs(is_streaming=True))
    streaming.view().apply_default(request)
    assert streaming.view().get_field_value("f", "x") is UNDEFINED
    msg.update(inputs())
    msg.view().apply_default(request)
    assert msg.view().get_field_value("f", "x") == "d"
    msg.view().apply_default({**request, "existingValue": "d", "defaultValue": "e"})
    assert msg.view().get_field_value("f", "x") == "d"
    assert on_state_update.call_count == 1
    msg.unmount()
    streaming.unmount()


def _cell():
    value = {}

    class Cell:
        def get(self):
            return value

        def update(self, nxt):
            nonlocal value
            value = nxt(value) if callable(nxt) else nxt

    return Cell()


def test_field_validator_validates_registered_fields_on_submit():
    errors = _cell()
    v = create_field_validator(errors)
    email = {"value": "nope", "componentType": "Input"}
    holder = {"email": email}
    v.register_field("email", [{"type": "email"}], lambda: holder["email"])
    assert v.validate_form() is False
    assert v.get_field_error("email")
    holder["email"] = {"value": "a@b.co", "componentType": "Input"}
    assert v.validate_form() is True
    assert v.get_field_error("email") is None


def test_field_validator_keeps_record_clearing_absent_error():
    errors = _cell()
    v = create_field_validator(errors)
    before = errors.get()
    v.clear_field_error("x")
    assert errors.get() is before


def test_class_instance_methods_are_tools():
    async def body():
        class Tools:
            async def load(self, args=None):
                return {"n": 7}

        msg = create_headless_renderer(RendererCallbacks())
        program = 'root = Stack([t])\nq = Query("load", {}, {n: 0})\nt = Text("n=" + q.n)'
        msg.update(inputs(response=program, tool_provider=Tools()))
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=7")
        msg.unmount()

    run_async(body())


def test_own_tool_named_like_prototype_member_is_called():
    async def body():
        constructor = Spy(lambda *_a: _async_result({"n": 3}))
        provider = {"constructor": constructor}
        msg = create_headless_renderer(RendererCallbacks())
        program = 'root = Stack([t])\nq = Query("constructor", {}, {n: 0})\nt = Text("n=" + q.n)'
        msg.update(inputs(response=program, tool_provider=provider))
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=3")
        msg.unmount()

    run_async(body())


BOOM = {"component": "Chart", "error": Exception("boom")}
BANG = {"component": "Table", "error": "bang"}
BOOM_ERROR = {
    "source": "runtime",
    "code": "render-error",
    "component": "Chart",
    "message": "Component Chart render failed: boom",
}
BANG_ERROR = {
    "source": "runtime",
    "code": "render-error",
    "component": "Table",
    "message": "Component Table render failed: bang",
}


def test_render_error_set_after_commit_reaches_on_error():
    async def body():
        onError = Spy()
        msg = create_headless_renderer(RendererCallbacks(on_error=onError))
        msg.update(inputs())
        rt = msg.runtime
        calls = onError.call_count
        owner = {}
        rt.set_render_error(owner, BOOM)
        rt.set_render_error({}, BANG)
        assert onError.call_count == calls
        await flush()
        assert onError.call_count == calls + 1
        assert onError.last[0] == [BOOM_ERROR, BANG_ERROR]
        rt.set_render_error(owner, dict(BOOM))
        await flush()
        assert onError.call_count == calls + 1
        rt.set_render_error(owner, None)
        await flush()
        assert onError.last[0] == [BANG_ERROR]
        msg.unmount()

    run_async(body())


NULL_MAP = {"component": "Text", "error": TypeError("Cannot read properties of null (reading 'map')")}
RETRY_PROGRAM = 'root = Stack([t])\nq = Query("load", {}, {n: 0})\nt = Text("n=" + q.n)'


def _start_stream_failure():
    lists = []
    rt = create(
        RendererCallbacks(on_error=lambda errors: lists.append([e["code"] for e in errors])),
        tools={"current": {"load": lambda *_a: asyncio.Future()}},
    )
    owner = {}
    rt.render(RETRY_PROGRAM, True)
    rt.mount()
    rt.set_render_error(owner, NULL_MAP)
    return rt, owner, lists


def test_stream_failure_not_reported_when_renders_after_query_registered():
    async def body():
        rt, owner, lists = _start_stream_failure()
        rt.render(RETRY_PROGRAM, False)
        rt.set_render_error(owner, NULL_MAP)
        rt.commit()
        await flush()
        rt.render(RETRY_PROGRAM, False)
        rt.set_render_error(owner, None)
        rt.commit()
        await flush()
        assert not any("render-error" in lst for lst in lists)
        assert lists[-1] == []
        rt.unmount()

    run_async(body())


def test_stream_failure_not_reported_when_retry_fails_after_commit():
    async def body():
        rt, owner, lists = _start_stream_failure()
        rt.render(RETRY_PROGRAM, False)
        rt.commit()
        rt.set_render_error(owner, NULL_MAP)
        await flush()
        rt.render(RETRY_PROGRAM, False)
        rt.set_render_error(owner, None)
        rt.commit()
        await flush()
        assert not any("render-error" in lst for lst in lists)
        rt.unmount()

    run_async(body())


def test_stream_failure_reported_when_still_fails_once_query_registered():
    async def body():
        rt, owner, lists = _start_stream_failure()
        rt.render(RETRY_PROGRAM, False)
        rt.set_render_error(owner, NULL_MAP)
        rt.commit()
        await flush()
        assert lists[-1] == []
        rt.render(RETRY_PROGRAM, False)
        rt.set_render_error(owner, NULL_MAP)
        rt.commit()
        await flush()
        assert lists[-1] == ["render-error"]
        rt.unmount()

    run_async(body())


def test_drops_earlier_error_when_fails_while_streaming():
    async def body():
        lists = []
        rt = create(RendererCallbacks(on_error=lambda errors: lists.append([e["code"] for e in errors])))
        owner = {}
        rt.render(COUNTER, False)
        rt.mount()
        rt.set_render_error(owner, NULL_MAP)
        await flush()
        assert lists[-1] == ["render-error"]
        rt.render(COUNTER, True)
        rt.commit()
        rt.set_render_error(owner, NULL_MAP)
        rt.render(COUNTER + "\n", False)
        rt.set_render_error(owner, None)
        rt.commit()
        await flush()
        assert lists[-1] == []
        rt.unmount()

    run_async(body())


def test_reported_when_fails_after_stream_registering_nothing():
    async def body():
        lists = []
        rt = create(RendererCallbacks(on_error=lambda errors: lists.append([e["code"] for e in errors])))
        owner = {}
        rt.render(COUNTER, True)
        rt.mount()
        rt.set_render_error(owner, NULL_MAP)
        rt.render(COUNTER, False)
        rt.set_render_error(owner, NULL_MAP)
        rt.commit()
        await flush()
        assert lists[-1] == ["render-error"]
        rt.unmount()

    run_async(body())


def test_unmounted_runtime_reports_nothing():
    async def body():
        onError = Spy()
        msg = create_headless_renderer(RendererCallbacks(on_error=onError))
        msg.update(inputs())
        calls = onError.call_count
        msg.unmount()
        msg.runtime.set_render_error({}, BANG)
        await flush()
        assert onError.call_count == calls

    run_async(body())


def test_mount_notifies_when_store_changed_before_subscribe():
    rt = create()
    view = rt.render('root = Stack([Text("static")])', False).view
    view.set_field_value("f", "Input", "x", "default")
    notified = Spy()
    rt.subscribe(notified)
    rt.mount()
    assert notified.called
    assert view.get_field_value("f", "x") == "default"
    rt.unmount()


def test_mount_does_not_notify_when_nothing_changed():
    rt = create()
    rt.render('root = Stack([Text("static")])', False)
    notified = Spy()
    rt.subscribe(notified)
    rt.mount()
    assert not notified.called
    rt.unmount()


def test_same_provider_keeps_results_map_updated_in_place():
    async def body():
        provider = {"load": Spy(lambda *_a: _async_result({"n": 1}))}
        msg = create_headless_renderer(RendererCallbacks())
        msg.update(inputs(response=RETRY_PROGRAM, tool_provider=provider))
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=1")
        manager = msg.view().query_manager
        provider["load"] = Spy(lambda *_a: _async_result({"n": 5}))
        msg.update(inputs(response=RETRY_PROGRAM, tool_provider=provider))
        assert msg.view().query_manager is manager
        manager.invalidate()
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=5")
        msg.unmount()

    run_async(body())


def test_inline_provider_recreated_fetches_once_one_manager():
    async def body():
        calls = Spy()
        msg = create_headless_renderer(RendererCallbacks())

        def provider():
            async def load(args=None):
                calls()
                return {"n": 1}

            return {"load": load}

        msg.update(inputs(response=RETRY_PROGRAM, tool_provider=provider()))
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=1")
        manager = msg.view().query_manager
        for _ in range(5):
            msg.update(inputs(response=RETRY_PROGRAM, tool_provider=provider()))
            await asyncio.sleep(0)
        await msg.settled()
        assert msg.view().query_manager is manager
        assert calls.call_count == 1
        msg.unmount()

    run_async(body())


@loop_test
def test_provider_null_and_back_gets_new_manager():
    msg = create_headless_renderer(RendererCallbacks())

    async def load(args=None):
        return {"n": 1}

    msg.update(inputs(response=RETRY_PROGRAM, tool_provider={"load": load}))
    manager = msg.view().query_manager
    msg.update(inputs(response=RETRY_PROGRAM, tool_provider=None))
    assert msg.view().query_manager is not manager
    msg.unmount()


@pytest.mark.parametrize(
    "literal,stored",
    [
        ('{value: "USD", label: "US Dollar"}', {"value": "USD", "label": "US Dollar"}),
        ("{value: true, other: false}", {"value": True, "other": False}),
    ],
)
@loop_test
def test_var_bound_field_reads_value_key_as_stored(literal, stored):
    bound = any_()
    mark_reactive(bound)
    choice = define_component(
        name="Choice", props=object_({"name": string(), "value": bound}), description="", component=None
    )
    lib = create_library(root="Choice", components=[choice])
    msg = create_headless_renderer(RendererCallbacks())
    tree = msg.update(
        HeadlessInputs(
            response=f'$choice = {literal}\nroot = Choice("c", $choice)', is_streaming=False, library=lib
        )
    )
    view = msg.view()
    field = resolve_state_field(
        "c",
        tree.root["props"]["value"],
        view.store,
        view.evaluation_context,
        lambda _n: UNDEFINED,
        lambda _n, _v: None,
    )
    assert field.is_reactive is True
    assert field.value == stored
    msg.unmount()


@loop_test
def test_restored_form_and_defaults_fire_no_on_state_update():
    on_state_update = Spy()
    msg = create_headless_renderer(RendererCallbacks(on_state_update=on_state_update))
    msg.update(inputs(initial_state={"$count": 3, "form": {"f": {"value": 1}}}))
    assert not on_state_update.called
    assert msg.view().store.get("form") == {"f": {"value": 1}}
    msg.view().set_field_value("form", "Input", "g", "x", False)
    assert on_state_update.call_count == 1
    msg.unmount()


@loop_test
def test_new_initial_state_on_mounted_fires_no_on_state_update():
    on_state_update = Spy()
    msg = create_headless_renderer(RendererCallbacks(on_state_update=on_state_update))
    msg.update(inputs(initial_state={"$count": 3, "form": {"f": {"value": 1}}}))
    msg.update(inputs(initial_state={"$count": 7, "form": {"f": {"value": 2}}}))
    assert not on_state_update.called
    assert msg.view().store.get_snapshot() == {"$count": 7, "form": {"f": {"value": 2}}}
    msg.unmount()


def test_report_on_server_delivers_once_no_mount():
    on_parse_result = Spy()
    onError = Spy()
    on_state_update = Spy()
    rt = create(
        RendererCallbacks(on_parse_result=on_parse_result, on_error=onError, on_state_update=on_state_update)
    )
    view = rt.render('root = Stack([Nope("x")])', False).view
    rt.report_on_server()
    assert on_parse_result.call_count == 1
    assert on_parse_result.last[0] is rt.get_parse_result()
    assert onError.call_count == 1
    assert len(onError.last[0]) > 0
    assert not on_state_update.called
    assert view.store.get_snapshot() == {}


def test_reactive_marks_schema_it_returns():
    schema = string()
    assert reactive(schema) is schema
    assert is_reactive_schema(schema) is True


@loop_test
def test_exported_parameter_types():
    errors = {}

    class Cell:
        def get(self):
            return errors

        def update(self, nxt):
            nonlocal errors
            errors = nxt(errors) if callable(nxt) else nxt

    validator = create_field_validator(Cell())
    validator.validate_field("name", "", [{"type": "required"}])
    assert validator.get_field_error("name")
    failure = {"component": "Chart", "error": Exception("boom")}
    rt = create()
    rt.render(COUNTER, False)
    rt.mount()
    rt.set_render_error({}, failure)
    rt.unmount()


def test_retry_refetches_failed_queries():
    async def body():
        state = {"fail": True}

        async def load(args=None):
            if state["fail"]:
                raise Exception("down")
            return {"n": 4}

        spy = Spy(load)
        msg = create_headless_renderer(RendererCallbacks(on_error=lambda _e: None))
        msg.update(inputs(response=RETRY_PROGRAM, tool_provider={"load": spy}))
        await wait_for(lambda: len(msg.tree().query_errors) == 1)
        state["fail"] = False
        msg.runtime.retry()
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=4")
        assert msg.tree().query_errors == []
        assert spy.call_count == 2
        msg.unmount()

    run_async(body())


def test_provider_null_and_back_new_manager_same_render_no_error():
    async def body():
        onError = Spy()
        load = Spy(lambda *_a: _async_result({"n": 1}))
        msg = create_headless_renderer(RendererCallbacks(on_error=onError))
        msg.update(inputs(response=RETRY_PROGRAM, tool_provider={"load": load}))
        await wait_for(lambda: child(msg.tree().root, 0)["props"]["text"] == "n=1")
        first = msg.view().query_manager
        msg.update(inputs(response=RETRY_PROGRAM, tool_provider=None))
        none = msg.view().query_manager
        assert none is not first
        msg.update(inputs(response=RETRY_PROGRAM, tool_provider={"load": load}))
        assert msg.view().query_manager is not none
        await wait_for(lambda: load.call_count == 2)
        await msg.settled()
        reported = [e for c in onError.calls for e in c[0][0]]
        assert [e for e in reported if "toolProvider is null" in e["message"]] == []
        msg.unmount()

    run_async(body())


def test_initial_state_echoed_from_on_state_update_keeps_view():
    async def body():
        holder = {"initial_state": {"$count": 3}}
        msg = create_headless_renderer(
            RendererCallbacks(on_state_update=lambda state: holder.update(initial_state=dict(state)))
        )
        msg.update(inputs(initial_state=holder["initial_state"]))
        view = msg.view()
        await view.trigger_action("Add", None, child(msg.tree().root, 1)["props"]["action"])
        await msg.settled()
        assert match_object(holder["initial_state"], {"$count": 4})
        msg.update(inputs(initial_state=holder["initial_state"]))
        assert msg.view() is view
        assert child(msg.tree().root, 0)["props"]["text"] == "Count: 4"
        msg.unmount()

    run_async(body())


@loop_test
def test_initial_state_new_content_applied_again():
    msg = create_headless_renderer(RendererCallbacks())
    msg.update(inputs(initial_state={"form": {"f": {"value": 1}}}))
    msg.update(inputs(initial_state={"form": {"f": {"value": 2}}}))
    assert msg.view().store.get("form") == {"f": {"value": 2}}
    msg.unmount()


def test_new_library_starts_new_runtime_fresh_store():
    async def body():
        msg = create_headless_renderer(RendererCallbacks())
        msg.update(inputs())
        first = msg.runtime
        await msg.view().trigger_action("Add", None, child(msg.tree().root, 1)["props"]["action"])
        await msg.settled()
        assert child(msg.tree().root, 0)["props"]["text"] == "Count: 1"
        next_lib = create_library(root="Stack", components=[Stack, Text, Button])
        msg.update(inputs(library=next_lib))
        assert msg.runtime is not first
        assert child(msg.tree().root, 0)["props"]["text"] == "Count: 0"
        msg.unmount()

    run_async(body())


def test_render_error_before_commit_never_mixes_previous_frame():
    async def body():
        lists = []
        rt = create(RendererCallbacks(on_error=lambda errors: lists.append([e["code"] for e in errors])))
        rt.render('root = Stack([Nope("x")])', False)
        rt.mount()
        assert "render-error" not in lists[-1]
        assert len(lists[-1]) > 0
        a_codes = lists[-1]
        rt.render(COUNTER, False)
        rt.set_render_error({}, {"component": "Text", "error": Exception("boom")})
        await flush()
        rt.commit()
        for lst in lists:
            mixed = "render-error" in lst and any(code in lst for code in a_codes)
            assert not mixed
        assert lists[-1] == ["render-error"]
        rt.unmount()

    run_async(body())


def test_callback_throws_inside_mount_still_attaches_listener():
    on_state_update = Spy()

    def bad_error(_e):
        raise Exception("onError failed")

    rt = create(RendererCallbacks(on_state_update=on_state_update, on_error=bad_error))
    view = rt.render('$count = 0\nroot = Stack([Nope("x")])', False).view
    with pytest.raises(Exception, match="onError failed"):
        rt.mount()
    view.set_field_value(None, None, "$count", 5, False)
    assert on_state_update.call_count == 1
    rt.unmount()


@pytest.mark.parametrize("order", ["render then mount", "mount then render"])
def test_mount_before_first_render_restored_state_no_on_state_update(order):
    on_state_update = Spy()
    restored = {"$count": 3, "form": {"f": {"value": 1}}}
    rt = create(RendererCallbacks(on_state_update=on_state_update), {}, restored)
    if order == "render then mount":
        rt.render(COUNTER, False)
        rt.mount()
    else:
        rt.mount()
        rt.render(COUNTER, False)
        rt.commit()
    assert not on_state_update.called
    assert rt.render(COUNTER, False).view.store.get("form") == restored["form"]
    rt.render(COUNTER, False).view.set_field_value("form", "Input", "g", "x", False)
    assert on_state_update.call_count == 1
    rt.unmount()


def _bundle(code, end=True):
    import json

    program = "\n".join(
        [
            "root = Stack([a, b])",
            'q = Query("sales_total", {}, {n: 0})',
            'r = Query("plain", {}, {n: 0})',
            'a = Text("q=" + q.n)',
            'b = Text("r=" + r.n)',
        ]
    )
    scripts = json.dumps([{"name": "sales_total", "code": code}])
    head = "]]>openui:content\n" + program + '\n]]>openui:scripts {"count":1}\n' + scripts + "\n"
    return head + ("]]>openui:end\n" if end else "")


def test_script_revision_change_refetches_only_that_query():
    async def body():
        sales_total = Spy(lambda *_a: _async_result({"n": 1}))
        plain = Spy(lambda *_a: _async_result({"n": 2}))
        provider = {"sales_total": sales_total, "plain": plain}
        msg = create_headless_renderer(RendererCallbacks())
        msg.update(inputs(response=_bundle("async () => 1"), tool_provider=provider))
        await wait_for(lambda: child(msg.tree().root, 1)["props"]["text"] == "r=2")
        assert sales_total.call_count == 1
        msg.update(inputs(response=_bundle("async () => 2"), tool_provider=provider))
        await wait_for(lambda: sales_total.call_count == 2)
        await msg.settled()
        assert plain.call_count == 1
        msg.unmount()

    run_async(body())


def test_is_query_loading_true_while_framed_bundle_streams():
    msg = create_headless_renderer(RendererCallbacks())

    async def sales(args=None):
        return {"n": 1}

    async def plain(args=None):
        return {"n": 2}

    provider = {"sales_total": sales, "plain": plain}
    streaming = msg.update(
        inputs(response=_bundle("async () => 1", False), is_streaming=True, tool_provider=provider)
    )
    assert streaming.is_query_loading is True
    bare = create_headless_renderer(RendererCallbacks())
    program = "\n".join(
        [
            "root = Stack([a, b])",
            'q = Query("sales_total", {}, {n: 0})',
            'r = Query("plain", {}, {n: 0})',
            'a = Text("q=" + q.n)',
            'b = Text("r=" + r.n)',
        ]
    )
    assert (
        bare.update(inputs(response=program, is_streaming=True, tool_provider=provider)).is_query_loading
        is False
    )
    msg.unmount()
    bare.unmount()


def test_trigger_and_retry_do_nothing_while_bundle_blocked():
    async def body():
        state = {"fail": True}

        async def sales(args=None):
            if state["fail"]:
                raise Exception("down")
            return {"n": 1}

        async def plain(args=None):
            return {"n": 2}

        sales_spy = Spy(sales)
        plain_spy = Spy(plain)
        on_action = Spy()
        msg = create_headless_renderer(RendererCallbacks(on_action=on_action, on_error=lambda _e: None))
        provider = {"sales_total": sales_spy, "plain": plain_spy}
        msg.update(inputs(response=_bundle("async () => 1"), tool_provider=provider))
        await wait_for(lambda: len(msg.tree().query_errors) == 1)
        state["fail"] = False
        msg.update(
            inputs(response=_bundle("async () => 1", False), is_streaming=True, tool_provider=provider)
        )
        await msg.view().trigger_action("hi")
        msg.runtime.retry()
        await asyncio.sleep(0)
        assert not on_action.called
        assert sales_spy.call_count == 1
        msg.update(inputs(response=_bundle("async () => 1"), tool_provider=provider))
        await msg.view().trigger_action("hi")
        assert on_action.call_count == 1
        msg.runtime.retry()
        await wait_for(lambda: sales_spy.call_count == 2)
        msg.unmount()

    run_async(body())
