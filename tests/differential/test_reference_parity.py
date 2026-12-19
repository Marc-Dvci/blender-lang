"""Differential test: openui_lang against the reference implementation, frame by frame.

Every program in ``corpus.json`` (the conformance fixtures, every program in OpenUI's docs and
spec, the default library's prompt examples) is run through both implementations:

- whole, as one batch parse;
- streamed in random chunks, comparing the parse after **every** chunk (what a renderer draws
  while the answer arrives) and at the end;
- cut at random points, as a model cut off mid-answer.

Each result is reduced to the canonical summary of spec/fixtures/1.0/README.md (evaluated tree,
errors, unresolved names, orphans, incomplete flag, state, and the program's data sources), once with
the conformance test library and once with OpenUI's default component library. The reference side runs
``tools/reference/canon.mjs`` on ``@openuidev/lang-core`` 1.3.1 with Node.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from openui_lang._js import UNDEFINED, is_nullish, js_string, json_parse, json_stringify
from openui_lang.library import Library, LibraryDefinition, define_component
from openui_lang.parser.data_sources import data_sources
from openui_lang.parser.parser import create_parser, create_streaming_parser
from openui_lang.runtime.evaluate_tree import EvalContext, evaluate_root
from openui_lang.runtime.evaluator import EvaluationContext, RuntimeFunction, evaluate
from openui_lang.runtime.mcp import McpToolError, extract_tool_result
from openui_lang.runtime.store import create_store
from openui_lang.schema import any_, mark_reactive, object_

pytestmark = pytest.mark.differential

ROOT = Path(__file__).resolve().parents[2]
CORPUS = json.loads((Path(__file__).parent / "corpus.json").read_text(encoding="utf-8"))
LIBRARIES = {
    "fixtures": ROOT / "tests" / "fixtures" / "openui-1.0" / "library.json",
    "default": ROOT / "extension" / "blender_lang" / "data" / "openui-library.spec.json",
}
SEED = 20261209
CHUNKINGS = 2  # random chunkings per program
CUTS = 3  # random cut points per program


# ─── cases ──────────────────────────────────────────────────────────────────


def build_cases() -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    cases: list[dict[str, Any]] = []
    for index, entry in enumerate(CORPUS):
        program = entry["program"]
        cases.append({"id": f"{index}:whole", "program": program})
        for n in range(CHUNKINGS):
            frames, at = [], 0
            while at < len(program):
                size = rng.randint(1, 24)
                frames.append(program[at : at + size])
                at += size
            cases.append({"id": f"{index}:frames{n}", "frames": frames})
        for n in range(CUTS):
            cut = rng.randint(1, max(1, len(program) - 1))
            cases.append({"id": f"{index}:cut{n}", "program": program[:cut]})
    return cases


# ─── the Python side, summarised exactly like canon.mjs ─────────────────────


def make_library(spec: dict[str, Any]) -> Library:
    schema = spec["schema"]

    class SpecLibrary(Library):
        def to_json_schema(self) -> dict[str, Any]:
            return schema

    components = []
    for name, comp in spec["components"].items():
        signature = comp["signature"]
        props = {}
        for key in schema["$defs"].get(name, {}).get("properties") or {}:
            s = any_()
            if f"{key}: $binding<" in signature or f"{key}?: $binding<" in signature:
                mark_reactive(s)
            props[key] = s
        components.append(
            define_component(name=name, description=comp["description"], props=object_(props), component=None)
        )
    return SpecLibrary(LibraryDefinition(components=components, root=spec.get("root")))


class Canonical:
    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.schema = spec["schema"]
        self.library = make_library(spec)
        self.functions = {
            name: RuntimeFunction(
                params=f["params"],
                fn=lambda args: js_string("" if is_nullish(args.get("text")) else args["text"]).upper(),
                returns=f.get("returns"),
            )
            for name, f in (self.schema.get("functions") or {}).items()
            if name == "Upper"
        }
        self.action_params = {
            name: list((a["params"].get("properties") or {}).keys())
            for name, a in (self.schema.get("actions") or {}).items()
        }

    def _action(self, s: dict[str, Any], ev: Any) -> dict[str, Any]:
        t = s["type"]
        if t == "continue_conversation":
            context = s.get("context")
            return {
                "action": "ToAssistant",
                "args": [s["message"]] if is_nullish(context) else [s["message"], context],
            }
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
        keys = self.action_params.get(s["name"], list(params))
        return {"action": s["name"], "args": [self._summarize(params.get(k), ev) for k in keys]}

    def _summarize(self, v: Any, ev: Any) -> Any:
        if is_nullish(v) or not isinstance(v, dict | list):
            return None if is_nullish(v) else v
        if isinstance(v, list):
            return [self._summarize(x, ev) for x in v]
        if v.get("type") == "element":
            props = {k: self._summarize(pv, ev) for k, pv in v["props"].items()}
            return {"type": v["typeName"], "props": {k: s for k, s in props.items() if s is not None}}
        if isinstance(v.get("steps"), list):
            return {"actions": [self._action(s, ev) for s in v["steps"]]}
        if v.get("__reactive") == "assign":
            return {"$binding": v["target"]}
        return {k: self._summarize(pv, ev) for k, pv in v.items()}

    def __call__(self, result: Any) -> dict[str, Any]:
        store = create_store()
        store.initialize(result.get("stateDeclarations") or {}, {})

        def get_state(name: str) -> Any:
            value = store.get(name)
            return None if is_nullish(value) else value

        def resolve_ref(name: str) -> Any:
            query = next((s for s in result["queryStatements"] if s["statementId"] == name), None)
            if query is not None:
                return evaluate(query["defaultsAST"], ctx) if query.get("defaultsAST") is not None else None
            if any(m["statementId"] == name for m in result["mutationStatements"]):
                return {"status": "idle", "data": None, "error": None}
            return None

        ctx = EvaluationContext(
            get_state=get_state,
            resolve_ref=resolve_ref,
            functions=self.functions,
            actions=self.schema.get("actions"),
        )
        runtime_errors: list[dict[str, Any]] = []
        tree = evaluate_root(
            result, EvalContext(ctx=ctx, library=self.library, store=store, errors=runtime_errors)
        )
        errors = [
            {
                "code": e["code"],
                "statementId": None if is_nullish(e.get("statementId", UNDEFINED)) else e["statementId"],
            }
            for e in [*result["meta"]["errors"], *runtime_errors]
        ]
        return {
            "root": _json(self._summarize(tree, lambda ast: evaluate(ast, ctx))),
            "errors": errors,
            "unresolved": sorted(set(result["meta"]["unresolved"])),
            "orphans": sorted(set(result["meta"]["orphaned"])),
            "incomplete": result["meta"]["incomplete"],
            "state": _json(result.get("stateDeclarations") or {}),
            "sources": _json(data_sources(result)),
        }

    def run(self, case: dict[str, Any]) -> dict[str, Any]:
        try:
            if "frames" in case:
                parser = create_streaming_parser(self.schema, self.spec["root"])
                frames = [self(parser.push(chunk, False)) for chunk in case["frames"]]
                return {"frames": frames, "final": self(parser.get_result(True))}
            return self(create_parser(self.schema, self.spec["root"]).parse(case["program"]))
        except Exception as error:  # noqa: BLE001 - a crash is a result to compare
            return {"crash": f"{type(error).__name__}: {error}"}


def _json(value: Any) -> Any:
    text = json_stringify(value)
    return None if text is None else json_parse(text)


def strict_equal(a: Any, b: Any) -> bool:
    """Deep equality where booleans are not numbers (JS semantics) and 1 equals 1.0."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and a == b


