"""Port of lang-core src/__tests__/conformance.test.ts — the spec/fixtures/1.0 program cases."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import Any

import pytest
from conftest import (
    FIXTURES,
    deep_same,
    fixture_dirs,
    js_roundtrip,
    load_spec,
    make_fixture_library,
)

from openui_lang._js import UNDEFINED, is_nullish, js_string
from openui_lang.parser.merge import merge_statements
from openui_lang.parser.parser import create_parser, create_streaming_parser
from openui_lang.parser.serialize import json_to_openui
from openui_lang.parser.types import ParseResult
from openui_lang.runtime.evaluate_tree import EvalContext, evaluate_root
from openui_lang.runtime.evaluator import EvaluationContext, RuntimeFunction, evaluate
from openui_lang.runtime.store import create_store
from openui_lang.utils.validation import parse_structured_rules, validate

spec = load_spec()
schema = spec["schema"]

# Implementations of library.json's functions, which a client supplies.
FUNCTIONS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "Upper": lambda args: js_string("" if is_nullish(args.get("text")) else args["text"]).upper(),
}

library = make_fixture_library(spec)
functions = {
    name: RuntimeFunction(params=f["params"], fn=FUNCTIONS[name], returns=f.get("returns"))
    for name, f in (schema.get("functions") or {}).items()
}
action_params = {
    name: list((a["params"].get("properties") or {}).keys())
    for name, a in (schema.get("actions") or {}).items()
}


def summarize_action(s: dict[str, Any], ev: Callable[[Any], Any]) -> dict[str, Any]:
    t = s["type"]
    if t == "continue_conversation":
        args = [s["message"]] if is_nullish(s.get("context")) else [s["message"], s["context"]]
        return {"action": "ToAssistant", "args": args}
    if t == "open_url":
        return {"action": "OpenUrl", "args": [s["url"]]}
    if t == "set":
        value = ev(s["valueAST"])
        return {"action": "Set", "args": [s["target"], None if is_nullish(value) else value]}
    if t == "reset":
        return {"action": "Reset", "args": s["targets"]}
    if t == "run":
        return {"action": "Run", "args": [s["statementId"]]}
    params = s.get("params") or {}
    keys = action_params.get(s["name"], list(params.keys()))
    return {"action": s["name"], "args": [summarize(params.get(k), ev) for k in keys]}


def summarize(v: Any, ev: Callable[[Any], Any]) -> Any:
    if is_nullish(v) or not isinstance(v, (dict, list)):
        return None if is_nullish(v) else v
    if isinstance(v, list):
        return [summarize(x, ev) for x in v]
    if v.get("type") == "element":
        props = {k: summarize(pv, ev) for k, pv in v["props"].items()}
        return {"type": v["typeName"], "props": {k: s for k, s in props.items() if s is not None}}
    if isinstance(v.get("steps"), list):
        return {"actions": [summarize_action(s, ev) for s in v["steps"]]}
    if v.get("__reactive") == "assign":
        return {"$binding": v["target"]}
    return {k: summarize(pv, ev) for k, pv in v.items()}


def evaluate_result(result: ParseResult) -> dict[str, Any]:
    """The canonical result at stream end, plus the evaluated tree for the roundtrip check."""
    store = create_store()
    store.initialize(result.get("stateDeclarations") or {}, {})

    def get_state(name: str) -> Any:
        v = store.get(name)
        return None if is_nullish(v) else v

    def resolve_ref(name: str) -> Any:
        q = next((s for s in result["queryStatements"] if s["statementId"] == name), None)
        if q is not None:
            return evaluate(q["defaultsAST"], ctx) if q["defaultsAST"] is not None else None
        if any(m["statementId"] == name for m in result["mutationStatements"]):
            return {"status": "idle", "data": None, "error": None}
        return None

    # At stream end no fetch has returned: a query reads its defaults, a mutation is idle.
    ctx = EvaluationContext(
        get_state=get_state, resolve_ref=resolve_ref, functions=functions, actions=schema.get("actions")
    )
    runtime_errors: list[dict[str, Any]] = []
    tree = evaluate_root(result, EvalContext(ctx=ctx, library=library, store=store, errors=runtime_errors))
    error_objects = []
    for e in result["meta"]["errors"]:
        obj = {"source": "parser", **e}
        if not e.get("path"):
            obj.pop("path", None)
        error_objects.append(obj)
    error_objects.extend(runtime_errors)
    return {
        "tree": tree,
        "root": summarize(tree, lambda ast: evaluate(ast, ctx)),
        "errors": [
            {
                "code": e["code"],
                **({"statementId": e["statementId"]} if e.get("statementId") is not None else {}),
            }
            for e in error_objects
        ],
        "errorObjects": error_objects,
        "unresolved": result["meta"]["unresolved"],
        "orphans": result["meta"]["orphaned"],
        "incomplete": result["meta"]["incomplete"],
        "state": js_roundtrip(result.get("stateDeclarations") or {}),
    }


def claims(expected: list[dict[str, Any]], actual: list[dict[str, Any]]) -> bool:
    """Each expected entry claims its own actual entry agreeing on the keys it lists."""
    pool = list(actual)
    for e in sorted(expected, key=lambda x: -len(x)):
        found = -1
        for i, a in enumerate(pool):
            match = True
            for k, v in e.items():
                av = a.get(k, UNDEFINED)
                if not deep_same(v, None if is_nullish(av) else av):
                    match = False
                    break
            if match:
                found = i
                break
        if found == -1:
            return False
        pool.pop(found)
    return True


def _as_set(xs: Any) -> Any:
    return sorted(set(xs)) if isinstance(xs, list) else xs


def _same_list(w: Any, g: Any) -> bool:
    return deep_same(w, g)


COMPARE: dict[str, Callable[[Any, Any], bool]] = {
    "root": deep_same,
    "errors": lambda w, g: len(w) == len(g) and claims(w, g),
    "unresolved": lambda w, g: deep_same(_as_set(w), _as_set(g)),
    "orphans": lambda w, g: deep_same(_as_set(w), _as_set(g)),
    "incomplete": deep_same,
    "state": deep_same,
    "statements": deep_same,
    "errorObjects": claims,
}
OPTIONAL = ["state", "statements", "errorObjects"]


def check(
    cid: str, expected: dict[str, Any], result: ParseResult, statements: list[str] | None = None
) -> list[str]:
    actual = {**evaluate_result(result), "statements": statements}
    diffs = []
    for k, ok in COMPARE.items():
        if (k in expected or k not in OPTIONAL) and not ok(expected.get(k), actual.get(k)):
            diffs.append(
                f"{k}: expected {json.dumps(expected.get(k))}, got {json.dumps(actual.get(k), default=str)}"
            )
    if "-roundtrip-" in cid and actual["tree"] is not None:
        text = json_to_openui(actual["tree"], library)
        again = evaluate_result(parse(text))["root"]
        if not deep_same(again, expected.get("root")):
            diffs.append(f"roundtrip: {json.dumps(text)} parses to {json.dumps(again)}")
    return diffs


def parse(text: str) -> ParseResult:
    return create_parser(schema, spec["root"]).parse(text)


def run_program(cid: str, files: dict[str, str]) -> list[str]:
    expected = json.loads(files["expected.json"])

    if "chunks.json" in files:
        chunks = json.loads(files["chunks.json"])
        parser = create_streaming_parser(schema, spec["root"])
        for i, chunk in enumerate(chunks):
            parser.push(chunk, i == len(chunks) - 1)
        return [
            *(f"streamed {d}" for d in check(cid, expected, parser.get_result(True))),
            *(f"batch {d}" for d in check(cid, expected, parse("".join(chunks)))),
        ]

    if "patch.oui" not in files:
        return check(cid, expected, parse(files["input.oui"]))
    merged = merge_statements(files["input.oui"], files["patch.oui"])
    statements = [
        m.group(1) for line in merged.split("\n") if (m := re.match(r"^(\$?[A-Za-z0-9_]+)\s*=(?!=)", line))
    ]
    return check(cid, expected, parse(merged), statements)


def run_validation(files: dict[str, str]) -> list[str]:
    cases = json.loads(files["validation.json"])["cases"]
    diffs = []
    for i, case in enumerate(cases):
        error = validate(case["value"], parse_structured_rules(case["rules"]))
        if (error is None) == case["valid"]:
            continue
        diffs.append(
            f"case {i} {json.dumps(case['rules'])} {json.dumps(case['value'])}: got {json.dumps(error)}"
        )
    return diffs


def _cases() -> list[str]:
    return [f"{area}/{name}" for area in fixture_dirs() for name in fixture_dirs(area)]


RESULTS: dict[str, dict[str, Any]] = {}


@pytest.fixture(scope="session", autouse=True)
def _conformance_report() -> Any:
    yield
    report = os.environ.get("OPENUI_CONFORMANCE_REPORT")
    if report:
        with open(report, "w", encoding="utf-8") as f:
            f.write(json.dumps(RESULTS, indent=2) + "\n")


@pytest.mark.parametrize("cid", _cases())
def test_conformance(cid: str) -> None:
    folder = FIXTURES / cid
    files = {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir() if p.is_file()}
    diffs = run_validation(files) if "validation.json" in files else run_program(cid, files)
    RESULTS[cid] = {"status": "fail", "diffs": diffs} if diffs else {"status": "pass"}
    assert not diffs, cid + "\n  " + "\n  ".join(diffs)
