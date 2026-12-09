"""library.extend: additions, overrides and removals. Port of lang-core src/extend.ts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NoReturn

from .library import DefinedComponent, LibraryDefinition
from .schema import SCHEMA_ID_KEY, Schema

# Schema keys whose values are themselves schemas (or shapes of schemas).
_SCHEMA_LIST_KEYS = ("anyOf", "oneOf", "allOf")
_SCHEMA_VALUE_KEYS = (
    "items",
    "additionalProperties",
    "propertyNames",
    "not",
    "contains",
    "if",
    "then",
    "else",
    "unevaluatedItems",
    "unevaluatedProperties",
)


def _fail(message: str) -> NoReturn:
    raise ValueError(f"[extend] {message}")


def _is_schema(value: Any) -> bool:
    return isinstance(value, dict) and (
        "type" in value
        or "anyOf" in value
        or "oneOf" in value
        or "allOf" in value
        or "$ref" in value
        or "properties" in value
        or "items" in value
        or "enum" in value
        or "const" in value
        or any(k.startswith("$openui") for k in value)
    )


def _clone_schema(s: Schema, patch: dict[str, Any]) -> Schema:
    """Copy a schema with a patch, keeping prompt tags and the reactive mark, not the $defs name."""
    out = {**s, **patch}
    out.pop(SCHEMA_ID_KEY, None)
    return out


def _walk_children(
    schema: Schema, visit: Callable[[Any], Any], skip: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """Apply visit to every child schema of a schema dict; other values pass through."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in skip:
            out[key] = value
        elif key == "properties" and isinstance(value, dict):
            out[key] = {k: visit(v) for k, v in value.items()}
        elif key in _SCHEMA_LIST_KEYS and isinstance(value, list):
            out[key] = [visit(v) for v in value]
        elif key in _SCHEMA_VALUE_KEYS and _is_schema(value):
            out[key] = visit(value)
        else:
            out[key] = value
    return out


def extend_definition(base: LibraryDefinition, ext: dict[str, Any]) -> LibraryDefinition:
    """Derive a library definition from a base plus additions, overrides and removals."""
    changes = _apply_component_verbs(base, ext.get("components") or {})
    slots = _find_content_slots(changes)
    placements = _place_in_slots(changes, slots)
    functions_ext = (ext.get("functions") or {}).get("add") or []
    actions_ext = (ext.get("actions") or {}).get("add") or []
    return LibraryDefinition(
        components=_rebuild_components(changes, placements),
        component_groups=_without_removed(base.component_groups, changes["removed"]),
        functions=[*base.functions, *functions_ext],
        actions=[*base.actions, *actions_ext],
        root=base.root,
        id=None,  # a derived library does not inherit the base's public id
    )


def _apply_component_verbs(base: LibraryDefinition, verbs: dict[str, Any]) -> dict[str, Any]:
    by_name: dict[str, DefinedComponent] = {c.name: c for c in base.components}
    name_of: dict[int, str] = {id(c.props): c.name for c in base.components}
    slot_requests: dict[str, list[str]] = {}
    touched: set[str] = set()

    def put(comp: DefinedComponent) -> None:
        by_name[comp.name] = comp
        name_of[id(comp.props)] = comp.name
        touched.add(comp.name)

    for entry in verbs.get("add") or []:
        if isinstance(entry, dict) and "component" in entry:
            component, slots = entry["component"], entry.get("slots")
        else:
            component, slots = entry, None
        name = component.name
        if name in by_name:
            _fail(f'Component "{name}" already exists. Use override.')
        if slots is not None and len(slots) == 0:
            _fail(f'"slots" for "{name}" is empty. Omit it to only list it.')
        put(component)
        if slots is not None:
            slot_requests[name] = slots

    overridden: set[str] = set()
    for comp in verbs.get("override") or []:
        if comp.name not in by_name:
            _fail(f'Cannot override "{comp.name}": not in the library. Use add.')
        if comp.name in overridden:
            _fail(f'Component "{comp.name}" is overridden twice.')
        overridden.add(comp.name)
        put(comp)

    removed = set(verbs.get("remove") or [])
    for name in removed:
        if name in touched:
            _fail(f'Cannot remove "{name}": it is added or overridden in the same call.')
        if name not in by_name:
            _fail(f'Cannot remove "{name}": not in the library.')
        del by_name[name]
        if name == base.root:
            _fail(f'Cannot remove "{name}": it is the library root.')

    return {"byName": by_name, "nameOf": name_of, "slotRequests": slot_requests, "removed": removed}


