"""Scene tools an answer can call with ``Query(...)`` and ``Mutation(...)``.

Queries read the scene; mutations change it and push one undo step each, so Ctrl+Z reverts what a
button in an answer did. Every tool runs on Blender's main thread (the OpenUI runtime runs on the
extension's event loop, which Blender steps between redraws).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import bpy
from mathutils import Vector

from .. import monid
from . import context as scene_context
from . import makers, paths


class ToolError(RuntimeError):
    """A tool could not do what was asked; the message is shown in the answer."""


def _undo_push(message: str) -> None:
    try:
        bpy.ops.ed.undo_push(message=f"Blender Lang: {message}")
    except RuntimeError:
        # No window to attach the step to (background mode, tests): the change itself stands.
        pass


def _object(name: str) -> bpy.types.Object:
    obj = bpy.context.scene.objects.get(name)
    if obj is None:
        raise ToolError(f"No object named '{name}'")
    return obj


def _color(value: Any) -> tuple[float, float, float, float]:
    """A colour from '#rrggbb', [r, g, b] or [r, g, b, a] (0..1)."""
    if isinstance(value, str):
        text = value.lstrip("#")
        if len(text) != 6:
            raise ToolError(f"Colour '{value}' is not #rrggbb")
        srgb = [int(text[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb]
        return (linear[0], linear[1], linear[2], 1.0)
    if isinstance(value, list | tuple) and len(value) in (3, 4):
        rgba = [float(v) for v in value]
        return (rgba[0], rgba[1], rgba[2], rgba[3] if len(rgba) == 4 else 1.0)
    raise ToolError(f"Colour {value!r} is not #rrggbb or [r, g, b]")


def _hex(color: Any) -> str:
    def to_srgb(c: float) -> float:
        c = max(0.0, min(1.0, c))
        return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    return "#" + "".join(f"{round(to_srgb(c) * 255):02x}" for c in list(color)[:3])


# ─── Queries ────────────────────────────────────────────────────────────────


def scene_objects(args: dict[str, Any]) -> dict[str, Any]:
    kind = (args.get("type") or "").upper()
    selected_only = bool(args.get("selected_only"))
    depsgraph = bpy.context.evaluated_depsgraph_get()
    rows = []
    for obj in bpy.context.scene.objects:
        if kind and obj.type != kind:
            continue
        if selected_only and not obj.select_get():
            continue
        rows.append(
            {
                "name": obj.name,
                "type": obj.type,
                "faces": scene_context.face_count(obj, depsgraph),
                "materials": ", ".join(s.material.name for s in obj.material_slots if s.material),
                "modifiers": ", ".join(m.type.title() for m in obj.modifiers),
                "selected": obj.select_get(),
            }
        )
    return {"rows": rows, "count": len(rows)}


def heaviest_objects(args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit") or 5)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    rows = [
        {
            "name": o.name,
            "faces": scene_context.face_count(o, depsgraph),
            "base_faces": scene_context.face_count(o),
        }
        for o in bpy.context.scene.objects
        if o.type == "MESH"
    ]
    total = sum(r["faces"] for r in rows)
    rows.sort(key=lambda r: r["faces"], reverse=True)
    for row in rows:
        row["share"] = round(100 * row["faces"] / total, 1) if total else 0.0
    return {"rows": rows[:limit], "total_faces": total}


def material_list(_args: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for material in bpy.data.materials:
        node = scene_context.principled_node(material)
        row: dict[str, Any] = {"name": material.name, "users": material.users}
        if node is not None:
            row["base_color"] = _hex(node.inputs["Base Color"].default_value)
            row["roughness"] = round(node.inputs["Roughness"].default_value, 3)
            row["metallic"] = round(node.inputs["Metallic"].default_value, 3)
        rows.append(row)
    return {"rows": rows, "count": len(rows)}


def render_settings(_args: dict[str, Any]) -> dict[str, Any]:
    scene = bpy.context.scene
    render = scene.render
    info: dict[str, Any] = {
        "engine": render.engine,
        "resolution": f"{render.resolution_x} x {render.resolution_y}",
        "resolution_percentage": render.resolution_percentage,
        "fps": render.fps,
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "pixels": render.resolution_x * render.resolution_y * (render.resolution_percentage / 100) ** 2,
    }
    if render.engine == "CYCLES":
        info["samples"] = scene.cycles.samples
        info["denoise"] = scene.cycles.use_denoising
        info["max_bounces"] = scene.cycles.max_bounces
    return info


def object_info(args: dict[str, Any]) -> dict[str, Any]:
    obj = _object(str(args.get("name", "")))
    depsgraph = bpy.context.evaluated_depsgraph_get()
    info = scene_context.object_summary(obj, depsgraph)
    info["modifier_settings"] = [
        {"name": m.name, "type": m.type, "show_viewport": m.show_viewport, "show_render": m.show_render}
        for m in obj.modifiers
    ]
    return info


# ─── Mutations ──────────────────────────────────────────────────────────────

MODIFIER_TYPES = {
    "BEVEL",
    "SUBSURF",
    "DECIMATE",
    "ARRAY",
    "MIRROR",
    "SOLIDIFY",
    "WEIGHTED_NORMAL",
    "TRIANGULATE",
    "REMESH",
    "SMOOTH",
    "WIREFRAME",
    "DISPLACE",
}


def add_modifier(args: dict[str, Any]) -> dict[str, Any]:
    obj = _object(str(args.get("object", "")))
    kind = str(args.get("type", "")).upper()
    if kind not in MODIFIER_TYPES:
        raise ToolError(f"Modifier type must be one of {', '.join(sorted(MODIFIER_TYPES))}")
    if obj.type != "MESH":
        raise ToolError(f"'{obj.name}' is a {obj.type.lower()}, not a mesh")
    modifier = obj.modifiers.new(name=str(args.get("name") or kind.title()), type=kind)
    try:
        for key, value in (args.get("settings") or {}).items():
            if key.startswith("_") or key not in modifier.bl_rna.properties:
                raise ToolError(f"{kind.title()} modifiers have no setting '{key}'")
            setattr(modifier, key, value)
    except Exception:
        obj.modifiers.remove(modifier)
        raise
    _undo_push(f"add {kind.title()} to {obj.name}")
    return {"object": obj.name, "modifier": modifier.name, "faces": heaviest_faces(obj)}


def heaviest_faces(obj: bpy.types.Object) -> int:
    return scene_context.face_count(obj, bpy.context.evaluated_depsgraph_get())


def remove_modifier(args: dict[str, Any]) -> dict[str, Any]:
    obj = _object(str(args.get("object", "")))
    modifier = obj.modifiers.get(str(args.get("modifier", "")))
    if modifier is None:
        raise ToolError(f"'{obj.name}' has no modifier '{args.get('modifier')}'")
    obj.modifiers.remove(modifier)
    _undo_push(f"remove modifier from {obj.name}")
    return {"object": obj.name, "faces": heaviest_faces(obj)}


def set_material(args: dict[str, Any]) -> dict[str, Any]:
    names = args.get("objects") or []
    if isinstance(names, str):
        names = [names]
    objects = [_object(str(n)) for n in names]
    if not objects:
        raise ToolError("Name at least one object")
    material_name = str(args.get("name") or "Blender Lang material")
    material = bpy.data.materials.get(material_name) or bpy.data.materials.new(material_name)
    if bpy.app.version < (5, 0, 0) and not material.use_nodes:
        material.use_nodes = True  # Blender 5 materials always use nodes
    node = scene_context.principled_node(material)
    if node is None:
        raise ToolError(f"'{material.name}' has no Principled BSDF")
    settings = {
        "Base Color": ("base_color", _color),
        "Roughness": ("roughness", float),
        "Metallic": ("metallic", float),
        "Transmission Weight": ("transmission", float),
        "Coat Weight": ("coat", float),
        "IOR": ("ior", float),
        "Emission Strength": ("emission", float),
    }
    for socket_name, (key, convert) in settings.items():
        if key in args and args[key] is not None and socket_name in node.inputs:
            node.inputs[socket_name].default_value = convert(args[key])
    for obj in objects:
        if obj.type != "MESH":
            continue
        if obj.material_slots:
            obj.material_slots[obj.active_material_index].material = material
        else:
            obj.data.materials.append(material)
    _undo_push(f"material {material.name}")
    return {"material": material.name, "objects": [o.name for o in objects]}


def set_property(args: dict[str, Any]) -> dict[str, Any]:
    binding = paths.resolve(str(args.get("path", "")))
    value = args.get("value")
    current = getattr(binding.owner, binding.prop)
    if binding.index >= 0:
        current[binding.index] = value
    else:
        setattr(binding.owner, binding.prop, value)
    _undo_push(f"set {binding.label}")
    return {"path": binding.path, "value": binding.get()}


def select_objects(args: dict[str, Any]) -> dict[str, Any]:
    names = args.get("names") or []
    if isinstance(names, str):
        names = [names]
    objects = [_object(str(n)) for n in names]
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in objects)
    if objects:
        bpy.context.view_layer.objects.active = objects[0]
    _undo_push("select")
    return {"selected": [o.name for o in objects]}


def make_turntable(args: dict[str, Any]) -> dict[str, Any]:
    target = _object(str(args.get("target", "")))
    frames = max(2, int(args.get("frames") or 120))
    radius = float(args.get("radius") or max(target.dimensions) * 2.5 or 5.0)
    height = float(args["height"]) if args.get("height") is not None else target.dimensions.z * 0.6
    scene = bpy.context.scene
    center = target.matrix_world.translation.copy()

    pivot = bpy.data.objects.new("Turntable Pivot", None)
    pivot.location = center
    scene.collection.objects.link(pivot)
    camera_data = bpy.data.cameras.new("Turntable Camera")
    camera_data.lens = float(args.get("lens") or 50)
    camera = bpy.data.objects.new("Turntable Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.parent = pivot
    camera.location = Vector((0.0, -radius, height))
    direction = Vector((0.0, 0.0, 0.0)) - camera.location
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    scene.frame_start, scene.frame_end = 1, frames
    pivot.rotation_euler = (0.0, 0.0, 0.0)
    pivot.keyframe_insert("rotation_euler", index=2, frame=1)
    pivot.rotation_euler = (0.0, 0.0, 2 * math.pi)
    pivot.keyframe_insert("rotation_euler", index=2, frame=frames + 1)
    action = pivot.animation_data.action if pivot.animation_data else None
    for curve in _fcurves(action):
        for point in curve.keyframe_points:
            point.interpolation = "LINEAR"
    scene.camera = camera
    _undo_push(f"turntable around {target.name}")
    return {"camera": camera.name, "frames": frames, "radius": round(radius, 3)}


def _fcurves(action: Any) -> list[Any]:
    if action is None:
        return []
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    # Blender 4.4+ layered actions keep curves in channelbags.
    curves: list[Any] = []
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                curves.extend(bag.fcurves)
    return curves


def set_render(args: dict[str, Any]) -> dict[str, Any]:
    scene = bpy.context.scene
    samples = int(args["samples"]) if args.get("samples") is not None else None
    scale = int(args["resolution_percentage"]) if args.get("resolution_percentage") is not None else None
    if args.get("denoise") is not None and not isinstance(args["denoise"], bool):
        raise ToolError("Denoise must be true or false")
    if args.get("engine"):
        engine = str(args["engine"]).upper()
        if engine == "EEVEE":
            engine = "BLENDER_EEVEE_NEXT" if bpy.app.version < (5, 0, 0) else "BLENDER_EEVEE"
        scene.render.engine = engine
    if samples is not None and scene.render.engine == "CYCLES":
        scene.cycles.samples = samples
    if args.get("denoise") is not None and scene.render.engine == "CYCLES":
        scene.cycles.use_denoising = bool(args["denoise"])
    if scale is not None:
        scene.render.resolution_percentage = scale
    _undo_push("render settings")
    return render_settings({})


def add_light(args: dict[str, Any]) -> dict[str, Any]:
    kind = str(args.get("type") or "AREA").upper()
    if kind not in {"POINT", "SUN", "SPOT", "AREA"}:
        raise ToolError("Light type must be POINT, SUN, SPOT or AREA")
    data = bpy.data.lights.new(str(args.get("name") or f"{kind.title()} Light"), kind)
    data.energy = float(args.get("energy") or (3.0 if kind == "SUN" else 500.0))
    if args.get("color") is not None:
        data.color = _color(args["color"])[:3]
    obj = bpy.data.objects.new(data.name, data)
    obj.location = Vector(args.get("location") or (2.0, -2.0, 3.0))
    direction = Vector((0.0, 0.0, 0.0)) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(obj)
    _undo_push(f"add {kind.lower()} light")
    return {"light": obj.name, "energy": data.energy}


QUERIES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "scene_objects": scene_objects,
    "heaviest_objects": heaviest_objects,
    "material_list": material_list,
    "render_settings": render_settings,
    "object_info": object_info,
}

MUTATIONS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "add_modifier": add_modifier,
    "remove_modifier": remove_modifier,
    "set_material": set_material,
    "set_property": set_property,
    "select_objects": select_objects,
    "make_turntable": make_turntable,
    "set_render": set_render,
    "add_light": add_light,
}


class SceneTools:
    """Only @Run on a Mutation can reach the write tools."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer

    def call_tool(self, name: str, args: dict[str, Any]) -> Any:
        if self.answer.in_scene() and name in makers.QUERIES:
            return self._made(makers.QUERIES[name], args)
        if not self.answer.in_scene() or name not in QUERIES:
            raise ToolError(f"Unavailable scene query: {name}")
        return {"structuredContent": QUERIES[name](args)}

    def call_mutation(self, name: str, args: dict[str, Any]) -> Any:
        if self.answer.in_scene() and name in makers.MUTATIONS:
            return self._made(makers.MUTATIONS[name], args)
        if not self.answer.in_scene() or name not in MUTATIONS:
            raise ToolError(f"Unavailable scene change: {name}")
        return {"structuredContent": MUTATIONS[name](args)}

    async def _made(self, tool: makers.Tool, args: dict[str, Any]) -> dict[str, Any]:
        """A tool outside Blender takes seconds or minutes: the runtime awaits it and shows it as loading."""
        try:
            return {"structuredContent": await tool(self.answer, args)}
        except monid.MonidError as error:
            # Said under the answer too: the user pressed a button and waited for this.
            self.answer.notice = str(error)
            raise


