"""Resolves the property paths that bind an answer's controls to real Blender data.

A model writes a path such as ``material.node_tree.nodes['Principled BSDF'].inputs['Roughness']
.default_value``. The path starts at one of a few named roots (the active object, its material, the
scene...) and the rest is resolved by Blender's own RNA path resolver. Nothing is evaluated as
Python, and only RNA properties can be reached, so a binding can do exactly what the same field in
Blender's own UI could do.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import bpy

from .nodes import principled_node

# "objects['Cube']" or 'objects["Cube"]' at the start of a path.
_COLLECTION_ROOT = re.compile(r"""^(\w+)\[(['"])(.+?)\2\]""")
# The last segment: ".identifier" or "[index]".
_LAST_ATTR = re.compile(r"^(.*)\.(\w+)$")
_LAST_INDEX = re.compile(r"^(.*)\[(\d+)\]$")


def _active_object(context: bpy.types.Context) -> Any:
    return context.view_layer.objects.active if context.view_layer else None


def _active_material(context: bpy.types.Context) -> Any:
    obj = _active_object(context)
    return obj.active_material if obj is not None else None


ROOTS: dict[str, Callable[[bpy.types.Context], Any]] = {
    "object": _active_object,
    "material": _active_material,
    "scene": lambda c: c.scene,
    "render": lambda c: c.scene.render,
    "world": lambda c: c.scene.world,
    "camera": lambda c: c.scene.camera,
    "view_settings": lambda c: c.scene.view_settings,
}

COLLECTIONS: dict[str, Callable[[], Any]] = {
    "objects": lambda: bpy.data.objects,
    "materials": lambda: bpy.data.materials,
    "lights": lambda: bpy.data.lights,
    "cameras": lambda: bpy.data.cameras,
    "meshes": lambda: bpy.data.meshes,
    "worlds": lambda: bpy.data.worlds,
    "node_groups": lambda: bpy.data.node_groups,
}


class PathError(ValueError):
    """The path does not lead to a property this extension may draw.

    ``missing`` names the first item on the way that the scene does not have, such as a modifier a button of the
    same answer is about to add.
    """

    def __init__(self, message: str, missing: str | None = None) -> None:
        super().__init__(message)
        self.missing = missing


@dataclass(slots=True)
class Binding:
    """Where a control reads and writes: ``layout.prop(owner, prop, index=index)``."""

    owner: Any
    prop: str
    index: int
    path: str

    @property
    def rna(self) -> Any:
        return self.owner.bl_rna.properties[self.prop]

    @property
    def label(self) -> str:
        name = self.rna.name or self.prop.replace("_", " ").title()
        if self.index >= 0 and getattr(self.rna, "array_length", 0):
            axis = "XYZW" if self.rna.subtype in {"XYZ", "TRANSLATION", "EULER", "DIRECTION"} else "RGBA"
            if self.index < len(axis):
                return f"{name} {axis[self.index]}"
        return name

    def get(self) -> Any:
        value = getattr(self.owner, self.prop)
        if self.index >= 0:
            return value[self.index]
        if hasattr(value, "__len__") and not isinstance(value, str):
            return list(value)
        return value


def _made_elsewhere(item: Any, context: bpy.types.Context) -> bool:
    """Something a maker made for another scene of this file: here, an answer's controls wait for their own."""
    made = item.get("blender_lang_made")
    return made is not None and made not in context.scene.objects


def _normalize(path: str) -> str:
    # Blender's RNA paths take double-quoted keys.
    return re.sub(r"\['([^']*)'\]", lambda m: '["' + m.group(1).replace('"', '\\"') + '"]', path.strip())


def _resolve_root(path: str, context: bpy.types.Context) -> tuple[Any, str]:
    match = _COLLECTION_ROOT.match(path)
    if match:
        name, _quote, key = match.groups()
        if name not in COLLECTIONS:
            raise PathError(f"unknown collection '{name}'")
        item = COLLECTIONS[name]().get(key)
        if item is None or _made_elsewhere(item, context):
            raise PathError(f"{name}['{key}'] does not exist", missing=key)
        return item, path[match.end() :].lstrip(".")
    head, _, rest = path.partition(".")
    if head not in ROOTS:
        allowed = ", ".join([*ROOTS, *(f"{c}['Name']" for c in COLLECTIONS)])
        raise PathError(f"unknown root '{head}'; use one of {allowed}")
    owner = ROOTS[head](context)
    if owner is None:
        raise PathError(f"there is no active {head}")
    return owner, rest


FILE_SUBTYPES = {"FILE_PATH", "DIR_PATH", "FILE_NAME", "BYTE_STRING"}

_OBJECT_DATA = re.compile(r"""^(objects\[(['"]).+?\2\])\.(?!data\.)""")
_DATA_COLLECTION = re.compile(r"""^((?:lights|cameras|meshes)\[(['"]).+?\2\])\.data\.""")


_KEY = re.compile(r'\["((?:[^"\\]|\\.)*)"\]')


def _first_missing(owner: Any, path: str) -> str | None:
    """The first quoted key along ``path`` that ``owner`` does not have."""
    for match in _KEY.finditer(path):
        try:
            owner.path_resolve(path[: match.end()], False)
        except ValueError:
            return match.group(1)
    return None


_AXIS = re.compile(r"^(.*\.(?:delta_)?(?:location|rotation_euler|scale|dimensions))\.([xyz])$")
_PRINCIPLED = re.compile(r'^((?:material|materials\[".+?"\])\.node_tree\.nodes)\["Principled BSDF[^"]*"\]')


def _alternatives(path: str, context: bpy.types.Context) -> list[str]:
    """The same path with one step put right: the object/data step, an axis, or the name of the Principled node.

    ``objects['Key'].energy`` means the light's energy (``objects['Key'].data.energy``) and
    ``lights['Key'].data.energy`` means ``lights['Key'].energy``.
    """
    out = []
    if _DATA_COLLECTION.match(path):
        out.append(_DATA_COLLECTION.sub(r"\1.", path, count=1))
    if _OBJECT_DATA.match(path):
        out.append(_OBJECT_DATA.sub(r"\1.data.", path, count=1))
    match = _AXIS.match(path)
    if match:
        # Python reads a location's X as ``location.x``; Blender's own paths number it.
        out.append(f"{match.group(1)}[{'xyz'.index(match.group(2))}]")
    match = _PRINCIPLED.match(path)
    if match:
        # Every material has its own name for this node, and one control can follow many materials.
        try:
            material = _resolve_root(path, context)[0]
        except PathError:
            return out
        node = principled_node(material)
        if node is not None:
            name = node.name.replace('"', '\\"')
            out.append(f'{match.group(1)}["{name}"]{path[match.end() :]}')
    return out


def resolve(path: str, context: bpy.types.Context | None = None) -> Binding:
    """Resolve ``path`` to the owner and property a control should draw."""
    normalized = _normalize(path)
    try:
        return _resolve(normalized, path, context)
    except PathError as error:
        for alternative in _alternatives(normalized, context or bpy.context):
            try:
                return _resolve(alternative, path, context)
            except PathError:
                continue
        raise error from None


def _resolve(normalized: str, path: str, context: bpy.types.Context | None) -> Binding:
    ctx = context or bpy.context
    owner, rest = _resolve_root(normalized, ctx)
    if not rest:
        raise PathError("the path names a data-block, not one of its properties")
    index = -1
    match = _LAST_INDEX.match(rest)
    if match:
        rest, index = match.group(1), int(match.group(2))
    match = _LAST_ATTR.match(rest)
    parent_path, prop = (match.group(1), match.group(2)) if match else ("", rest)
    if parent_path:
        try:
            owner = owner.path_resolve(parent_path, False)
        except ValueError:
            missing = _first_missing(owner, parent_path)
            where = getattr(owner, "name", "") or owner.bl_rna.name
            raise PathError(f"'{where}' has no {missing or parent_path!r}", missing=missing) from None
    if owner is None:
        # An empty slot on the way: a camera with no focus object, an object with no parent.
        raise PathError(f"'{parent_path}' is empty")
    if not hasattr(owner, "bl_rna") or prop not in owner.bl_rna.properties:
        kind = owner.bl_rna.identifier if hasattr(owner, "bl_rna") else type(owner).__name__
        raise PathError(f"'{prop}' is not a property of {kind}")
    rna = owner.bl_rna.properties[prop]
    if rna.type in {"POINTER", "COLLECTION"}:
        raise PathError(f"'{prop}' is a {rna.type.lower()}, not a value")
    # An answer never reaches the file system: no output path, image path or folder.
    if rna.type == "STRING" and getattr(rna, "subtype", "") in FILE_SUBTYPES:
        raise PathError(f"'{prop}' is a file path; answers may not set file paths")
    if index >= 0 and index >= max(getattr(rna, "array_length", 0), 0):
        raise PathError(f"'{prop}' has no index {index}")
    return Binding(owner=owner, prop=prop, index=index, path=path)