def _slot_union(schema: Any, name_of: dict[int, str]) -> Schema | None:
    """A content slot holds a union of components, maybe optional or in an array."""
    if not isinstance(schema, dict):
        return None
    if schema.get("type") == "array":
        return _slot_union(schema.get("items"), name_of)
    options = schema.get("anyOf")
    if isinstance(options, list) and any(id(o) in name_of for o in options):
        return schema
    return None


def _find_content_slots(changes: dict[str, Any]) -> list[str]:
    slots: list[str] = []
    for comp in changes["byName"].values():
        for prop, schema in (comp.props.get("properties") or {}).items():
            if _slot_union(schema, changes["nameOf"]) is not None:
                slots.append(f"{comp.name}.{prop}")
    return slots


def _place_in_slots(changes: dict[str, Any], slots: list[str]) -> dict[str, list[str]]:
    placements: dict[str, list[str]] = {}
    for name, requested in changes["slotRequests"].items():
        for slot in requested:
            path = _resolve_slot(slot, name, slots, changes["byName"])
            placed = placements.setdefault(path, [])
            if name not in placed:
                placed.append(name)
    return placements


def _resolve_slot(slot: str, name: str, slots: list[str], by_name: dict[str, Any]) -> str:
    if slot in slots:
        return slot
    parent = slot.split(".")[0]
    candidates = [s for s in slots if s.startswith(f"{parent}.")]
    if "." not in slot and len(candidates) == 1:
        return candidates[0]
    what = f'Slot "{slot}" for "{name}"'
    if parent not in by_name:
        _fail(f'{what}: "{parent}" is not in the library.')
    if not candidates:
        _fail(
            f'{what}: "{parent}" has no content slot. A content slot is a prop whose type is a union '
            "of components, or an optional or array of such a union; a single component type "
            "(z.array(A.ref), A.ref.optional()) is not one. Declare the prop as a union, such as "
            "z.array(z.union([A.ref, B.ref]))."
        )
    return _fail(f"{what} must be one content slot. Candidates: {', '.join(candidates)}.")


def _nested_components(schema: Any, name_of: dict[int, str], found: set[int], seen: set[int]) -> None:
    if not isinstance(schema, dict):
        return
    if id(schema) in name_of:
        found.add(id(schema))
        return
    if id(schema) in seen:
        return
    seen.add(id(schema))
    _walk_children(schema, lambda child: _nested_components(child, name_of, found, seen))


def _find_rebuilt(changes: dict[str, Any], placements: dict[str, list[str]]) -> set[str]:
    by_name: dict[str, DefinedComponent] = changes["byName"]
    name_of: dict[int, str] = changes["nameOf"]
    removed: set[str] = changes["removed"]

    nested: dict[str, set[int]] = {}
    for name, comp in by_name.items():
        found: set[int] = set()
        for schema in (comp.props.get("properties") or {}).values():
            _nested_components(schema, name_of, found, set())
        nested[name] = found

    def stale(s_id: int) -> bool:
        name = name_of[s_id]
        if name in removed:
            return True
        comp = by_name.get(name)
        return comp is not None and id(comp.props) != s_id

    slotted = {path.split(".")[0] for path in placements}
    rebuilt = {n for n in by_name if n in slotted}
    for name, found in nested.items():
        if any(stale(s) for s in found):
            rebuilt.add(name)
    grew = True
    while grew:
        grew = False
        for name, found in nested.items():
            if name in rebuilt:
                continue
            if any(name_of.get(s) in rebuilt for s in found):
                rebuilt.add(name)
                grew = True
    return rebuilt


