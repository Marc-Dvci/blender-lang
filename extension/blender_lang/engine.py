"""The one module that talks to ``openui_lang``: library, prompt, runtime, state and actions.

Everything Blender-specific stays outside this file, and everything about the language stays in
``openui_lang`` (a Python port of OpenUI's lang-core that passes the official conformance suite).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from functools import cache
from typing import TYPE_CHECKING, Any

from openui_lang.functions import define_action
from openui_lang.library import Library, LibraryDefinition, define_component
from openui_lang.parser.merge import merge_statements
from openui_lang.parser.parser import Parser, create_parser
from openui_lang.parser.prompt import generate_system_prompt
from openui_lang.runtime.renderer.headless import HeadlessInputs, create_headless_renderer
from openui_lang.runtime.renderer.types import RendererCallbacks
from openui_lang.runtime.state_field import resolve_state_field
from openui_lang.schema import any_, mark_reactive, object_
from openui_lang.utils.validation import parse_structured_rules
from openui_lang.utils.validation import validate as validate_value

from . import loop
from .library import blender as blender_group
from .library import library_spec, load_data

if TYPE_CHECKING:
    from .session import Answer


# ─── library ────────────────────────────────────────────────────────────────


class _SpecLibrary(Library):
    """A library whose parse schema is the merged LibrarySpec's, as OpenUI's own tests build it."""

    def __init__(self, definition: LibraryDefinition, schema: dict[str, Any]) -> None:
        super().__init__(definition)
        self._schema = schema

    def to_json_schema(self) -> dict[str, Any]:
        return self._schema


@cache
def library() -> Library:
    """The runtime library: each component's prop order, with bindable props marked reactive."""
    spec = library_spec()
    defs = spec["schema"]["$defs"]
    components = []
    for name, info in spec["components"].items():
        props = {}
        for key in defs.get(name, {}).get("properties") or {}:
            prop = any_()
            if f"{key}: $binding<" in info["signature"] or f"{key}?: $binding<" in info["signature"]:
                mark_reactive(prop)
            props[key] = prop
        components.append(
            define_component(name=name, description=info["description"], props=object_(props), component=None)
        )
    actions = [
        define_action(
            name=name,
            description=a["description"],
            params=object_({k: any_() for k in a["params"]["properties"]}),
        )
        for name, a in blender_group.ACTIONS.items()
    ]
    return _SpecLibrary(
        LibraryDefinition(components=components, actions=actions, root=spec["root"]), spec["schema"]
    )


@cache
def system_prompt(edit_mode: bool = False) -> str:
    from .scene import tools

    options = load_data("openui-prompt-options.json")
    return str(
        generate_system_prompt(
            {
                "library": library_spec(),
                "promptOptions": {
                    "preamble": blender_group.PREAMBLE,
                    "examples": [*options.get("examples", []), *blender_group.EXAMPLES],
                    "toolExamples": blender_group.TOOL_EXAMPLES,
                    "additionalRules": [*options.get("additionalRules", []), *blender_group.RULES],
                    "tools": tools.TOOL_SPECS,
                    "editMode": edit_mode,
                },
            }
        )
    )


# ─── runtime ────────────────────────────────────────────────────────────────


def is_element(value: Any) -> bool:
    return isinstance(value, dict) and value.get("type") == "element"


