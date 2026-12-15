"""Components that exist only in Blender: controls bound to the open scene.

``Prop`` draws the same field Blender's own editors draw for a property, so a slider in an answer
moves the real material, light or modifier, and Ctrl+Z undoes it. Paths are resolved by
``scene/paths.py`` (named roots and Blender's RNA resolver, never ``eval``).
"""

from __future__ import annotations

from typing import Any

import bpy

from ... import checks
from ...scene import context as scene_context
from ...scene import paths
from .. import icons
from ..context import DrawContext
from ..draw import component

# The 24 operators an answer may put on a button: shading, origins and transforms, modifiers, selection and
# visibility, the view and the camera, playback, rendering into Blender's own image window, and new primitives,
# lights and cameras. Options that would write files are refused (FILE_OPTIONS).
OPERATORS: dict[str, str] = {
    "object.shade_smooth": "SHADING_SOLID",
    "object.shade_flat": "SHADING_SOLID",
    "object.shade_auto_smooth": "SHADING_SOLID",
    "object.origin_set": "OBJECT_ORIGIN",
    "object.transform_apply": "OBJECT_ORIGIN",
    "object.modifier_apply": "MODIFIER",
    "object.select_all": "RESTRICT_SELECT_OFF",
    "object.hide_view_clear": "HIDE_OFF",
    "view3d.view_selected": "ZOOM_SELECTED",
    "view3d.view_all": "ZOOM_ALL",
    "view3d.view_camera": "VIEW_CAMERA",
    "view3d.camera_to_view": "VIEW_CAMERA",
    "view3d.toggle_shading": "SHADING_RENDERED",
    "screen.animation_play": "PLAY",
    "screen.frame_jump": "REW",
    "render.render": "RENDER_STILL",
    "render.opengl": "RENDER_STILL",
    "mesh.primitive_plane_add": "MESH_PLANE",
    "mesh.primitive_cube_add": "MESH_CUBE",
    "mesh.primitive_uv_sphere_add": "MESH_UVSPHERE",
    "mesh.primitive_cylinder_add": "MESH_CYLINDER",
    "mesh.primitive_monkey_add": "MESH_MONKEY",
    "object.light_add": "LIGHT",
    "object.camera_add": "CAMERA_DATA",
}


# Options that would make an allowed operator write files (render.render(write_still=True, animation=True)).
FILE_OPTIONS = {"filepath", "directory", "filename", "files", "write_still", "animation"}


def _error(ctx: DrawContext, message: str) -> None:
    if ctx.streaming:
        return
    row = ctx.layout.row()
    row.alert = True
    row.label(text=message, icon="ERROR")


def _absent(ctx: DrawContext, label: str, error: paths.PathError) -> None:
    """A control whose property is not in the scene: it waits for a button of its answer, or says so in one line."""
    if ctx.streaming:
        return
    row = ctx.layout.row()
    row.enabled = False
    if error.missing and error.missing in checks.created_names(ctx.answer.program):
        row.label(text=f"{label}: waits for {error.missing}", icon="TIME")
    else:
        row.label(text=f"{label}: not on this selection", icon="INFO")


# Scene properties work while the answer streams: they are the scene's own fields, like Blender's editors.
@component("Prop")
def prop(ctx: DrawContext, p: dict[str, Any]) -> None:
    path = str(p.get("path") or "")
    if not path:
        return
    try:
        binding = paths.resolve(path)
    except paths.PathError as error:
        _absent(ctx, str(p.get("label") or path.rpartition(".")[2]), error)
        return
    label = str(p.get("label") or binding.label)
    row = ctx.layout.row()
    if isinstance(binding.owner, bpy.types.NodeSocket) and binding.owner.is_linked:
        # A texture or another node drives this input, so its own value has no effect.
        row.enabled = False
        label += " (linked)"
    options: dict[str, Any] = {"text": label, "slider": bool(p.get("slider"))}
    if binding.index >= 0:
        options["index"] = binding.index
    if p.get("expand"):
        options["expand"] = True
    row.prop(binding.owner, binding.prop, **options)


