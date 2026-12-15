"""Scene tools that get what the scene lacks: a 3D model or a pattern, made outside Blender through Monid.

``find_makers`` lists the services and what each would charge; ``make_object`` and ``make_pattern`` run one, only from
a button, and put the result in the scene. The network runs on a worker thread and the runtime awaits it, so Blender
stays responsive and OpenUI's own mutation status says what is happening. A recorded answer carries the results of its
run, so it plays with no key and spends nothing.
"""

from __future__ import annotations

import asyncio
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Matrix, Vector

from .. import monid, preferences

if TYPE_CHECKING:
    from ..session import Answer

NO_KEY = (
    "Making new things needs a Monid key: create one at app.monid.ai and add it in Edit > Preferences > Add-ons > "
    "Blender Lang."
)
# A recorded run is played in this many seconds; the panel says how long the real one took.
REPLAY_SECONDS = 5.0
_KEEP = 600.0  # seconds a list of makers and its prices stay fresh

_listed: dict[str, tuple[float, list[monid.Maker]]] = {}


@dataclass
class Making:
    """A run in progress, shown by the panel and ended by Stop."""

    text: str
    started: float = field(default_factory=time.monotonic)
    stop: threading.Event = field(default_factory=threading.Event)

    @property
    def seconds(self) -> int:
        return int(time.monotonic() - self.started)


def _client() -> monid.Monid:
    key = preferences.get().monid()
    if not key:
        raise monid.MonidError(NO_KEY)
    return monid.Monid(key)


def available() -> bool:
    """Whether answers may be told about these tools: only with a key to run them."""
    return bool(preferences.get().monid())


def _recorded(answer: Answer, tool: str) -> dict[str, Any] | None:
    return next((run for run in answer.runs if run.get("tool") == tool), None)


def _makers(kind: str) -> list[monid.Maker]:
    """The makers of one kind, asked for once and kept: a redraw or an undo never asks again."""
    kept = _listed.get(kind)
    if kept is None or time.monotonic() - kept[0] > _KEEP:
        kept = (time.monotonic(), _client().makers(kind))
        _listed[kind] = kept
    return kept[1]


async def find_makers(answer: Answer, args: dict[str, Any]) -> dict[str, Any]:
    run = _recorded(answer, "find_makers")
    if run is not None:
        return dict(run["result"])
    if not available():
        answer.notice = NO_KEY
        return {"rows": [], "count": 0, "balance": ""}
    kind = str(args.get("kind") or "model")
    makers = await asyncio.to_thread(_makers, kind)
    balance = await asyncio.to_thread(_client().balance)
    rows = [
        {
            "maker": m.id,
            "name": _called(m, makers, kind),
            "does": m.does,
            "price": m.price,
            "wait": f"{round(m.typical)} s" if m.typical else "",
        }
        for m in makers
    ]
    return {"rows": rows, "count": len(rows), "balance": monid.money(balance)}


def _called(maker: monid.Maker, makers: list[monid.Maker], kind: str) -> str:
    """A name that tells this row from the others: one company may offer several services, some without colour."""
    several = sum(1 for m in makers if m.name == maker.name) > 1
    name = f"{maker.name} {maker.endpoint.rpartition('/')[2]}" if several else maker.name
    return name if kind != "model" or maker.body.get("texture") else f"{name}, mesh only"


def _choose(client: monid.Monid, kind: str, wanted: str, words: str) -> monid.Maker:
    """The maker of the button that was pressed, with the request for these words and today's price for it."""
    makers = _makers(kind)
    listed = next((m for m in makers if m.id == wanted), None) or (
        makers[0] if makers and not wanted else None
    )
    if listed is None:
        raise monid.MonidError(
            f"No maker called '{wanted}' is on the list" if wanted else "No maker is free now"
        )
    maker = client.maker(listed.provider, listed.endpoint, kind, words)
    if maker is None:
        raise monid.MonidError(f"{listed.name} no longer takes a prompt alone")
    return maker