class Runtime:
    """One answer's OpenUI runtime (the headless driver the port exports for native renderers)."""

    def __init__(self, answer: Answer, on_change: Callable[[], None]) -> None:
        from . import session
        from .scene import tools

        self.answer = answer
        self.errors: list[dict[str, Any]] = []
        self.tools = tools.provider()

        def on_action(event: Any) -> None:
            session.SESSION.on_action(answer, dict(event))

        def on_error(errors: Any) -> None:
            self.errors = [dict(e) for e in errors or []]

        self.driver = create_headless_renderer(
            RendererCallbacks(on_action=on_action, on_error=on_error), loop=loop.get_loop()
        )
        self.on_change = on_change
        self._unsubscribe: Callable[[], None] | None = None

    def update(self, program: str, streaming: bool) -> tuple[Any, Any]:
        inputs = HeadlessInputs(
            response=program, is_streaming=streaming, library=library(), tool_provider=self.tools
        )
        tree = self.driver.update(inputs)
        if self._unsubscribe is None:
            # Store and query changes (a field edit, an @Set, a query result) mean a new frame.
            self._unsubscribe = self.driver.runtime.subscribe(self.on_change)
        return tree, self.driver.view()

    def unmount(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
        self.driver.unmount()


def new_runtime(answer: Answer, on_change: Callable[[], None]) -> Runtime:
    return Runtime(answer, on_change)


def render(runtime: Runtime, program: str, streaming: bool) -> tuple[Any, Any]:
    return runtime.update(program, streaming)


def root(tree: Any) -> Any:
    return None if tree is None else getattr(tree, "root", None)


def statement_count(tree: Any) -> int:
    root_node = root(tree)
    if root_node is None:
        return 0
    seen: set[str] = set()

    def walk(value: Any) -> None:
        if is_element(value):
            if value.get("statementId"):
                seen.add(value["statementId"])
            for prop in (value.get("props") or {}).values():
                walk(prop)
        elif isinstance(value, list | tuple):
            for item in value:
                walk(item)

    walk(root_node)
    return len(seen)


def errors(runtime: Runtime) -> list[dict[str, Any]]:
    return runtime.errors


def dispose(answer: Answer) -> None:
    runtime = getattr(answer, "_runtime", None)
    if runtime is not None:
        runtime.unmount()


def merge(base: str, patch: str) -> str:
    return str(merge_statements(base, patch))


def problems(answer: Answer) -> list[dict[str, Any]]:
    """Everything wrong with a finished answer, as OpenUI-style error objects.

    OpenUI's own parse and runtime errors, plus what only Blender can check: a bound path that
    does not resolve, a material or object that does not exist, an operator answers may not run.
    The session sends these back to the model in edit mode, and the fix merges into the answer.
    """
    import bpy

    from .render.components.blender import OPERATORS
    from .scene import paths

    runtime = getattr(answer, "_runtime", None)
    # The parser's errors come from the final text itself; the runtime's arrive through a callback
    # that can fire after the stream has ended, so both are read and duplicates dropped.
    reported = [*_parser().parse(answer.program)["meta"]["errors"]]
    reported += errors(runtime) if runtime is not None else []
    found: list[dict[str, Any]] = []
    for e in reported:
        entry = {"code": e.get("code"), "statementId": e.get("statementId"), "message": e.get("message", "")}
        if entry not in found:
            found.append(entry)

    def check(node: dict[str, Any]) -> str | None:
        props = node.get("props") or {}
        kind = node.get("typeName")
        if kind in {"Prop", "ColorWheel"}:
            try:
                paths.resolve(str(props.get("path") or ""))
            except paths.PathError as error:
                return f"path {props.get('path')!r}: {error}"
        if kind in {"MaterialPreview", "MaterialInputs"} and props.get("material"):
            if props["material"] not in bpy.data.materials:
                return f"there is no material {props['material']!r}"
        if kind == "SceneObject" and props.get("name") not in bpy.data.objects:
            return f"there is no object {props.get('name')!r}"
        if kind == "OperatorButton" and props.get("op") not in OPERATORS:
            return f"operator {props.get('op')!r} is not one of the allowed operators"
        return None

    def walk(value: Any) -> None:
        if is_element(value):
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

    walk(root(answer.tree))
    found.extend(tool_problems(answer.program))
    found.extend(state_problems(answer.program))
    return found


@cache
def _parser() -> Parser:
    spec = library_spec()
    return create_parser(spec["schema"], spec["root"])


def tool_problems(program: str) -> list[dict[str, Any]]:
    """Queries and mutations that name a tool the scene does not have, or a property it cannot set.

    A misnamed tool fails only when its query runs or its button is pressed; checked here, it goes
    back to the model with the rest of the answer's problems before anyone presses anything.
    """
    from .scene import paths, tools

    known = tools.provider()
    parsed = _parser().parse(program)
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
            if name not in known:
                message = f"{kind} tool {name!r} does not exist; the tools are {', '.join(sorted(known))}"
            elif name == "set_property":
                args = dict((statement.get("argsAST") or {}).get("entries") or [])
                path = args.get("path") or {}
                if path.get("k") == "Str":
                    try:
                        paths.resolve(path["v"])
                    except paths.PathError as error:
                        message = f"set_property path {path['v']!r}: {error}"
            if message:
                found.append(
                    {"code": "blender-tool", "statementId": statement["statementId"], "message": message}
                )
    return found


_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_INDEXED = re.compile(r"(\$[A-Za-z_]\w*)\s*\[")


def state_problems(program: str) -> list[dict[str, Any]]:
    """State read as a list (``$frames[0]``) but declared as one value (``$frames = 120``).

    A slider, a check-box group or a multi-select stores a list, so ``$frames[0]`` reads the slider
    once it has moved; before that it reads ``120[0]``, which is null, and a label shows "null".
    """
    declared = _parser().parse(program)["stateDeclarations"]
    found = []
    for name in dict.fromkeys(_INDEXED.findall(_STRING.sub('""', program))):
        value = declared.get(name)
        if isinstance(value, bool | int | float | str):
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


# ─── state ──────────────────────────────────────────────────────────────────


class StateField:
    """A form field or a ``$binding``, read fresh on every access (Blender reads right after a write)."""

    def __init__(
        self, answer: Answer, form: str | None, name: str, binding: Any, component_type: str | None = None
    ):
        self.answer, self.form, self.name, self.binding, self.component_type = (
            answer,
            form,
            name,
            binding,
            component_type,
        )

    def _resolve(self) -> Any:
        view = self.answer.view
        if view is None:
            return None
        return resolve_state_field(
            self.name,
            self.binding,
            view.store,
            view.evaluation_context,
            lambda field: view.get_field_value(self.form, field),
            lambda field, value: view.set_field_value(self.form, self.component_type, field, value, True),
        )

    @property
    def value(self) -> Any:
        field = self._resolve()
        return None if field is None else field.value

    def set(self, value: Any) -> None:
        field = self._resolve()
        if field is not None:
            field.set_value(value)
            self.answer.mark_dirty()


class LocalState:
    """A StateField over plain getters (parts of a field, UI-only values)."""

    def __init__(self, name: str, get: Callable[[], Any], set: Callable[[Any], None]) -> None:
        self.name = name
        self._get, self._set = get, set

    @property
    def value(self) -> Any:
        return self._get()

    def set(self, value: Any) -> None:
        self._set(value)


def state_field(
    answer: Answer, form: str | None, name: str, binding: Any, component_type: str | None = None
) -> StateField:
    return StateField(answer, form, name, binding, component_type)


def apply_default(answer: Answer, form: str | None, name: str, component_type: str, default: Any) -> None:
    view = answer.view
    if view is None or default is None:
        return
    view.apply_default(
        {
            "formName": form,
            "componentType": component_type,
            "name": name,
            "existingValue": view.get_field_value(form, name),
            "defaultValue": default,
        }
    )


def validate(value: Any, rules: Any) -> str | None:
    message = validate_value(value, parse_structured_rules(rules))
    return None if message is None else str(message)


def needs_validation(action: Any) -> bool:
    """As OpenUI's Button: validate before ToAssistant, mutations and custom actions."""
    steps = action.get("steps") if isinstance(action, dict) else None
    if not isinstance(steps, list):
        return True
    return any(
        s.get("type") in {"continue_conversation", "custom_action"}
        or (s.get("type") == "run" and s.get("refType") == "mutation")
        for s in steps
        if isinstance(s, dict)
    )


def trigger(view: Any, label: str, form: str | None, action: Any) -> None:
    """Run an action plan to completion now (inside the operator that owns the undo step)."""
    event_loop = loop.get_loop()
    coroutine = view.trigger_action(label, form, action)
    if asyncio.iscoroutine(coroutine):
        event_loop.run_until_complete(coroutine)
