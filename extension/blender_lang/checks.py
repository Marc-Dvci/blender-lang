"""What is wrong with a finished answer, as OpenUI-style error objects the session sends back in edit mode.

OpenUI's own parse and runtime errors, plus what only Blender can check: a bound path that does not resolve
(or reaches a file path), a material or object that does not exist, an operator answers may not run, a scene
tool that does not exist, and state read as a list but declared as one value. The answer is parsed once.
"""

from __future__ import annotations

import json
from functools import cache, lru_cache
from typing import TYPE_CHECKING, Any

import bpy

from openui_lang.parser.lexer import tokenize
from openui_lang.parser.parser import Parser, _preprocess, create_parser
from openui_lang.parser.tokens import T

from . import engine
from .library import library_spec

if TYPE_CHECKING:
    from .session import Answer

Problem = dict[str, Any]


@cache
def _parser() -> Parser:
    spec = library_spec()
    return create_parser(spec["schema"], spec["root"])


# The names Blender gives what a tool adds when the answer does not choose one.
_DEFAULT_NAMES = {
    "add_modifier": lambda kind: kind.title(),
    "add_light": lambda kind: f"{(kind or 'AREA').title()} Light",
    "make_turntable": lambda _kind: "Turntable Camera",
    "set_material": lambda _kind: "Blender Lang material",
    "make_object": lambda _kind: "New object",
}


@lru_cache(maxsize=16)
def created_names(program: str) -> frozenset[str]:
    """What the buttons of an answer add to the scene: modifiers, lights, a camera, a material, a made object.

    A control may be bound to one of these before its button is pressed. It waits; it is not a mistake.
    """
    names = set()
    for statement in _parser().parse(program)["mutationStatements"]:
        tool = (statement.get("toolAST") or {}).get("v")
        if tool not in _DEFAULT_NAMES:
            continue
        args = dict((statement.get("argsAST") or {}).get("entries") or [])
        text = {key: node.get("v") for key, node in args.items() if node.get("k") == "Str"}
        names.add(text.get("name") or _DEFAULT_NAMES[tool](text.get("type") or ""))
    return frozenset(names)


def problems(answer: Answer) -> list[Problem]:
    """Everything wrong with a finished answer; an empty list when it needs no repair."""
    from .render.components.blender import OPERATORS
    from .scene import paths

    parsed = _parser().parse(answer.program)
    runtime = getattr(answer, "_runtime", None)
    # The parser's errors come from the final text itself; the runtime's arrive through a callback
    # that can fire after the stream has ended, so both are read and duplicates dropped.
    reported = [*parsed["meta"]["errors"], *(engine.errors(runtime) if runtime is not None else [])]
    found: list[Problem] = []
    for e in reported:
        entry = {"code": e.get("code"), "statementId": e.get("statementId"), "message": e.get("message", "")}
        if entry not in found:
            found.append(entry)

    added = created_names(answer.program)

    def check(node: dict[str, Any]) -> str | None:
        props = node.get("props") or {}
        kind = node.get("typeName")
        if kind in {"Prop", "ColorWheel"}:
            try:
                paths.resolve(str(props.get("path") or ""))
            except paths.PathError as error:
                return None if error.missing in added else f"path {props.get('path')!r}: {error}"
        if kind in {"MaterialPreview", "MaterialInputs"} and props.get("material"):
            if props["material"] not in bpy.data.materials and props["material"] not in added:
                return f"there is no material {props['material']!r}"
        if kind == "SceneObject" and props.get("name") not in {*bpy.data.objects.keys(), *added}:
            return f"there is no object {props.get('name')!r}"
        if kind == "OperatorButton" and props.get("op") not in OPERATORS:
            return f"operator {props.get('op')!r} is not one of the allowed operators"
        return None

    def walk(value: Any) -> None:
        if engine.is_element(value):
            message = check(value)
            if message:
                found.append(
                    {"code": "blender-binding", "statementId": value.get("statementId"), "message": message}
                )
            for prop in (value.get("props") or {}).values():
                walk(prop)
        elif isinstance(value, list | tuple):
            for item in value:
                walk(item)

    walk(engine.root(answer.tree))
    found.extend(_tool_problems(parsed))
    found.extend(_data_as_widgets(parsed))
    found.extend(_state_problems(answer.program, parsed))
    return found


