"""A compact description of the open scene, sent with every question.

The model needs real names and real property paths to build controls bound to the scene. This
summary lists the selection, the active material's main inputs and the render settings, with the
exact paths a ``Prop`` component can use.
"""

from __future__ import annotations

from typing import Any

import bpy

MAX_OBJECTS = 40


def _round(value: Any, digits: int = 3) -> Any:
    if isinstance(value, float):
        return round(value, digits)
    if hasattr(value, "__len__") and not isinstance(value, str):
        return [_round(v, digits) for v in value]
    return value


def face_count(obj: bpy.types.Object, depsgraph: bpy.types.Depsgraph | None = None) -> int:
    """Faces after modifiers when a depsgraph is given, else in the base mesh."""
    if obj.type != "MESH":
        return 0
    if depsgraph is not None:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.data
        return len(mesh.polygons) if mesh is not None else 0
    return len(obj.data.polygons)


def principled_node(material: bpy.types.Material | None) -> bpy.types.Node | None:
    tree = material.node_tree if material is not None else None
    if tree is None:
        return None
    for node in tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    return None


PRINCIPLED_INPUTS = (
    "Base Color",
    "Metallic",
    "Roughness",
    "IOR",
    "Alpha",
    "Coat Weight",
    "Transmission Weight",
    "Emission Color",
    "Emission Strength",
)


def material_summary(material: bpy.types.Material) -> dict[str, Any]:
    info: dict[str, Any] = {"name": material.name, "users": material.users}
    node = principled_node(material)
    if node is not None:
        inputs = {}
        for name in PRINCIPLED_INPUTS:
            socket = node.inputs.get(name)
            if socket is not None and hasattr(socket, "default_value"):
                inputs[name] = {
                    "value": _round(socket.default_value),
                    "path": f"materials['{material.name}'].node_tree.nodes['{node.name}']"
                    f".inputs['{name}'].default_value",
                }
        info["principled"] = inputs
    return info


def object_summary(obj: bpy.types.Object, depsgraph: bpy.types.Depsgraph | None) -> dict[str, Any]:
    info: dict[str, Any] = {
        "name": obj.name,
        "type": obj.type,
        "location": _round(obj.location),
        "dimensions": _round(obj.dimensions),
        "selected": obj.select_get(),
        "visible": obj.visible_get(),
    }
    if obj.type == "MESH":
        info["faces"] = face_count(obj, depsgraph)
        info["modifiers"] = [{"name": m.name, "type": m.type} for m in obj.modifiers]
        info["materials"] = [slot.material.name for slot in obj.material_slots if slot.material]
    if obj.type == "LIGHT":
        root = f"objects['{obj.name}'].data"
        info["light"] = {
            "type": obj.data.type,
            "energy": _round(obj.data.energy),
            "color": _round(obj.data.color),
        }
        info["paths"] = {"energy": f"{root}.energy", "color": f"{root}.color"}
        if obj.data.type == "AREA":
            info["paths"]["size"] = f"{root}.size"
        elif obj.data.type in {"POINT", "SPOT"}:
            info["paths"]["radius"] = f"{root}.shadow_soft_size"
    if obj.type == "CAMERA":
        info["paths"] = {
            "lens": f"objects['{obj.name}'].data.lens",
            "dof": f"objects['{obj.name}'].data.dof.use_dof",
        }
    return info


def world_summary(world: bpy.types.World | None) -> dict[str, Any] | None:
    if world is None:
        return None
    info: dict[str, Any] = {"name": world.name}
    tree = world.node_tree
    background = next((n for n in tree.nodes if n.type == "BACKGROUND"), None) if tree else None
    if background is not None:
        root = f"scene.world.node_tree.nodes['{background.name}']"
        info["background"] = {
            "color": _round(background.inputs["Color"].default_value),
            "strength": _round(background.inputs["Strength"].default_value),
        }
        info["paths"] = {
            "color": f"{root}.inputs['Color'].default_value",
            "strength": f"{root}.inputs['Strength'].default_value",
        }
    return info


def summarize(context: bpy.types.Context | None = None) -> dict[str, Any]:
    ctx = context or bpy.context
    scene = ctx.scene
    depsgraph = ctx.evaluated_depsgraph_get()
    active = ctx.view_layer.objects.active
    objects = list(scene.objects)
    summary: dict[str, Any] = {
        "file": bpy.path.basename(bpy.data.filepath) or "(unsaved)",
        "blender": bpy.app.version_string,
        "active_object": active.name if active else None,
        "selected": [o.name for o in ctx.selected_objects],
        "objects": [object_summary(o, depsgraph) for o in objects[:MAX_OBJECTS]],
        "render": {
            "engine": scene.render.engine,
            "resolution": [scene.render.resolution_x, scene.render.resolution_y],
            "resolution_percentage": scene.render.resolution_percentage,
            "frame_range": [scene.frame_start, scene.frame_end],
            "fps": scene.render.fps,
            "camera": scene.camera.name if scene.camera else None,
        },
    }
    if len(objects) > MAX_OBJECTS:
        summary["objects_omitted"] = len(objects) - MAX_OBJECTS
    if scene.render.engine == "CYCLES":
        summary["render"]["samples"] = scene.cycles.samples
        summary["render"]["denoise"] = scene.cycles.use_denoising
    if active is not None and active.active_material is not None:
        summary["active_material"] = material_summary(active.active_material)
    world = world_summary(scene.world)
    if world is not None:
        summary["world"] = world
    summary["paths"] = example_paths(ctx)
    return summary


def example_paths(context: bpy.types.Context) -> list[str]:
    """Paths that resolve right now, as patterns for ``Prop`` bindings."""
    paths = ["object.location", "object.rotation_euler", "object.scale", "render.resolution_percentage"]
    scene = context.scene
    if scene.render.engine == "CYCLES":
        paths.append("scene.cycles.samples")
    active = context.view_layer.objects.active
    if active is not None:
        for modifier in active.modifiers[:3]:
            prop = {"BEVEL": "width", "SUBSURF": "levels", "DECIMATE": "ratio", "ARRAY": "count"}.get(
                modifier.type
            )
            if prop:
                paths.append(f"object.modifiers['{modifier.name}'].{prop}")
        if active.type == "LIGHT":
            paths += ["object.data.energy", "object.data.color"]
    return paths