async def _make(
    answer: Answer, tool: str, kind: str, args: dict[str, Any], label: str
) -> tuple[Path, dict[str, Any]]:
    """Run the chosen maker and return the file it made, with who made it, for how much and how long."""
    run = _recorded(answer, tool)
    if run is not None:
        answer.making = Making(f"Playing the recorded run: {run['maker']} makes {label}")
        try:
            await asyncio.sleep(REPLAY_SECONDS)
        finally:
            stopped, answer.making = answer.making.stop.is_set(), None
        if stopped:
            raise monid.MonidError("Stopped")
        return Path(run["file"]), {
            "maker": run["maker"],
            "cost": run["cost"],
            "seconds": run["seconds"],
            "played": True,
        }

    words = " ".join(str(args.get("prompt") or "").split())
    if len(words) < 3:
        raise monid.MonidError("Say what to make in the prompt")
    making = Making(f"Asking for {label}")
    answer.making = making
    try:
        client = _client()
        maker = await asyncio.to_thread(_choose, client, kind, str(args.get("maker") or ""), words)
        limit = preferences.get().monid_limit
        if maker.cost > limit:
            raise monid.MonidError(
                f"{maker.name} costs {maker.price}, more than the {monid.money(limit)} one run may cost (Preferences)"
            )
        making.text = f"{maker.name} makes {label}"
        made = await asyncio.to_thread(client.make, maker, kind, making.stop.is_set)
        path = _folder() / f"{made.run_id or int(time.time())}{made.ending}"
        await asyncio.to_thread(monid.download, made.url, str(path))
    finally:
        answer.making = None
    return path, {"maker": made.maker, "cost": made.cost, "seconds": made.seconds, "played": False}


def _folder() -> Path:
    """Where made files are kept: the extension's own folder, so something paid for is never lost with the scene."""
    try:
        return Path(bpy.utils.extension_path_user(__package__.rpartition(".")[0], path="made", create=True))
    except (AttributeError, ValueError):
        return Path(tempfile.gettempdir())


def _tell(answer: Answer, run: dict[str, Any]) -> None:
    said = f"{run['maker']} made this in {round(run['seconds'])} s for {monid.money(run['cost'])}, through Monid."
    answer.notice = f"Recorded run. {said}" if run["played"] else said


def _receipt(run: dict[str, Any]) -> dict[str, Any]:
    return {"maker": run["maker"], "price": monid.money(run["cost"]), "seconds": round(run["seconds"])}


def _check_scene(answer: Answer, path: Path) -> None:
    if not answer.in_scene():
        raise monid.MonidError(f"The scene changed while this was made. The file is kept at {path}")


def _undo_push(message: str) -> None:
    windows = bpy.context.window_manager.windows
    try:
        if bpy.context.window is None and windows:
            with bpy.context.temp_override(window=windows[0]):
                bpy.ops.ed.undo_push(message=f"Blender Lang: {message}")
        else:
            bpy.ops.ed.undo_push(message=f"Blender Lang: {message}")
    except RuntimeError:
        pass  # no window to attach the step to (background mode, tests): the change itself stands


# ─── an object ──────────────────────────────────────────────────────────────


async def make_object(answer: Answer, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("name") or "New object")[:60]
    beside = str(args.get("next_to") or "")
    if beside and beside not in bpy.context.scene.objects:
        raise monid.MonidError(f"No object named '{beside}'")
    path, run = await _make(answer, "make_object", "model", args, name)
    _check_scene(answer, path)
    obj = place(import_model(path, name), bpy.data.objects.get(beside), float(args.get("height") or 0.0))
    _tell(answer, run)
    _undo_push(f"add {obj.name}")
    material = obj.active_material
    return {"object": obj.name, "material": material.name if material else "", **_receipt(run)}


def import_model(path: Path, name: str) -> bpy.types.Object:
    """Bring a GLB in as one mesh called ``name`` that stands on its origin, with sliders its material obeys."""
    if not hasattr(bpy.types, "IMPORT_SCENE_OT_gltf"):
        raise monid.MonidError("Turn on the glTF 2.0 add-on in Preferences to bring models in")
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    added = [obj for obj in bpy.data.objects if obj not in before]
    meshes = [obj for obj in added if obj.type == "MESH"]
    if not meshes:
        for obj in added:
            bpy.data.objects.remove(obj)
        raise monid.MonidError("The made file holds no mesh")
    for obj in meshes:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.data.transform(world)
        obj.matrix_world = Matrix.Identity(4)
    body = meshes[0]
    if len(meshes) > 1:
        with bpy.context.temp_override(active_object=body, selected_editable_objects=meshes):
            bpy.ops.object.join()
    for obj in added:
        if obj not in meshes:
            bpy.data.objects.remove(obj)
    low, high = _bounds([body])
    foot = Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z))
    body.data.transform(Matrix.Translation(-foot))
    _take_name(bpy.data.objects, body, name)
    body.data.name = name
    for slot in body.material_slots:
        if slot.material is not None:
            _take_name(bpy.data.materials, slot.material, name)
            _free_sliders(slot.material)
    for item in (body, *(slot.material for slot in body.material_slots if slot.material)):
        item["blender_lang_made"] = body.name
    return body