@component("ColorWheel")
def color_wheel(ctx: DrawContext, p: dict[str, Any]) -> None:
    path = str(p.get("path") or "")
    try:
        binding = paths.resolve(path)
    except paths.PathError as error:
        _absent(ctx, str(p.get("label") or "Colour"), error)
        return
    if binding.rna.type != "FLOAT" or binding.rna.subtype not in {"COLOR", "COLOR_GAMMA"}:
        _error(ctx, f"{path} is not a colour")
        return
    if isinstance(binding.owner, bpy.types.NodeSocket) and binding.owner.is_linked:
        row = ctx.layout.row()
        row.enabled = False
        row.label(text=f"{p.get('label') or binding.label}: set by a texture", icon="TEXTURE")
        return
    col = ctx.layout.column(align=True)
    col.label(text=str(p.get("label") or binding.label))
    col.template_color_picker(binding.owner, binding.prop, value_slider=True)
    col.prop(binding.owner, binding.prop, text="")


def _material(name: Any) -> bpy.types.Material | None:
    if isinstance(name, str) and name:
        return bpy.data.materials.get(name)
    obj = bpy.context.view_layer.objects.active
    return obj.active_material if obj is not None else None


@component("MaterialPreview")
def material_preview(ctx: DrawContext, p: dict[str, Any]) -> None:
    material = _material(p.get("material"))
    if material is None:
        name = str(p.get("material") or "")
        if name in checks.created_names(ctx.answer.program):
            _absent(ctx, "Preview", paths.PathError("not made yet", missing=name))
        else:
            _error(ctx, f"No material '{name or 'on the active object'}'")
        return
    col = ctx.layout.column()
    col.template_preview(material, show_buttons=bool(p.get("showButtons", False)))
    col.label(text=material.name, icon="MATERIAL")


@component("MaterialInputs")
def material_inputs(ctx: DrawContext, p: dict[str, Any]) -> None:
    material = _material(p.get("material"))
    node = scene_context.principled_node(material)
    if material is None or node is None:
        _error(ctx, "The material has no Principled BSDF")
        return
    col = ctx.layout.column()
    col.label(text=f"{material.name} · {node.name}", icon="NODE_MATERIAL")
    col.template_node_inputs(node)


@component("SceneObject")
def scene_object(ctx: DrawContext, p: dict[str, Any]) -> None:
    obj = bpy.data.objects.get(str(p.get("name") or ""))
    if obj is None:
        _error(ctx, f"No object named '{p.get('name')}'")
        return
    row = ctx.layout.row(align=True)
    icon = f"OUTLINER_OB_{obj.type}" if f"OUTLINER_OB_{obj.type}" in icons.blender_icons() else "OBJECT_DATA"
    op = row.operator(
        "blender_lang.select_object", text=obj.name, icon=icon, depress=obj.select_get(), emboss=False
    )
    op.name = obj.name
    if p.get("detail"):
        sub = row.row()
        sub.active = False
        sub.label(text=str(p["detail"]))
    row.prop(obj, "hide_viewport", text="", emboss=False)
    row.prop(obj, "hide_render", text="", emboss=False)


@component("OperatorButton")
def operator_button(ctx: DrawContext, p: dict[str, Any]) -> None:
    idname = str(p.get("op") or "")
    if idname not in OPERATORS:
        _error(ctx, f"'{idname}' is not an operator answers may run")
        return
    row = ctx.layout.row()
    row.enabled = not ctx.streaming
    icon = icons.icon(p.get("icon")) if p.get("icon") else OPERATORS[idname]
    op = row.operator(idname, text=str(p.get("label") or ""), icon=icon)
    for key, value in (p.get("props") or {}).items():
        if key in FILE_OPTIONS:
            _error(ctx, f"{idname}: '{key}' would write files; answers may not set it")
            continue
        try:
            setattr(op, key, value)
        except (AttributeError, TypeError, ValueError):
            _error(ctx, f"{idname} has no option '{key}'")
