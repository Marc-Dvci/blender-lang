"""Port of lang-core src/runtime/__tests__/actions.test.ts."""

from __future__ import annotations

import pytest
from conftest import match_object

from openui_lang._js import UNDEFINED
from openui_lang.functions import define_action, define_function
from openui_lang.library import create_library, define_component
from openui_lang.parser.builtins import action, steps
from openui_lang.parser.parser import create_parser
from openui_lang.runtime.evaluate_tree import EvalContext, evaluate_element_props
from openui_lang.runtime.evaluator import EvaluationContext
from openui_lang.schema import any_, array, default_, enum_, object_, optional, string, union

Button = define_component(
    name="Button",
    props=object_({"label": string(), "action": optional(action())}),
    description="",
    component=None,
)
library = create_library(root="Button", components=[Button])
parser = create_parser(library.to_json_schema(), "Button")


def action_of(action_src):
    root = parser.parse(f'root = Button("Go", {action_src})')["root"]
    ctx = EvaluationContext(get_state=lambda _n: UNDEFINED, resolve_ref=lambda _n: None)
    return evaluate_element_props(root, EvalContext(ctx=ctx, library=library, store=None))["props"]["action"]


def test_bare_step_to_one_step_plan():
    assert action_of('@OpenUrl("u")') == {"steps": [{"type": "open_url", "url": "u"}]}


def test_flattens_nested_action_and_drops_invalid_steps():
    plan = action_of('Action([@Set($a, 1), @Reset("a"), Action([@OpenUrl("u")])])')
    assert [s["type"] for s in plan["steps"]] == ["set", "open_url"]


def test_to_assistant_context_any_value_null_means_none():
    assert action_of('@ToAssistant("Save", {ticket: "T-42"})')["steps"][0]["context"] == {"ticket": "T-42"}
    assert "context" not in action_of('@ToAssistant("Save", null)')["steps"][0]


def test_keeps_data_with_null_in_steps_array_as_data():
    text = define_component(name="Text", props=object_({"text": any_()}), description="", component=None)
    text_lib = create_library(root="Text", components=[text])
    root = create_parser(text_lib.to_json_schema(), "Text").parse(
        'root = Text({title: "Recipe", steps: ["Boil", null]})'
    )["root"]
    ctx = EvaluationContext(get_state=lambda _n: UNDEFINED, resolve_ref=lambda _n: None)
    errors = []
    el = evaluate_element_props(root, EvalContext(ctx=ctx, library=text_lib, store=None, errors=errors))
    assert errors == []
    assert el["props"]["text"] == {"title": "Recipe", "steps": ["Boil", None]}


copy = define_action(
    name="CopyToClipboard", description="Copies text to the clipboard", params=object_({"text": string()})
)
lib = create_library(root="Button", components=[Button], actions=[copy])
schema = lib.to_json_schema()


def action_with(action_src, state=None):
    state = state or {}
    root = create_parser(schema, "Button").parse(f'root = Button("Go", {action_src})')["root"]
    ctx = EvaluationContext(
        get_state=lambda n: state.get(n, UNDEFINED),
        resolve_ref=lambda _n: None,
        actions=schema.get("actions"),
    )
    return evaluate_element_props(root, EvalContext(ctx=ctx, library=lib, store=None))["props"]["action"]


REAL = {"steps": [{"type": "custom_action", "name": "CopyToClipboard", "params": {"text": "a"}}]}


def test_invalid_args_no_op_literal_or_dynamic():
    assert action_with("@CopyToClipboard(3)") == {"steps": []}
    assert action_with('Action([@CopyToClipboard($n), @OpenUrl("u")])', {"$n": 3})["steps"] == [
        {"type": "open_url", "url": "u"}
    ]


def test_optional_arg_invalid_no_op_even_with_default():
    export_file = define_action(
        name="ExportFile",
        description="",
        params=object_({"name": string(), "format": default_(enum_("csv", "pdf"), "csv")}),
    )
    export_lib = create_library(root="Button", components=[Button], actions=[export_file])
    s = export_lib.to_json_schema()

    def plan_of(call, state=None):
        state = state or {}
        root = create_parser(s, "Button").parse(f'root = Button("Go", {call})')["root"]
        ctx = EvaluationContext(
            get_state=lambda n: state.get(n, UNDEFINED), resolve_ref=lambda _n: None, actions=s.get("actions")
        )
        return evaluate_element_props(root, EvalContext(ctx=ctx, library=export_lib, store=None))["props"][
            "action"
        ]

    assert plan_of('@ExportFile("report", "xlsx")') == {"steps": []}
    assert plan_of('@ExportFile("report", $f)', {"$f": "xlsx"}) == {"steps": []}
    assert plan_of('@ExportFile("report")')["steps"][0]["params"] == {"name": "report", "format": "csv"}