def _take_name(collection: Any, item: Any, name: str) -> None:
    """Give ``item`` the name the answer's controls use. Something made earlier under that name gets a number."""
    holder = collection.get(name)
    if holder is not None and holder is not item and holder.get("blender_lang_made"):
        item.name = name  # takes the next free number...
        item.name, holder.name = f"{name} ", item.name  # ...which goes to the older one
    item.name = name


def _free_sliders(material: bpy.types.Material) -> None:
    """Replace the roughness and metal maps by their average, so a Roughness slider in an answer acts on the object."""
    from .context import principled_node

    node = principled_node(material)
    if node is None:
        return
    for socket_name, channel in (("Roughness", 1), ("Metallic", 2)):
        socket = node.inputs[socket_name]
        if not socket.is_linked:
            continue
        source = socket.links[0].from_node
        image = next((n.image for n in (source, *_upstream(source)) if getattr(n, "image", None)), None)
        if image is not None and len(image.pixels):
            import numpy as np

            pixels = np.empty(len(image.pixels), dtype=np.float32)
            image.pixels.foreach_get(pixels)
            socket.default_value = float(pixels[channel :: image.channels].mean())
        material.node_tree.links.remove(socket.links[0])


def _upstream(node: bpy.types.Node) -> list[bpy.types.Node]:
    return [link.from_node for socket in node.inputs for link in socket.links]


