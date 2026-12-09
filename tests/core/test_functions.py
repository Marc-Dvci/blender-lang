"""Port of lang-core src/runtime/__tests__/functions.test.ts."""

from __future__ import annotations

import pytest
from conftest import match_object

from openui_lang._js import UNDEFINED, is_nullish, to_fixed
from openui_lang.functions import define_function
from openui_lang.library import create_library, define_component
from openui_lang.parser.expressions import parse_expression
from openui_lang.parser.lexer import tokenize
from openui_lang.parser.parser import create_parser, create_streaming_parser
from openui_lang.runtime.evaluate_tree import EvalContext, evaluate_element_props
from openui_lang.runtime.evaluator import EvaluationContext, RuntimeFunction, evaluate
from openui_lang.schema import any_, array, default_, number, object_, optional, string

Text = define_component(
    name="Text", props=object_({"value": any_()}), description="Shows a value", component=None
)


def _percent(a):
    return f"{to_fixed((a['part'] / a['total']) * 100, 1)}%"


def _sum2(a):
    label = "" if is_nullish(a.get("label")) else a["label"]
    return f"{label}{sum(a['numbers'])}"


fns = [
    define_function(
        name="Percent",
        description="Formats part / total as a percentage",
        params=object_({"part": number(), "total": default_(number(), 100)}),
        returns=string(),
        fn=_percent,
    ),
    define_function(
        name="Sum2",
        description="Sums numbers, with an optional label",
        params=object_({"numbers": array(number()), "label": optional(string())}),
        fn=_sum2,
    ),
]
lib = create_library(root="Text", components=[Text], functions=fns)
schema = lib.to_json_schema()
functions = {
    name: RuntimeFunction(params=s["params"], fn=lib.functions[name].fn, returns=s.get("returns"))
    for name, s in schema["functions"].items()
}


def eval_root(root, state=None):
    state = state or {}
    errors = []
    ctx = EvaluationContext(
        get_state=lambda n: state.get(n, UNDEFINED), resolve_ref=lambda _n: UNDEFINED, functions=functions
    )
    evaluated = evaluate_element_props(root, EvalContext(ctx=ctx, library=lib, store=None, errors=errors))
    return {"value": evaluated["props"]["value"], "errors": [e["message"] for e in errors]}


def run(source, state=None):
    result = create_parser(schema, "Text").parse(f"root = Text({source})")
    return {**eval_root(result["root"], state), "parseErrors": [e["code"] for e in result["meta"]["errors"]]}


def test_described_in_to_spec_and_to_json_schema():
    assert lib.to_spec()["functions"]["Percent"] == {
        "signature": "Percent(part: number, total?: number) → string",
        "description": "Formats part / total as a percentage",
    }
    assert list(schema["functions"]["Percent"]["params"]["properties"]) == ["part", "total"]


def test_map_args_by_name_validate_literals_apply_defaults():
    assert run("@Percent(1, 4)") == {"value": "25.0%", "errors": [], "parseErrors": []}
    assert run("@Percent(25)")["value"] == "25.0%"
    assert match_object(run('@Percent("1", 4)'), {"value": None, "parseErrors": ["type-mismatch"]})
    assert match_object(
        run("@Sum2([1, 2], 3, 4)"), {"value": "3", "parseErrors": ["excess-args", "type-mismatch"]}
    )
    assert run("@Sum2([1], null)")["value"] == "1"


def test_validate_literal_args_in_query_and_mutation_at_parse_time():
    errors = create_parser(schema, "Text").parse(
        'root = Text("a")\nq = Query("save", { p: @Sum2([@Percent("bad")]), n: @Percent(3) })\n'
        'm = Mutation("save", { p: @Percent("bad") })'
    )["meta"]["errors"]
    assert [[e["code"], e.get("statementId")] for e in errors] == [
        ["type-mismatch", "q"],
        ["type-mismatch", "m"],
    ]


def test_validate_dynamic_args_at_runtime_without_touching_data():
    state = {"$n": [1, "x", 2]}
    assert match_object(run("@Sum2($n)", state), {"value": "3", "parseErrors": []})
    assert state["$n"] == [1, "x", 2]
    assert run("@Percent($p)", {"$p": "1"})["errors"] == [
        'Evaluating prop "value" on Text failed: @Percent: field "/part" expects number but got string'
    ]
    assert match_object(run("@Percent($p)", {}), {"value": None, "errors": []})


def test_run_on_every_streamed_chunk():
    stream = create_streaming_parser(schema, "Text")
    assert eval_root(stream.push("root = Text(@Percent(1")["root"])["value"] == "1.0%"
    assert eval_root(stream.push("2, 4))")["root"])["value"] == "300.0%"


def test_take_positional_args_from_parse_expression_alone():
    ctx = EvaluationContext(get_state=lambda _n: UNDEFINED, resolve_ref=lambda _n: None, functions=functions)

    def eval_source(src):
        return evaluate(parse_expression(tokenize(src)), ctx)

    assert eval_source("@Sum([1, 2, 3])") == 6
    assert match_object(eval_source('@ToAssistant("hi")'), {"steps": [{"message": "hi"}]})
    assert eval_source("@Percent(1, 4)") == "25.0%"


@pytest.mark.parametrize("name", ["Sum", "Text"])
def test_reject_name_taken_by_builtin_or_component(name):
    fn = define_function(name=name, description="", params=object_({}), fn=lambda _a: 1)
    with pytest.raises(ValueError, match="collides"):
        create_library(components=[Text], functions=[fn])


def test_listed_in_prompt_with_generated_builtin_lines():
    line = "@Percent(part: number, total?: number) → string — Formats part / total"
    plain = create_library(root="Text", components=[Text])
    assert "@Sum(numbers: number[]) → number — Sum of numeric array" in lib.prompt({"toolCalls": True})
    assert f"## Built-in Functions\n\n{line}" in lib.prompt()
    assert "@Percent" not in plain.prompt({"toolCalls": True})
    assert "## Built-in Functions" not in plain.prompt({"toolCalls": True, "builtinFunctions": False})