def _data_as_widgets(parsed: dict[str, Any]) -> list[Problem]:
    """Queries and mutations listed among the children of a Stack or a Card, where only components belong."""
    found: list[Problem] = []

    def walk(node: Any) -> None:
        if not engine.is_element(node):
            return
        for prop in (node.get("props") or {}).values():
            for item in prop if isinstance(prop, list) else [prop]:
                if isinstance(prop, list) and isinstance(item, dict) and item.get("k") == "RuntimeRef":
                    kind = "Query" if item.get("refType") == "query" else "Mutation"
                    found.append(
                        {
                            "code": "data-as-widget",
                            "statementId": node.get("statementId"),
                            "message": f"{item.get('n')} is a {kind}, not a component. Take it out of this list; "
                            "components read its values by name.",
                        }
                    )
                walk(item)

    walk(parsed.get("root"))
    return found


def tool_problems(program: str) -> list[Problem]:
    """Queries and mutations that name a tool the scene does not have, or a property it cannot set.

    A misnamed tool fails only when its query runs or its button is pressed; checked here, it goes back to
    the model with the rest of the answer's problems before anyone presses anything.
    """
    return _tool_problems(_parser().parse(program))


def _tool_problems(parsed: dict[str, Any]) -> list[Problem]:
    from .scene import paths, tools

    reads, changes = tools.names()
    found = []
    for kind, statements in (
        ("query", parsed["queryStatements"]),
        ("mutation", parsed["mutationStatements"]),
    ):
        for statement in statements:
            tool = statement.get("toolAST") or {}
            if tool.get("k") != "Str":
                continue
            name = tool.get("v")
            message = None
            if name not in reads | changes:
                message = (
                    f"{kind} tool {name!r} does not exist; the tools are {', '.join(sorted(reads | changes))}"
                )
            elif (kind == "query") != (name in reads):
                message = f"Use {'Mutation' if kind == 'query' else 'Query'} for {name!r}"
            elif name == "set_property":
                args = dict((statement.get("argsAST") or {}).get("entries") or [])
                path = args.get("path") or {}
                if path.get("k") == "Str":
                    try:
                        paths.resolve(path["v"])
                    except paths.PathError as error:
                        message = f"set_property path {path['v']!r}: {error}"
            elif name == "make_object":
                args = dict((statement.get("argsAST") or {}).get("entries") or [])
                beside = (args.get("next_to") or {}).get("v")
                if isinstance(beside, str) and beside and beside not in bpy.context.scene.objects:
                    there = ", ".join(sorted(o.name for o in bpy.context.scene.objects if o.type == "MESH"))
                    message = (
                        f"make_object next_to: there is no {beside!r} in this scene; it has {there}. "
                        "Make what the user asked for, not what an example shows."
                    )
            if message:
                found.append(
                    {"code": "blender-tool", "statementId": statement["statementId"], "message": message}
                )
    return found


def state_problems(program: str) -> list[Problem]:
    """State read as a list (``$frames[0]``) but declared as a number (``$frames = 120``).

    A slider stores a list, so ``$frames[0]`` reads the slider once it has moved; before that it reads
    ``120[0]``, which is null, and a label shows "null". Read from the language's own tokens, so text in a
    string or a comment is never mistaken for code.
    """
    return _state_problems(program, _parser().parse(program))


def _state_problems(program: str, parsed: dict[str, Any]) -> list[Problem]:
    declared = parsed["stateDeclarations"]
    # The same text the parser reads: fences and comments removed first, so a comment is never read as code.
    tokens = tokenize(_preprocess(program))
    indexed = dict.fromkeys(
        str(tok.v)
        for tok, after in zip(tokens, tokens[1:], strict=False)
        if tok.t == T.StateVar and after.t == T.LBrack
    )
    found = []
    mutations = {s["statementId"] for s in parsed["mutationStatements"]}
    for i, tok in enumerate(tokens[:-2]):
        dot, member = tokens[i + 1 : i + 3]
        if (
            tok.t == T.Ident
            and tok.v in mutations
            and dot.t == T.Dot
            and member.t == T.Ident
            and member.v not in {"status", "data", "error"}
            and (i == 0 or tokens[i - 1].t != T.Dot)
        ):
            found.append(
                {
                    "code": "mutation-result",
                    "statementId": tok.v,
                    "message": f"Read {tok.v}.{member.v} as {tok.v}.data.{member.v}",
                }
            )
    for name in indexed:
        value = declared.get(name)
        if isinstance(value, int | float) and not isinstance(value, bool):
            shown = json.dumps(value)
            found.append(
                {
                    "code": "state-shape",
                    "statementId": name,
                    "message": f"{name} is read as a list ({name}[0]) but declared as {shown}; "
                    f"a slider stores a list, so declare it as [{shown}]",
                }
            )
    return found