def _bounds(objects: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    bpy.context.view_layer.update()
    corners = [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    return (
        Vector([min(c[i] for c in corners) for i in range(3)]),
        Vector([max(c[i] for c in corners) for i in range(3)]),
    )


# Where a new object may stand around its neighbour, the plainest first.
_AROUND = ((1, 0), (-1, 0), (-1, -1), (1, -1), (0, -1), (-1, 1), (1, 1), (0, 1))


def place(obj: bpy.types.Object, beside: bpy.types.Object | None, height: float) -> bpy.types.Object:
    """Give the object a real height and stand it on the same ground as ``beside``, clear of the rest and in view."""
    low, high = _bounds([obj])
    if beside is None:
        obj.scale *= (height or 1.0) / max(high.z - low.z, 1e-6)
        bpy.context.view_layer.update()
        return obj
    family = [beside, *(c for c in beside.children_recursive if c.type == "MESH")]
    near_low, near_high = _bounds(family)
    obj.scale *= (height or (near_high.z - near_low.z) * 1.1) / max(high.z - low.z, 1e-6)
    low, high = _bounds([obj])
    size, near = high - low, near_high - near_low
    middle = (near_low + near_high) / 2
    ground = near_low.z
    others = [
        _bounds([o])
        for o in bpy.context.scene.objects
        if o.type == "MESH" and o is not obj and o not in family and not o.hide_get()
    ]
    # What lies under the neighbour is the ground, not something to keep clear of.
    others = [box for box in others if box[1].z > ground + near.z * 0.1]
    gap = max(near.x, near.y) * 0.25
    view = _view()

    def score(order: int) -> tuple[bool, float, int]:
        spot = spots[order]
        box = (spot - Vector((size.x / 2, size.y / 2, 0)), spot + Vector((size.x / 2, size.y / 2, size.z)))
        taken = any(
            all(a[0][i] < b[1][i] and b[0][i] < a[1][i] for i in range(3)) for a in [box] for b in others
        )
        return taken, _hidden(view, box, [(near_low, near_high), *others]), order

    reach = Vector(((near.x + size.x) / 2 + gap, (near.y + size.y) / 2 + gap))
    spots = [Vector((middle.x + x * reach.x, middle.y + y * reach.y, ground)) for x, y in _AROUND]
    obj.location = spots[min(score(order) for order in range(len(spots)))[2]]
    bpy.context.view_layer.update()
    return obj


@dataclass(slots=True)
class _View:
    """The viewport the user looks at, and the part of it no sidebar covers."""

    region: Any
    space: Any
    left: float
    right: float


def _view() -> _View | None:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            regions = {r.type: r for r in area.regions}
            main, side = regions["WINDOW"], regions.get("UI")
            if bpy.app.background or main.width < 50:
                return None
            left, right = 0.0, float(main.width)
            if side is not None and side.width > 1 and bpy.context.preferences.system.use_region_overlap:
                if side.x > main.x + main.width / 2:
                    right = float(side.x - main.x)
                else:
                    left = float(side.x + side.width - main.x)
            return _View(main, area.spaces.active.region_3d, left, right)
    return None


def _flat(view: _View, box: tuple[Vector, Vector]) -> tuple[float, float, float, float] | None:
    """A box as the viewport shows it: left, bottom, right, top in pixels, or None when part of it is behind."""
    low, high = box
    points = []
    for x in (low.x, high.x):
        for y in (low.y, high.y):
            for z in (low.z, high.z):
                at = location_3d_to_region_2d(view.region, view.space, Vector((x, y, z)))
                if at is None:
                    return None
                points.append(at)
    return (
        min(p.x for p in points),
        min(p.y for p in points),
        max(p.x for p in points),
        max(p.y for p in points),
    )


def _hidden(view: _View | None, box: tuple[Vector, Vector], others: list[tuple[Vector, Vector]]) -> float:
    """How much of a spot the user would not see there, or would lose behind it: 0 is in plain view."""
    if view is None:
        return 0.0
    mine = _flat(view, box)
    if mine is None:
        return 10.0

    def shared(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
        return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))

    area = max(1.0, (mine[2] - mine[0]) * (mine[3] - mine[1]))
    outside = 1 - shared(mine, (view.left, 0.0, view.right, float(view.region.height))) / area
    behind = sum(shared(mine, flat) / area for flat in (_flat(view, other) for other in others) if flat)
    # Being cut off is worse than overlapping a little; tenths are enough to choose by.
    return round(2 * outside + behind, 1)


# ─── a pattern ──────────────────────────────────────────────────────────────


async def make_pattern(answer: Answer, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("material") or "")
    if name not in bpy.data.materials:
        raise monid.MonidError(f"No material named '{name}'")
    path, run = await _make(answer, "make_pattern", "image", args, f"a pattern for {name}")
    _check_scene(answer, path)
    paint(bpy.data.materials[name], path, float(args.get("scale") or 1.0))
    _tell(answer, run)
    _undo_push(f"pattern on {name}")
    return {"material": name, **_receipt(run)}


def paint(material: bpy.types.Material, path: Path, scale: float) -> None:
    """Put an image on the material's colour, wrapped from all sides, so it needs no unwrapped mesh."""
    from .context import principled_node

    node = principled_node(material)
    if node is None:
        raise monid.MonidError(f"'{material.name}' has no Principled BSDF")
    tree = material.node_tree
    for old in [n for n in tree.nodes if n.get("blender_lang_pattern")]:
        tree.nodes.remove(old)
    image = bpy.data.images.load(str(path))
    image.pack()  # the .blend keeps the pattern, wherever the file goes
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image, texture.projection, texture.projection_blend = image, "BOX", 0.2
    mapping = tree.nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (scale, scale, scale)
    place_at = tree.nodes.new("ShaderNodeTexCoord")
    for index, made in enumerate((texture, mapping, place_at)):
        made["blender_lang_pattern"] = True
        made.location = (node.location.x - 300 * (index + 1), node.location.y)
    tree.links.new(place_at.outputs["Generated"], mapping.inputs["Vector"])
    tree.links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
    tree.links.new(texture.outputs["Color"], node.inputs["Base Color"])


Tool = Callable[["Answer", dict[str, Any]], Awaitable[dict[str, Any]]]
QUERIES: dict[str, Tool] = {"find_makers": find_makers}
MUTATIONS: dict[str, Tool] = {"make_object": make_object, "make_pattern": make_pattern}
