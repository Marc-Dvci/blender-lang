"""Port of lang-core src/parser/__tests__/toolCompatibility.test.ts."""

from __future__ import annotations

import pytest
from conftest import CallSpy, match_object

from openui_lang._js import UNDEFINED, js_string
from openui_lang.functions import define_function
from openui_lang.library import create_library, define_component
from openui_lang.parser.parser import create_parser
from openui_lang.runtime.evaluator import EvaluationContext, RuntimeFunction, evaluate
from openui_lang.schema import any_, default_, number, object_, string

Text = define_component(
    name="Text", description="Shows a value", props=object_({"value": any_()}), component=None
)

CASES = [
    ("@Format(25)", "25:default", []),
    ("@Format(25, null)", "25:default", []),
    ('@Format(25, "label")', "25:label", []),
    ("@Format(25, 10)", "25:default", ["type-mismatch"]),
    ('@Format("bad")', None, ["type-mismatch"]),
    ("@Format()", None, ["missing-required"]),
    ("@Format(null)", None, ["null-required"]),
    ('@Format(25, "label", 3)', "25:label", ["excess-args"]),
    ("@Format($n)", "2:default", []),
    ("@Each([1, 2], x, @Format(x))", ["1:default", "2:default"], []),
    ("@Each([1, 2], x, @Each([3, 4], y, x + y))", [[4, 5], [5, 6]], []),
    ("false ? @Format(99) : 42", 42, []),
]


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
@pytest.mark.parametrize("expression,expected,codes", CASES)
def test_preserves_expression(kind, expression, expected, codes):
    spy = CallSpy(lambda a: f"{js_string(a['value'])}:{a['label']}")
    format_fn = define_function(
        name="Format",
        description="Formats a value",
        params=object_({"value": number(), "label": default_(string(), "default")}),
        returns=string(),
        fn=spy,
    )
    library = create_library(root="Text", components=[Text], functions=[format_fn])
    schema = library.to_json_schema()
    result = create_parser(schema, "Text").parse(
        f'root = Text("Healthy")\njob = {kind}("save", {{value: {expression}}})'
    )
    job = [*result["queryStatements"], *result["mutationStatements"]][0]
    # Normalization validates and names expressions; it must not run library functions.
    assert not spy.called
    assert [e["code"] for e in result["meta"]["errors"]] == codes
    assert all(e.get("statementId") == "job" for e in result["meta"]["errors"])
    fn_schema = schema["functions"]["Format"]
    value = evaluate(
        job["argsAST"],
        EvaluationContext(
            get_state=lambda _n: 2,
            resolve_ref=lambda _n: UNDEFINED,
            functions={
                "Format": RuntimeFunction(
                    params=fn_schema["params"], fn=spy, returns=fn_schema.get("returns")
                )
            },
        ),
    )
    assert value == {"value": expected}
    if expected is None or expression.startswith("false"):
        assert not spy.called


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
def test_keeps_set_reset_run_as_action_data(kind):
    library = create_library(root="Text", components=[Text])
    result = create_parser(library.to_json_schema(), "Text").parse(
        f'root = Text("Healthy")\njob = {kind}("save", {{plan: Action([@Set($n, $n + 1), @Reset($n), @Run(q)])}})\n'
        'q = Query("load")'
    )
    job = next(
        s for s in [*result["queryStatements"], *result["mutationStatements"]] if s["statementId"] == "job"
    )
    resolve_ref = CallSpy(lambda _n: None)
    args = evaluate(job["argsAST"], EvaluationContext(get_state=lambda _n: 2, resolve_ref=resolve_ref))
    assert match_object(
        args,
        {
            "plan": {
                "steps": [
                    {"type": "set", "target": "$n"},
                    {"type": "reset"},
                    {"type": "run", "statementId": "q", "refType": "query"},
                ]
            }
        },
    )
    assert not resolve_ref.called
