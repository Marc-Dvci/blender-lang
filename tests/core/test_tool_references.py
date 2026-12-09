"""Port of lang-core src/parser/__tests__/toolReferences.test.ts."""

from __future__ import annotations

import pytest

from openui_lang.parser.parser import parse
from openui_lang.parser.types import ParamMap
from openui_lang.runtime.evaluator import EvaluationContext, evaluate

schema = ParamMap({"Title": {"params": [{"name": "text", "required": True}]}})
ctx = EvaluationContext(get_state=lambda _n: 3, resolve_ref=lambda _n: {"value": 7})


def tool(kind: str, source: str):
    result = parse(f'root = Title("Healthy")\njob = {kind}(tool, args)\n{source}', schema)
    job = next(
        s for s in [*result["queryStatements"], *result["mutationStatements"]] if s["statementId"] == "job"
    )
    return result, job


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
def test_resolves_forward_and_chained_references(kind):
    result, job = tool(
        kind, 'tool = "save"\nargs = {amount: amount, nested: [alias]}\namount = 42\nalias = amount'
    )
    assert result["meta"]["errors"] == []
    assert result["meta"]["orphaned"] == []
    assert evaluate(job["toolAST"], ctx) == "save"
    assert evaluate(job["argsAST"], ctx) == {"amount": 42, "nested": [42]}


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
def test_resolves_function_calls_and_preserves_each_scope(kind):
    result, job = tool(
        kind,
        'tool = "save"\nargs = {total: total, rows: @Each(items, item, item + extra)}\n'
        "total = @Sum(items)\nitems = [1,2]\nitem = 100\nextra = 10",
    )
    assert result["meta"]["errors"] == []
    assert evaluate(job["argsAST"], ctx) == {"total": 3, "rows": [11, 12]}


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
def test_unknown_function_in_referenced_value_under_owning_statement(kind):
    result, job = tool(kind, 'tool = "save"\nargs = {amount: amount}\namount = @Missing(42)')
    assert len(result["meta"]["errors"]) == 1
    assert result["meta"]["errors"][0]["code"] == "unknown-function"
    assert result["meta"]["errors"][0]["statementId"] == "amount"
    assert evaluate(job["argsAST"], ctx) == {"amount": None}


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
def test_cycles_and_unresolved_references_terminate_with_null(kind):
    result, job = tool(kind, 'tool = "save"\nargs = {cycle:a, missing: absent}\na = b\nb = a')
    assert "a" in result["meta"]["unresolved"]
    assert "absent" in result["meta"]["unresolved"]
    assert evaluate(job["argsAST"], ctx) == {"cycle": None, "missing": None}


@pytest.mark.parametrize("kind", ["Query", "Mutation"])
def test_preserves_query_and_mutation_result_references(kind):
    _, job = tool(
        kind, 'tool = "save"\nargs = {q: q.value, m: m.value}\nq = Query("load")\nm = Mutation("save")'
    )
    assert evaluate(job["argsAST"], ctx) == {"q": 7, "m": 7}


def test_collects_state_deps_through_aliases_and_resolves_defaults_and_refresh():
    result = parse(
        'root = Title("Healthy")\n$n=2\nq = Query("save", args, defaults, refresh)\n'
        "args={value:alias}\nalias=$n*2\ndefaults={saved:false}\nrefresh=5000",
        schema,
    )
    q = result["queryStatements"][0]
    assert q["deps"] == ["$n"]
    assert evaluate(q["argsAST"], ctx) == {"value": 6}
    assert evaluate(q["defaultsAST"], ctx) == {"saved": False}
    assert evaluate(q["refreshAST"], ctx) == 5000
