"""Builds examples/studio.blend, the scene the recorded answers were made on.

Run: blender -b --factory-startup -P scripts/build_demo_scene.py -- <output.blend>

The shipped studio.blend is saved by Blender 5.2; on 4.2 to 4.5, run this script to make one.

A ceramic mug on a table in a small studio (three area lights and a camera), a teapot-sized sculpt
that holds most of the scene's faces, and a Cycles setup with more samples than it needs: the
three example questions (a glaze, a slow render, a turntable) all have something real to act on.
"""

from __future__ import annotations

import math
import sys

import bmesh
import bpy
from mathutils import Vector


def reset() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def principled(
    name: str, color: tuple[float, float, float], roughness: float, **inputs: float
) -> bpy.types.Material:
    material = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        material.use_nodes = True
    node = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    node.inputs["Base Color"].default_value = (*color, 1.0)
    node.inputs["Roughness"].default_value = roughness
    for key, value in inputs.items():
        node.inputs[key].default_value = value
    return material


def mug() -> bpy.types.Object:
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.04, depth=0.095, location=(0, 0, 0.0475))
    body = bpy.context.active_object
    body.name = "Mug"
    # Hollow it out and round the rim.
    solid = body.modifiers.new("Wall", "SOLIDIFY")
    solid.thickness = 0.004
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    for poly in body.data.polygons:
        poly.select = poly.normal.z > 0.9
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.delete(type="FACE")
    bpy.ops.object.mode_set(mode="OBJECT")
    bevel = body.modifiers.new("Bevel", "BEVEL")
    bevel.width = 0.0015
    bevel.segments = 3
    body.modifiers.new("Subdivision", "SUBSURF").levels = 1

    # The handle: the outer arc of an upright torus, cut on a plane inside the wall so its ends sit in it.
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.024, minor_radius=0.006, location=(0.046, 0, 0.05), rotation=(math.pi / 2, 0, 0)
    )
    handle = bpy.context.active_object
    handle.name = "Mug Handle"
    handle.scale.x = 0.8
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    mesh = bmesh.new()
    mesh.from_mesh(handle.data)
    wall_middle = 0.038 - handle.location.x  # the wall runs from 0.036 to 0.04 m off the mug's axis
    bmesh.ops.bisect_plane(
        mesh,
        geom=mesh.verts[:] + mesh.edges[:] + mesh.faces[:],
        plane_co=(wall_middle, 0, 0),
        plane_no=(1, 0, 0),
        clear_inner=True,
    )
    mesh.to_mesh(handle.data)
    mesh.free()
    bpy.context.view_layer.update()
    placed = handle.matrix_world.copy()
    handle.parent = body
    handle.matrix_world = placed
    glaze = principled("Mug Glaze", (0.75, 0.72, 0.68), 0.35, **{"Coat Weight": 0.2})
    for obj in (body, handle):
        obj.data.materials.append(glaze)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.shade_smooth()
    return body


def table() -> None:
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, -0.01))
    top = bpy.context.active_object
    top.name = "Table"
    top.scale = (0.9, 0.6, 0.02)
    top.data.materials.append(principled("Oak", (0.36, 0.22, 0.12), 0.55))
    top.modifiers.new("Bevel", "BEVEL").width = 0.004


def sculpt() -> None:
    bpy.ops.mesh.primitive_monkey_add(size=0.12, location=(-0.22, 0.08, 0.06))
    head = bpy.context.active_object
    head.name = "Clay Sculpt"
    head.rotation_euler.z = math.radians(25)
    head.modifiers.new("Detail", "SUBSURF").levels = 5
    head.modifiers["Detail"].render_levels = 5
    head.data.materials.append(principled("Clay", (0.62, 0.42, 0.33), 0.8))
    bpy.ops.object.shade_smooth()


def lights_and_camera(target: bpy.types.Object) -> None:
    for name, location, energy, size in (
        ("Key", (0.5, -0.45, 0.55), 60.0, 0.4),
        ("Fill", (-0.6, -0.3, 0.3), 18.0, 0.6),
        ("Rim", (0.0, 0.6, 0.45), 35.0, 0.3),
    ):
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy
        data.size = size
        light = bpy.data.objects.new(name, data)
        light.location = location
        light.rotation_euler = (Vector((0, 0, 0.05)) - Vector(location)).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.collection.objects.link(light)
    camera_data = bpy.data.cameras.new("Camera")
    camera_data.lens = 70
    camera = bpy.data.objects.new("Camera", camera_data)
    camera.location = (0.42, -0.52, 0.26)
    camera.rotation_euler = (Vector((0, 0, 0.04)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(camera)
    bpy.context.scene.camera = camera
    target.select_set(True)
    bpy.context.view_layer.objects.active = target


def world_and_render() -> None:
    scene = bpy.context.scene
    world = bpy.data.worlds.new("Studio")
    if bpy.app.version < (5, 0, 0):
        world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.05, 0.055, 1)
    scene.world = world
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4096
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.frame_start, scene.frame_end = 1, 120


def build() -> None:
    """Replace the open file with the studio scene (tests call this on any Blender version)."""
    reset()
    target = mug()
    table()
    sculpt()
    lights_and_camera(target)
    world_and_render()


def main() -> None:
    out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "studio.blend"
    build()
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
    print(f"saved {out}")


if __name__ == "__main__":
    main()
