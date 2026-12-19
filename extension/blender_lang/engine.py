"""The adapter between the panel and ``openui_lang``: library, prompt, runtime, state and actions.

What only Blender can check about an answer lives in ``checks``, and everything about the language stays in
``openui_lang`` (a Python port of OpenUI's lang-core that passes the official conformance suite).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from functools import cache
from typing import TYPE_CHECKING, Any

from openui_lang.functions import define_action
from openui_lang.library import Library, LibraryDefinition, define_component
from openui_lang.parser.merge import merge_statements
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
    return from_spec(library_spec(), blender_group.ACTIONS)


def from_spec(spec: dict[str, Any], action_specs: dict[str, Any]) -> Library:
    """Bind the host to a LibrarySpec, including the smaller conformance library."""
    defs = spec["schema"]["$defs"]
    components = []
    for name, info in spec["components"].items():
        props = {}
        for key in defs.get(name, {}).get("properties") or {}:
            prop = any_()
            if re.search(rf"(?<![\w$]){re.escape(key)}\??: \$binding<", info["signature"]):
                mark_reactive(prop)
            props[key] = prop
        components.append(
            define_component(name=name, description=info["description"], props=object_(props), component=None)
        )
    actions = [
        define_action(
            name=name,
            description=a.get("description", ""),
            params=object_({k: any_() for k in a["params"]["properties"]}),
        )
        for name, a in action_specs.items()
    ]
    return _SpecLibrary(
        LibraryDefinition(components=components, actions=actions, root=spec["root"]), spec["schema"]
    )


@cache
def system_prompt(edit_mode: bool = False, makers: bool = False) -> str:
    """The prompt for a new answer or an edit. ``makers`` adds the tools that make things outside Blender."""
    from .scene import tools

    options = load_data("openui-prompt-options.json")
    return str(
        generate_system_prompt(
            {
                "library": library_spec(),
                "promptOptions": {
                    "preamble": blender_group.PREAMBLE,
                    "examples": [*options.get("examples", []), *blender_group.EXAMPLES],
                    "toolExamples": [
                        *blender_group.TOOL_EXAMPLES,
                        *(blender_group.MAKER_EXAMPLES if makers else []),
                    ],
                    "additionalRules": [
                        *options.get("additionalRules", []),
                        *blender_group.RULES,
                        *(blender_group.MAKER_RULES if makers else []),
                    ],
                    "tools": [*tools.TOOL_SPECS, *(tools.MAKER_SPECS if makers else [])],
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
        self.tools = tools.SceneTools(answer)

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


# The form components that register a validator, with the name forms.py gives a field that has none.
FIELD_DEFAULT_NAMES: dict[str, str] = {
    "Input": "input",
    "TextArea": "input",
    "Select": "select",
    "DatePicker": "date",
    "Slider": "slider",
    "CheckBoxGroup": "group",
    "SwitchGroup": "group",
    "RadioGroup": "radio",
    "Chips": "choice",
    "OptionCards": "choice",
}


def field_names(tree: Any) -> set[tuple[str | None, str]]:
    """The (form, name) of every form field in the tree that declares rules, drawn or not.

    A collapsed panel keeps its fields in the tree, so their rules stay. A field an edit removed, or whose rules an
    edit removed, is not in the set.
    """
    names: set[tuple[str | None, str]] = set()

    def walk(value: Any, form: str | None) -> None:
        if isinstance(value, list | tuple):
            for item in value:
                walk(item, form)
            return
        if not is_element(value):
            return
        props = value.get("props") or {}
        kind = value.get("typeName")
        if kind == "Form":
            form = str(props.get("name") or "form")
        elif kind in FIELD_DEFAULT_NAMES and props.get("rules"):
            names.add((form, str(props.get("name") or FIELD_DEFAULT_NAMES[kind])))
        for prop in props.values():
            walk(prop, form)

    walk(root(tree), None)
    return names


def errors(runtime: Runtime) -> list[dict[str, Any]]:
    return runtime.errors


def dispose(answer: Answer) -> None:
    runtime = getattr(answer, "_runtime", None)
    if runtime is not None:
        runtime.unmount()


def merge(base: str, patch: str) -> str:
    return str(merge_statements(base, patch))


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


def slider_value_to_validate(value: Any, rules: Any) -> Any:
    """The number of a slider's value that its rules check, as OpenUI's ``Slider`` (react-ui 0.20.4).

    Rules are written for one number, so each number of the value is checked and the first that fails is
    reported; with none failing, the first number stands for the value. ``[3, 12]`` with ``max: 10`` fails
    on 12, and ``numeric`` accepts any slider that has a value.
    """
    if not isinstance(value, list):
        return None
    return next((v for v in value if validate(v, rules) is not None), value[0] if value else None)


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


def trigger(
    view: Any, label: str, form: str | None, action: Any, outside: Callable[[], bool] = lambda: False
) -> None:
    """Run an action plan now, inside the operator that owns the undo step.

    ``outside`` tells when the plan waits for something made outside Blender. That takes a minute, so the rest of the
    plan goes on in the loop's next steps and Blender stays responsive.
    """
    event_loop = loop.get_loop()
    coroutine = view.trigger_action(label, form, action)
    if not asyncio.iscoroutine(coroutine):
        return
    if event_loop.is_running():
        # Called from inside a loop callback: the plan finishes on the loop's next steps instead.
        event_loop.create_task(coroutine)
        return
    task = event_loop.create_task(coroutine)
    while not task.done() and not outside():
        event_loop.run_until_complete(asyncio.wait({task}, timeout=0.01))
    if task.done():
        task.result()