def names() -> tuple[set[str], set[str]]:
    """The tools an answer may name: those it can read with ``Query`` and those it can run with ``Mutation``."""
    return {*QUERIES, *makers.QUERIES}, {*MUTATIONS, *makers.MUTATIONS}


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


_STR = {"type": "string"}
_NUM = {"type": "number"}
_BOOL = {"type": "boolean"}
_ROWS = {"type": "array", "items": {"type": "object"}}

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "scene_objects",
        "description": "Objects in the scene: name, type, faces (after modifiers), materials, modifiers, selected.",
        "inputSchema": _obj(
            {"type": {**_STR, "description": "MESH, LIGHT, CAMERA..."}, "selected_only": _BOOL}
        ),
        "outputSchema": _obj({"rows": _ROWS, "count": _NUM}),
    },
    {
        "name": "heaviest_objects",
        "description": "Meshes sorted by face count after modifiers, with their share of all faces in percent.",
        "inputSchema": _obj({"limit": _NUM}),
        "outputSchema": _obj({"rows": _ROWS, "total_faces": _NUM}),
    },
    {
        "name": "material_list",
        "description": "Materials with users, base_color (#rrggbb), roughness and metallic.",
        "inputSchema": _obj({}),
        "outputSchema": _obj({"rows": _ROWS, "count": _NUM}),
    },
    {
        "name": "render_settings",
        "description": "Render engine, samples, denoise, resolution and frame range.",
        "inputSchema": _obj({}),
        "outputSchema": _obj(
            {
                "engine": _STR,
                "samples": _NUM,
                "denoise": _BOOL,
                "resolution_percentage": _NUM,
                "resolution": _STR,
                "frame_end": _NUM,
            }
        ),
    },
    {
        "name": "object_info",
        "description": "One object's details: dimensions, faces, materials, modifiers.",
        "inputSchema": _obj({"name": _STR}, ["name"]),
        "outputSchema": _obj({"name": _STR, "faces": _NUM, "modifier_settings": _ROWS}),
    },
    {
        "name": "add_modifier",
        "description": "Adds a modifier (BEVEL, SUBSURF, DECIMATE, ARRAY, MIRROR, SOLIDIFY, WEIGHTED_NORMAL, ...) "
        "with optional settings such as {width: 0.02, segments: 3} or {ratio: 0.5}. Undoable.",
        "inputSchema": _obj(
            {"object": _STR, "type": _STR, "settings": {"type": "object"}}, ["object", "type"]
        ),
        "outputSchema": _obj({"object": _STR, "modifier": _STR, "faces": _NUM}),
    },
    {
        "name": "remove_modifier",
        "description": "Removes a modifier by name. Undoable.",
        "inputSchema": _obj({"object": _STR, "modifier": _STR}, ["object", "modifier"]),
        "outputSchema": _obj({"object": _STR, "faces": _NUM}),
    },
    {
        "name": "set_material",
        "description": "Creates or updates a Principled material and assigns it to objects. base_color is "
        "#rrggbb; roughness, metallic, transmission, coat are 0..1. Undoable.",
        "inputSchema": _obj(
            {
                "objects": {"type": "array", "items": _STR},
                "name": _STR,
                "base_color": _STR,
                "roughness": _NUM,
                "metallic": _NUM,
                "transmission": _NUM,
                "coat": _NUM,
                "ior": _NUM,
            },
            ["objects"],
        ),
        "outputSchema": _obj({"material": _STR, "objects": {"type": "array", "items": _STR}}),
    },
    {
        "name": "set_property",
        "description": "Sets any property by path (same paths as Prop). Undoable.",
        "inputSchema": _obj({"path": _STR, "value": {}}, ["path", "value"]),
        "outputSchema": _obj({"path": _STR, "value": {}}),
    },
    {
        "name": "select_objects",
        "description": "Selects objects by name and makes the first one active.",
        "inputSchema": _obj({"names": {"type": "array", "items": _STR}}, ["names"]),
        "outputSchema": _obj({"selected": {"type": "array", "items": _STR}}),
    },
    {
        "name": "make_turntable",
        "description": "Adds a camera that orbits an object once over the frame range and makes it the scene camera.",
        "inputSchema": _obj(
            {"target": _STR, "frames": _NUM, "radius": _NUM, "height": _NUM, "lens": _NUM}, ["target"]
        ),
        "outputSchema": _obj({"camera": _STR, "frames": _NUM, "radius": _NUM}),
    },
    {
        "name": "set_render",
        "description": "Changes render settings: engine (CYCLES or EEVEE), samples, denoise, resolution_percentage.",
        "inputSchema": _obj(
            {"engine": _STR, "samples": _NUM, "denoise": _BOOL, "resolution_percentage": _NUM}
        ),
        "outputSchema": _obj({"engine": _STR, "samples": _NUM}),
    },
    {
        "name": "add_light",
        "description": "Adds a POINT, SUN, SPOT or AREA light aimed at the origin. color is #rrggbb.",
        "inputSchema": _obj(
            {
                "type": _STR,
                "energy": _NUM,
                "color": _STR,
                "location": {"type": "array", "items": _NUM},
                "name": _STR,
            }
        ),
        "outputSchema": _obj({"light": _STR, "energy": _NUM}),
    },
]

