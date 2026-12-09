"""Component libraries. Port of lang-core src/library.ts (Zod replaced by schema.py dicts)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from .functions import DefinedAction, DefinedFunction
from .parser.builtins import ACTION_DEFS, is_builtin, is_reserved_call
from .parser.prompt import generate_prompt
from .schema import INNER_KEY, SCHEMA_ID_KEY, Schema, object_, to_json_schema
from .signature import assert_v4_schema, schema_signature, tag_prompt_name


@dataclass(slots=True)
class DefinedComponent:
    """A fully defined component; `component` is stored opaquely for the framework adapter."""

    name: str
    props: Schema
    description: str
    component: Any = None
    ref: Schema = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.ref:
            self.ref = self.props


def define_component(
    *, name: str, description: str, props: Schema, component: Any = None
) -> DefinedComponent:
    """Define a component; tags its schema so prompt signatures resolve the name anywhere."""
    assert_v4_schema(props, name)
    tag_prompt_name(props, name)
    return DefinedComponent(name=name, props=props, description=description, component=component, ref=props)


@dataclass(slots=True)
class LibraryDefinition:
    components: list[DefinedComponent]
    component_groups: list[dict[str, Any]] | None = None
    functions: list[DefinedFunction] = field(default_factory=list)
    actions: list[DefinedAction] = field(default_factory=list)
    root: str | None = None
    id: str | None = None


def _build_component_specs(components: dict[str, DefinedComponent]) -> dict[str, Any]:
    return {
        name: {"signature": schema_signature(name, defn.props), "description": defn.description}
        for name, defn in components.items()
    }


def _build_call_specs(calls: dict[str, Any]) -> dict[str, Any] | None:
    if not calls:
        return None
    return {
        name: {
            "signature": schema_signature(name, defn.params, getattr(defn, "returns", None)),
            "description": defn.description,
        }
        for name, defn in calls.items()
    }


class Library:
    """A component library: prompt signatures, JSON schema, and extension."""

    def __init__(self, definition: LibraryDefinition) -> None:
        self._definition = definition
        self.components: dict[str, DefinedComponent] = {}
        self.functions: dict[str, DefinedFunction] = {}
        self.actions: dict[str, DefinedAction] = {}
        self.component_groups = definition.component_groups
        self.root = definition.root
        self.id = definition.id
        self.library_id = str(uuid.uuid4())
        # id(schema dict) -> its $defs name, for this library only.
        self._registry: dict[int, str] = {}

        for comp in definition.components:
            self._registry[id(comp.props)] = comp.name
            self.components[comp.name] = comp

        # Action slots are $refs like component slots; a component of the same name wins.
        for name, schema in ACTION_DEFS.items():
            if name not in self.components:
                self._registry[id(schema)] = name

        if definition.root and definition.root not in self.components:
            available = ", ".join(self.components)
            raise ValueError(
                f'[createLibrary] Root component "{definition.root}" was not found in components. '
                f"Available components: {available}"
            )

        names = set(self.components)

        def claim(kind: str, name: str) -> None:
            if is_builtin(name) or is_reserved_call(name) or name in names:
                raise ValueError(
                    f'[createLibrary] {kind} "{name}" collides with a built-in, component, function, '
                    "or action of the same name. Rename it."
                )
            names.add(name)

        for fn in definition.functions:
            claim("Function", fn.name)
            self.functions[fn.name] = fn
        for action in definition.actions:
            claim("Action", action.name)
            self.actions[action.name] = action
            self._registry[id(action.ref)] = action.name

    def _call_specs(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        functions = _build_call_specs(self.functions)
        if functions is not None:
            out["functions"] = functions
        actions = _build_call_specs(self.actions)
        if actions is not None:
            out["actions"] = actions
        return out

    def prompt(self, options: dict[str, Any] | None = None) -> str:
        spec: dict[str, Any] = {
            "root": self.root,
            "components": _build_component_specs(self.components),
            "componentGroups": self.component_groups,
            **self._call_specs(),
            **(options or {}),
        }
        return generate_prompt(spec)

    def to_spec(self) -> dict[str, Any]:
        spec: dict[str, Any] = {
            "root": self.root,
            "components": _build_component_specs(self.components),
            "componentGroups": self.component_groups,
            **self._call_specs(),
            "schema": self.to_json_schema(),
        }
        if self.id is not None:
            spec["id"] = self.id
        return spec

    def to_json_schema(self) -> dict[str, Any]:
        return self._build_json_schema()

    def extend(self, extension: dict[str, Any]) -> Library:
        from .extend import extend_definition

        return Library(extend_definition(self._definition, extension))

    # ─── JSON schema building ────────────────────────────────────────────────

    def _schema_name(self, d: Schema, taken: set[str], owners: dict[str, int]) -> str | None:
        name = self._registry.get(id(d))
        if name is not None:
            return name
        tagged = d.get(SCHEMA_ID_KEY)
        if isinstance(tagged, str) and tagged not in taken:
            if tagged not in owners:
                owners[tagged] = id(d)
            if owners[tagged] == id(d):
                return tagged
        return None

    def _serialize_with_defs(self, root: Schema) -> tuple[Schema, dict[str, Schema]]:
        """Serialize a schema tree, hoisting named schemas into $defs as $refs (zod's rule)."""
        taken = set(self.components) | set(ACTION_DEFS) | set(self.actions)
        owners: dict[str, int] = {}
        defs: dict[str, Schema] = {}
        in_progress: dict[int, str] = {}
        counter = 0

        def name_of(d: Schema) -> str | None:
            return self._schema_name(d, taken, owners)

        # Untagged cycles get a __schemaN def, as zod's z.lazy handling does.
        cyclic: set[int] = set()

        def find_cycles(v: Any, stack: frozenset[int]) -> None:
            if isinstance(v, dict):
                if name_of(v) is not None:
                    return
                if id(v) in stack:
                    cyclic.add(id(v))
                    return
                for key, val in v.items():
                    if not key.startswith("$openui"):
                        find_cycles(val, stack | {id(v)})
            elif isinstance(v, list):
                for item in v:
                    find_cycles(item, stack)

        find_cycles(root, frozenset())
        cyclic_names: dict[int, str] = {}
        for d_id in cyclic:
            cyclic_names[d_id] = f"__schema{counter}"
            counter += 1

        def full_name(d: Schema) -> str | None:
            return name_of(d) or cyclic_names.get(id(d))

        def body(d: Schema) -> Schema:
            out: Schema = {}
            for key, val in d.items():
                if key.startswith("$openui"):
                    continue
                out[key] = walk(val)
            return out

        def walk(v: Any) -> Any:
            if isinstance(v, dict):
                # An optional wrapper is transparent: serialize (and hoist) its inner schema.
                v = v.get(INNER_KEY, v)
                nm = full_name(v)
                if nm is not None:
                    if nm not in defs and id(v) not in in_progress:
                        in_progress[id(v)] = nm
                        defs[nm] = body(v)
                        del in_progress[id(v)]
                    return {"$ref": f"#/$defs/{nm}"}
                return body(v)
            if isinstance(v, list):
                return [walk(item) for item in v]
            return v

        return body(root), defs

    def _call_json_schema(self, schema: Schema) -> Schema:
        body, _defs = self._serialize_with_defs(schema)
        return body

    def _call_schemas(self, calls: dict[str, Any]) -> dict[str, Any] | None:
        if not calls:
            return None
        out: dict[str, Any] = {}
        for name, defn in calls.items():
            entry: dict[str, Any] = {
                "description": defn.description,
                "params": self._call_json_schema(defn.params),
            }
            returns = getattr(defn, "returns", None)
            if returns is not None:
                entry["returns"] = self._call_json_schema(returns)
            out[name] = entry
        return out

    def _build_json_schema(self) -> dict[str, Any]:
        combined = object_({name: comp.props for name, comp in self.components.items()})
        root_body, defs = self._serialize_with_defs(combined)
        # Component descriptions live on defineComponent, not on the schema: merge them in.
        for name, comp in self.components.items():
            defn = defs.get(name)
            if defn is not None and comp.description:
                defn["description"] = comp.description
        schema: dict[str, Any] = {"$schema": "https://json-schema.org/draft/2020-12/schema", **root_body}
        if defs:
            schema["$defs"] = defs
        functions = self._call_schemas(self.functions)
        if functions is not None:
            schema["functions"] = functions
        actions = self._call_schemas(self.actions)
        if actions is not None:
            schema["actions"] = actions
        return schema


def create_library(
    *,
    components: list[DefinedComponent],
    component_groups: list[dict[str, Any]] | None = None,
    functions: list[DefinedFunction] | None = None,
    actions: list[DefinedAction] | None = None,
    root: str | None = None,
    id: str | None = None,
) -> Library:
    """Create a component library from defined components, functions and actions."""
    return Library(
        LibraryDefinition(
            components=components,
            component_groups=component_groups,
            functions=functions or [],
            actions=actions or [],
            root=root,
            id=id,
        )
    )


# to_json_schema (the private-key stripper) is part of the public schema surface.
__all__ = [
    "DefinedComponent",
    "Library",
    "LibraryDefinition",
    "create_library",
    "define_component",
    "to_json_schema",
]