def _same_field(nxt: Any, old: Any) -> bool:
    if nxt is old:
        return True
    if isinstance(nxt, list) and isinstance(old, list):
        return len(nxt) == len(old) and all(a is b for a, b in zip(nxt, old, strict=False))
    if isinstance(nxt, dict) and isinstance(old, dict) and not _is_schema(nxt):
        return list(nxt.keys()) == list(old.keys()) and all(nxt[k] is old[k] for k in nxt)
    return False


def _rebuild_components(changes: dict[str, Any], placements: dict[str, list[str]]) -> list[DefinedComponent]:
    by_name: dict[str, DefinedComponent] = changes["byName"]
    name_of: dict[int, str] = changes["nameOf"]
    removed: set[str] = changes["removed"]

    final: dict[str, DefinedComponent] = dict(by_name)
    shapes: dict[str, dict[str, Any]] = {}
    for name in _find_rebuilt(changes, placements):
        comp = by_name[name]
        shape: dict[str, Any] = {}
        props = _clone_schema(comp.props, {"properties": shape})
        final[name] = DefinedComponent(
            name=comp.name, props=props, description=comp.description, component=comp.component, ref=props
        )
        shapes[name] = shape

    def final_props(name: str) -> Schema:
        return final[name].props

    def rebind(schema: Any, slot: dict[str, Any], memo: dict[int, Any]) -> Any:
        if not isinstance(schema, dict):
            return schema
        name = name_of.get(id(schema))
        if name is not None:
            if name in removed:
                _fail(f'Cannot remove "{name}": it is the only type allowed in {slot["path"]}.')
            return final_props(name)
        if id(schema) in memo:
            return memo[id(schema)]
        memo[id(schema)] = schema  # cycle guard

        def walk(child: Any) -> Any:
            return rebind(child, slot, memo)

        options = schema.get("anyOf")
        holds_components = isinstance(options, list) and any(id(o) in name_of for o in options)
        patch: dict[str, Any] = {}
        # A component union's members are rebound below (kept/added), not walked here.
        walked = _walk_children(schema, walk, frozenset({"anyOf"}) if holds_components else frozenset())
        for key, value in walked.items():
            if holds_components and key == "anyOf":
                continue
            if not _same_field(value, schema[key]):
                patch[key] = value
        if holds_components and isinstance(options, list):
            kept = [walk(o) for o in options if name_of.get(id(o), "") not in removed]
            added = (
                [a for a in slot["added"] if not any(a is k for k in kept)] if schema is slot["union"] else []
            )
            if not kept and not added:
                first = name_of.get(id(options[0]))
                _fail(f'Cannot remove "{first}": it is the only type allowed in {slot["path"]}.')
            nxt = [*kept, *added]
            if not _same_field(nxt, options):
                patch["anyOf"] = nxt
        out = _clone_schema(schema, patch) if patch else schema
        memo[id(schema)] = out
        return out

    for name, shape in shapes.items():
        for prop, schema in (by_name[name].props.get("properties") or {}).items():
            path = f"{name}.{prop}"
            added = [final_props(n) for n in placements.get(path, [])]
            shape[prop] = rebind(
                schema,
                {"path": path, "union": _slot_union(schema, name_of), "added": added},
                {},
            )
    return list(final.values())


def _without_removed(groups: list[dict[str, Any]] | None, removed: set[str]) -> list[dict[str, Any]] | None:
    if groups is None:
        return None
    out = []
    for g in groups:
        components = [n for n in g["components"] if n not in removed]
        if components:
            out.append({**g, "components": components})
    return out