# Told to the model only when a Monid key is set: without one these tools can make nothing.
MAKER_SPECS: list[dict[str, Any]] = [
    {
        "name": "find_makers",
        "description": "Services outside Blender that make a 3D model (kind: 'model') or an image (kind: 'image') from "
        "words, cheapest first, each with the price of one run. Free to ask.",
        "inputSchema": _obj({"kind": {**_STR, "enum": ["model", "image"]}}, ["kind"]),
        "outputSchema": _obj({"rows": _ROWS, "count": _NUM, "balance": _STR}),
    },
    {
        "name": "make_object",
        "description": "Has a maker build a new object, brings it in under name, height metres tall, standing beside "
        "next_to. Takes about a minute and costs the price listed. Undoable.",
        "inputSchema": _obj(
            {"prompt": _STR, "name": _STR, "maker": _STR, "height": _NUM, "next_to": _STR},
            ["prompt", "name", "maker"],
        ),
        "outputSchema": _obj(
            {"object": _STR, "material": _STR, "maker": _STR, "price": _STR, "seconds": _NUM}
        ),
    },
    {
        "name": "make_pattern",
        "description": "Has a maker draw an image and wraps it on a material's colour; scale repeats it. Costs the "
        "price listed. Undoable.",
        "inputSchema": _obj(
            {"prompt": _STR, "material": _STR, "maker": _STR, "scale": _NUM}, ["prompt", "material", "maker"]
        ),
        "outputSchema": _obj({"material": _STR, "maker": _STR, "price": _STR, "seconds": _NUM}),
    },
]