def same_result(py: dict[str, Any], ref: dict[str, Any]) -> bool:
    if "crash" in py or "crash" in ref:
        return py.get("crash") is not None and ref.get("crash") is not None
    key = lambda e: (e["code"], e["statementId"] or "")  # noqa: E731
    return (
        strict_equal(py["root"], ref["root"])
        and sorted(py["errors"], key=key) == sorted(ref["errors"], key=key)
        and py["unresolved"] == ref["unresolved"]
        and py["orphans"] == ref["orphans"]
        and py["incomplete"] == ref["incomplete"]
        and strict_equal(py["state"], ref["state"])
        and strict_equal(py["sources"], ref["sources"])
    )


# ─── the test ───────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def cases() -> list[dict[str, Any]]:
    return build_cases()


@pytest.mark.parametrize("library_name", sorted(LIBRARIES))
def test_matches_reference_frame_by_frame(
    library_name: str, cases: list[dict[str, Any]], tmp_path: Path
) -> None:
    node = shutil.which("node")
    if node is None or not (ROOT / "tools" / "reference" / "node_modules").exists():
        pytest.skip("needs Node and `npm install` in tools/reference")
    spec_path = LIBRARIES[library_name]
    cases_path, out_path = tmp_path / "cases.json", tmp_path / "reference.json"
    cases_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    subprocess.run(
        [
            node,
            str(ROOT / "tools" / "reference" / "canon.mjs"),
            str(spec_path),
            str(cases_path),
            str(out_path),
        ],
        check=True,
        capture_output=True,
    )
    reference = json.loads(out_path.read_text(encoding="utf-8"))
    canonical = Canonical(json.loads(spec_path.read_text(encoding="utf-8")))

    mismatches, frames = [], 0
    for case in cases:
        ours, theirs = canonical.run(case), reference[case["id"]]
        if "frames" in case and "frames" in ours and "frames" in theirs:
            frames += len(case["frames"]) + 1
            pairs = [*zip(ours["frames"], theirs["frames"], strict=True), (ours["final"], theirs["final"])]
            bad = [i for i, (a, b) in enumerate(pairs) if not same_result(a, b)]
            if bad:
                mismatches.append(f"{case['id']} frames {bad[:5]}")
        else:
            frames += 1
            if not same_result(ours, theirs):
                mismatches.append(
                    f"{case['id']}: ours {json.dumps(ours)[:300]} | reference {json.dumps(theirs)[:300]}"
                )

    report = ROOT / "tests" / "differential" / f"report-{library_name}.json"
    report.write_text(
        json.dumps(
            {"programs": len(CORPUS), "cases": len(cases), "frames": frames, "mismatches": len(mismatches)},
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    assert not mismatches, f"{len(mismatches)} of {len(cases)} cases differ:\n" + "\n".join(mismatches[:20])


# ─── MCP tool results ───────────────────────────────────────────────────────

TOOL_RESULTS: list[dict[str, Any]] = [
    {"structuredContent": {"rows": [1, 2]}},
    {"structuredContent": {"rows": []}, "content": [{"type": "text", "text": "ignored"}]},
    {"structuredContent": None, "content": [{"type": "text", "text": '{"a": 1}'}]},
    {"structuredContent": 0},
    {"structuredContent": False},
    {"structuredContent": ""},
    {"content": [{"type": "text", "text": "[1, 2"}, {"type": "text", "text": ", 3]"}]},
    {"content": [{"type": "text", "text": "plain words"}]},
    {"content": [{"type": "image", "data": "..."}, {"type": "text", "text": "42"}]},
    {"content": [{"type": "text"}]},
    {"content": [{"type": "text", "text": None}, {"type": "text", "text": "1"}]},
    {"content": [{"type": "text", "text": 0}]},
    {"content": [{"type": "text", "text": False}, {"type": "text", "text": "x"}]},
    {"content": [{"type": "text", "text": "NaN"}]},
    {"content": [{"type": "text", "text": " 7 "}]},
    {"content": [{"type": "text", "text": "1e400"}]},
    {"content": [{"type": "text", "text": '"\\ud800"'}]},
    {"content": []},
    {},
    {
        "isError": True,
        "content": [{"type": "text", "text": "quota spent"}, {"type": "text", "text": "retry"}],
    },
    {"isError": True, "content": [{"type": "image"}]},
    {"isError": True},
    {"isError": True, "content": [{"type": "text"}, {"type": "text", "text": "second"}]},
    {"isError": [], "content": [{"type": "text", "text": "an empty list is true"}]},
    {"isError": {}, "content": [{"type": "text", "text": "so is an object"}]},
    {"isError": 0, "content": [{"type": "text", "text": "5"}]},
    {"isError": "", "structuredContent": {"ok": True}},
    {"isError": "yes", "content": [{"type": "text", "text": "a string is true"}]},
]


def test_tool_results_match_reference(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None or not (ROOT / "tools" / "reference" / "node_modules").exists():
        pytest.skip("needs Node and `npm install` in tools/reference")
    rng = random.Random(SEED)
    pieces = [
        '{"a":',
        " 1}",
        "[",
        "]",
        '"x"',
        "true",
        "null",
        "1.5e3",
        " ",
        "oops",
        ",",
        "-0",
        "{}",
        "\\u00e9",
    ]
    results = TOOL_RESULTS + [
        {"content": [{"type": "text", "text": "".join(rng.choices(pieces, k=rng.randint(1, 5)))}]}
        for _ in range(400)
    ]
    path = tmp_path / "results.json"
    path.write_text(json.dumps(results), encoding="utf-8")
    done = subprocess.run(
        [node, str(ROOT / "tools" / "reference" / "tool_results.mjs"), str(path)],
        check=True,
        capture_output=True,
    )
    reference = json.loads(done.stdout.decode("utf-8"))
    mismatches = []
    for result, theirs in zip(results, reference, strict=True):
        try:
            ours: dict[str, Any] = {"value": _json(extract_tool_result(result))}
        except McpToolError as error:
            ours = {"error": str(error)}
        if not strict_equal(ours, theirs):
            mismatches.append(f"{json.dumps(result)[:100]}: ours {ours} | reference {theirs}")
    assert not mismatches, "\n".join(mismatches)


# ─── built-in functions ─────────────────────────────────────────────────────

SCALARS: list[Any] = [0, 1, 2, 3, -1, 2.5, -0.5, 0.1, 10, 100, 1.005, 12.345]
SCALARS += [
    "10",
    " 3 ",
    "9",
    "abc",
    "",
    "0x1F",
    "2.5",
    "b",
    "B",
    "a",
    "é",
    "Z",
    "_x",
    ".y",
    "Cube.001",
    "Cube_low",
]
SCALARS += [True, False, None]
FIELDS = ["n", "s", "o.v", "o", "", "missing", "o.v.w"]
OPERATORS = ["==", "!=", ">", "<", ">=", "<=", "contains", "~", None]


def literal(value: Any) -> str:
    """A value written in OpenUI Lang."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return js_string(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(literal(v) for v in value) + "]"
    return "{" + ", ".join(f"{k}: {literal(v)}" for k, v in value.items()) + "}"


def builtin_programs() -> list[dict[str, Any]]:
    """Programs whose state defaults call every built-in function on mixed data; the parser evaluates
    each default once with the built-ins (spec section 3.1), and the summary compares the results."""
    rng = random.Random(SEED + 1)

    def scalar() -> Any:
        return rng.choice(SCALARS)

    def row() -> dict[str, Any]:
        out: dict[str, Any] = {"n": scalar(), "s": scalar()}
        if rng.random() < 0.7:
            out["o"] = {"v": scalar()} if rng.random() < 0.8 else scalar()
        return out

    def opt(values: list[Any]) -> str:
        value = rng.choice(values)
        return "" if value is None and rng.random() < 0.5 else f", {literal(value)}"

    calls = [
        lambda: f"@Count({rng.choice(['$d', '$v', '[]', '3', '$d.n'])})",
        lambda: f"@{rng.choice(['First', 'Last'])}({rng.choice(['$d', '$v', '[]', '$d.s', 'null'])})",
        lambda: (
            f"@{rng.choice(['Sum', 'Avg', 'Min', 'Max'])}({rng.choice(['$v', '$d.n', '$d.o.v', '[]', '5'])})"
        ),
        lambda: f"@Filter($d, {literal(rng.choice(FIELDS))}{opt(OPERATORS)}, {literal(scalar())})",
        lambda: f'@Filter($v, "", {literal(rng.choice(OPERATORS))}, {literal(scalar())})',
        lambda: (
            f"@Sort({rng.choice(['$d', '$v', '$d.s'])}, {literal(rng.choice(FIELDS))}{opt(['asc', 'desc', 'x', None])})"
        ),
        lambda: (
            f"@Round({rng.choice(['$v', '$d.n', literal(scalar())])}{opt([0, 1, 2, -1, '2', None, 2.5])})"
        ),
        lambda: f"@{rng.choice(['Abs', 'Floor', 'Ceil'])}({rng.choice(['$v', '$d.n', literal(scalar())])})",
        lambda: (
            f"@Count(@Filter($d, {literal(rng.choice(FIELDS))}, {literal(rng.choice(OPERATORS))}, {literal(scalar())}))"
        ),
        lambda: f'@Sum(@Sort($d, "n"{opt(["desc", None])}).n)',
        lambda: f"@First(@Sort($d, {literal(rng.choice(FIELDS))})).s",
        # @Each (spec section 3.5, which has no fixture): a non-array, shadowing, nesting.
        lambda: (
            f'@Each({rng.choice(["$d", "$v", "[]", "3", "null"])}, "x", {rng.choice(["x", "x.n", "x.o.v"])})'
        ),
        lambda: f'@Each($d, "x", @Sum([x.n, {rng.choice(["x.o.v", "1", "y"])}]))',
        lambda: f'@Each({rng.choice(["$v", "$d"])}, "x", @Each($d, "{rng.choice(["x", "z"])}", x.s))',
        lambda: f'@Count(@Each($d, r, @Filter($v, "", {literal(rng.choice(OPERATORS))}, r.n)))',
    ]
    programs = []
    for index in range(300):
        lines = [
            f"$d = {literal([row() for _ in range(rng.randint(0, 6))])}",
            f"$v = {literal([scalar() for _ in range(rng.randint(0, 6))])}",
        ]
        lines += [f"$r{i} = {rng.choice(calls)()}" for i in range(8)]
        lines += ["y = 4", "x = 5", "root = Stack([])"]  # `x` is shadowed inside the loops
        programs.append({"id": f"builtins:{index}", "program": "\n".join(lines) + "\n"})
    return programs


def test_builtins_match_reference(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None or not (ROOT / "tools" / "reference" / "node_modules").exists():
        pytest.skip("needs Node and `npm install` in tools/reference")
    spec_path = LIBRARIES["fixtures"]
    programs = builtin_programs()
    cases_path, out_path = tmp_path / "cases.json", tmp_path / "reference.json"
    cases_path.write_text(json.dumps(programs, ensure_ascii=False), encoding="utf-8")
    subprocess.run(
        [
            node,
            str(ROOT / "tools" / "reference" / "canon.mjs"),
            str(spec_path),
            str(cases_path),
            str(out_path),
        ],
        check=True,
        capture_output=True,
    )
    reference = json.loads(out_path.read_text(encoding="utf-8"))
    canonical = Canonical(json.loads(spec_path.read_text(encoding="utf-8")))
    mismatches, calls = [], 0
    for case in programs:
        ours, theirs = canonical.run(case), reference[case["id"]]
        calls += sum(1 for key in theirs.get("state", {}) if key.startswith("$r"))
        if not same_result(ours, theirs):
            names = [
                k
                for k in theirs.get("state", {})
                if not strict_equal(ours.get("state", {}).get(k), theirs["state"][k])
            ]
            mismatches.append(
                f"{case['id']} {names}: ours {[ours.get('state', {}).get(k) for k in names]} | reference {[theirs['state'][k] for k in names]}"
            )
    report = ROOT / "tests" / "differential" / "report-builtins.json"
    report.write_text(
        json.dumps({"programs": len(programs), "calls": calls, "mismatches": len(mismatches)}, indent=1)
        + "\n",
        encoding="utf-8",
    )
    assert not mismatches, "\n".join(mismatches[:20])