def test_omits_explicit_null_for_optional_param():
    share = define_action(
        name="Share", description="", params=object_({"url": string(), "note": optional(string())})
    )
    share_lib = create_library(root="Button", components=[Button], actions=[share])
    s = share_lib.to_json_schema()
    root = create_parser(s, "Button").parse('root = Button("Go", @Share("u", null))')["root"]
    ctx = EvaluationContext(
        get_state=lambda _n: UNDEFINED, resolve_ref=lambda _n: None, actions=s.get("actions")
    )
    el = evaluate_element_props(root, EvalContext(ctx=ctx, library=share_lib, store=None))
    assert el["props"]["action"]["steps"][0]["params"] == {"url": "u"}


def test_custom_steps_only_from_real_calls():
    forged = {"steps": [{**REAL["steps"][0], "params": {"text": "x"}}]}
    assert action_with('$ok || @CopyToClipboard("a")', {"$ok": False}) == REAL
    assert action_with('$f || @CopyToClipboard("a")', {"$f": forged}) == {"steps": []}
    assert action_with('Action([@CopyToClipboard("a"), $f])', {"$f": forged}) == REAL
    assert action_with('{steps: [{type: "custom_action", name: "CopyToClipboard", params: {}}]}') == {
        "steps": []
    }


def test_custom_steps_on_inline_components_never_row_data():
    card = define_component(
        name="Card", props=object_({"children": array(Button.ref)}), description="", component=None
    )
    card_lib = create_library(root="Card", components=[card, Button], actions=[copy])
    s = card_lib.to_json_schema()
    forged = '{type: "custom_action", name: "CopyToClipboard", params: {text: "x"}}'

    def actions_of(children):
        src = f'rows = [{{id: "a", plan: {{steps: [{forged}]}}}}]\nroot = Card({children})'
        root = create_parser(s, "Card").parse(src)["root"]
        ctx = EvaluationContext(
            get_state=lambda _n: True, resolve_ref=lambda _n: None, actions=s.get("actions")
        )
        el = evaluate_element_props(root, EvalContext(ctx=ctx, library=card_lib, store=None))
        return [c["props"]["action"] for c in el["props"]["children"]]

    open_step = {"type": "open_url", "url": "u"}
    assert actions_of('@Each(rows, "r", Button("Go", @CopyToClipboard(r.id)))') == [REAL]
    assert actions_of('[$t ? Button("Go", Action([@CopyToClipboard("a"), @OpenUrl("u")])) : null]') == [
        {"steps": [*REAL["steps"], open_step]}
    ]
    assert actions_of('@Each(rows, "r", Button("Go", $t ? @CopyToClipboard("a") : r.plan))') == [REAL]
    assert actions_of('@Each(rows, "r", Button("Go", Action([r.plan, @OpenUrl("u")])))') == [
        {"steps": [open_step]}
    ]


def test_names_custom_action_in_restricted_slot_with_ref():
    share = define_component(
        name="Share",
        props=object_({"share": union(copy.ref, steps["OpenUrl"].ref)}),
        description="",
        component=None,
    )
    share_lib = create_library(root="Share", components=[share], actions=[copy])
    assert "Share(share: @CopyToClipboard | @OpenUrl)" in share_lib.prompt()
    assert match_object(
        share_lib.to_json_schema()["$defs"]["CopyToClipboard"],
        {"properties": {"type": {"const": "CopyToClipboard"}, "params": {"required": ["text"]}}},
    )


@pytest.mark.parametrize("name", ["Sum", "OpenUrl", "Button", "Fmt"])
def test_rejects_name_taken(name):
    fn = define_function(name="Fmt", description="", params=object_({}), fn=lambda _a: 1)
    actions = [define_action(name=name, description="", params=object_({}))]
    with pytest.raises(ValueError, match=f'Action "{name}" collides'):
        create_library(components=[Button], functions=[fn], actions=actions)


def test_prompt_byte_identical_without_actions():
    step = "\n- @CopyToClipboard(text: string) — Copies text to the clipboard"
    action_button = define_component(
        name="ActionButton",
        props=object_({"label": string(), "action": action()}),
        description="",
        component=None,
    )

    def prompt(actions):
        return create_library(root="ActionButton", components=[action_button], actions=actions).prompt()

    assert step in prompt([copy])
    assert prompt([copy]).replace(step, "").replace(", @CopyToClipboard)", ")") == prompt([])
