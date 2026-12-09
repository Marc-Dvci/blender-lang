"""Port of lang-core src/parser/__tests__/entry.test.ts."""

from __future__ import annotations

from types import SimpleNamespace

from conftest import match_object

from openui_lang._js import UNDEFINED
from openui_lang.parser.parser import parse
from openui_lang.parser.types import ParamMap
from openui_lang.runtime.evaluate_tree import EvalContext, evaluate_root
from openui_lang.runtime.evaluator import EvaluationContext

schema = ParamMap(
    {
        "Card": {"params": [{"name": "children", "required": True}]},
        "Title": {"params": [{"name": "text", "required": True}]},
    }
)


def codes(result):
    return [e["code"] for e in result["meta"]["errors"]]


def test_falls_back_to_first_root_component_statement_after_state_with_warning():
    result = parse('$t = 1\npage = Card([t])\nt = Title("x")', schema, "Card")
    assert match_object(result["root"], {"typeName": "Card", "statementId": "page"})
    assert match_object(result["meta"]["errors"], [{"code": "no-root", "severity": "warning"}])


def test_falls_back_to_later_root_component_statement_when_children_first():
    result = parse('t = Title("x")\npage = Card([t])', schema, "Card")
    assert match_object(result["root"], {"typeName": "Card", "statementId": "page"})
    assert result["meta"]["orphaned"] == []
    assert match_object(result["meta"]["errors"], [{"code": "no-root", "severity": "warning"}])


def test_renders_nothing_and_no_orphans_when_no_entry():
    result = parse('t = Title("x")', schema, "Card")
    assert result["root"] is None
    assert result["meta"]["orphaned"] == []
    assert len(result["meta"]["errors"]) == 1
    assert result["meta"]["errors"][0]["code"] == "no-root"
    assert "severity" not in result["meta"]["errors"][0]
    assert codes(parse("page = Card([])", schema)) == ["no-root"]


def test_evaluates_a_ternary_entry_at_runtime():
    result = parse('$t = true\nroot = $t ? a : b\na = Title("A")\nb = Title("B")', schema)
    assert result["meta"]["errors"] == []
    ctx = EvaluationContext(get_state=lambda _n: False, resolve_ref=lambda _n: UNDEFINED)
    picked = evaluate_root(result, EvalContext(ctx=ctx, library=SimpleNamespace(components={}), store=None))
    assert match_object(picked, {"typeName": "Title", "props": {"text": "B"}})


def test_unknown_at_name_call_is_unknown_function_and_keeps_statement():
    result = parse('root = Title("p" + @Foo(1))', schema)
    assert codes(result) == ["unknown-function"]
    assert match_object(result["root"]["props"]["text"], {"k": "BinOp", "right": {"k": "Null"}})
