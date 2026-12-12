"""Reuse selected Principled inputs with the active material. Save socket names only."""

from __future__ import annotations

from typing import Any

from .. import engine, preferences
from ..scene import paths, studio
from ..scene.context import PRINCIPLED_INPUTS, principled_node
from ..session import SESSION


def sockets(context: Any) -> dict[str, Any]:
    obj = context.view_layer.objects.active
    mat = obj.active_material if obj else None
    node = principled_node(mat)
    if node is None or mat.library or mat.node_tree.library:
        return {}
    return {name: node.inputs[name] for name in PRINCIPLED_INPUTS if name in node.inputs}


def available(context: Any, answer: Any) -> list[str]:
    controls = sockets(context)
    names: list[str] = []

    def walk(item: Any) -> None:
        if isinstance(item, list | tuple):
            for child in item:
                walk(child)
        if not isinstance(item, dict):
            return
        props = item.get("props") or {}
        if item.get("typeName") in {"Prop", "ColorWheel"}:
            try:
                binding = paths.resolve(str(props.get("path") or ""))
            except paths.PathError:
                return
            for name, socket in controls.items():
                if binding.owner == socket and binding.prop == "default_value" and name not in names:
                    names.append(name)
        for value in props.values():
            walk(value)

    if controls and answer.in_scene():
        walk(engine.root(answer.tree))
    return names


def draw(context: Any, layout: Any) -> None:
    saved = preferences.get(context).pinned_material
    if not saved:
        return
    box = layout.box()
    row = box.row()
    row.label(text="Active material", icon="PINNED")
    row.operator("blender_lang.pin", text="", icon="X").remove = True
    if studio.is_studio(context.scene):
        row = box.row(align=True)
        for obj in context.scene.objects:
            if obj.get("blender_lang_role") in ("Mug", "Clay Sculpt"):
                row.operator("blender_lang.select_object", text=obj.name).name = obj.name
    controls = sockets(context)
    if not controls:
        box.label(text="Select a local Principled material", icon="INFO")
        return
    obj = context.view_layer.objects.active
    mat = obj.active_material
    box.label(text=f"{obj.name} / {mat.name}", icon="MATERIAL")
    if mat.users > 1:
        box.label(text=f"Shared material ({mat.users} users)", icon="LINKED")
    if not SESSION.pin_enabled:
        box.operator("blender_lang.pin", text="Enable controls for this file", icon="UNLOCKED")
    for name in saved.split("|"):
        if name in controls:
            socket = controls[name]
            row = box.row()
            row.enabled = SESSION.pin_enabled and not socket.is_linked
            row.prop(
                socket,
                "default_value",
                text=name + (" (linked)" if socket.is_linked else ""),
                slider=socket.type == "VALUE",
            )
