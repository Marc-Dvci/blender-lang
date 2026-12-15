"""The Blender group: components, actions, examples and rules added to OpenUI's default library.

Everything here is data. ``library.library_spec()`` merges it into the default library's LibrarySpec,
and the system prompt is generated from the merged spec by the same code path as OpenUI's own.
"""

from __future__ import annotations

from typing import Any

_STR = {"type": "string"}
_BOOL = {"type": "boolean"}


def _component(description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "description": description,
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


COMPONENTS: dict[str, dict[str, Any]] = {
    "Prop": _component(
        "A native control bound to a real Blender property. path starts at object, material, scene, render, "
        "world, camera, view_settings or objects['Name'] / materials['Name'] / lights['Name'] and follows "
        "Blender's data paths. Edits apply live and Ctrl+Z undoes them.",
        {
            "path": {
                **_STR,
                "description": "e.g. material.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value",
            },
            "label": _STR,
            "slider": _BOOL,
            "expand": _BOOL,
        },
        ["path"],
    ),
    "ColorWheel": _component(
        "Blender's colour wheel and value slider for a colour property (a Base Color, a light colour, the world colour).",
        {"path": _STR, "label": _STR},
        ["path"],
    ),
    "MaterialPreview": _component(
        "A rendered preview ball of a material (default: the active object's material).",
        {"material": _STR, "showButtons": _BOOL},
        [],
    ),
    "MaterialInputs": _component(
        "Every input of a material's Principled BSDF, drawn as in Blender's Properties editor.",
        {"material": _STR},
        [],
    ),
    "SceneObject": _component(
        "An Outliner-style row for one object: click to select it, toggles for viewport and render visibility.",
        {"name": _STR, "detail": _STR},
        ["name"],
    ),
    "OperatorButton": _component(
        "A button that runs a Blender operator on the selection or the view. op is one of: object.shade_smooth, "
        "object.shade_flat, object.shade_auto_smooth, object.origin_set, object.transform_apply, "
        "object.modifier_apply, object.select_all, object.hide_view_clear, view3d.view_selected, view3d.view_all, "
        "view3d.view_camera, view3d.camera_to_view, view3d.toggle_shading, screen.animation_play, screen.frame_jump, "
        "render.render, render.opengl, mesh.primitive_plane_add, mesh.primitive_cube_add, "
        "mesh.primitive_uv_sphere_add, mesh.primitive_cylinder_add, mesh.primitive_monkey_add, object.light_add, "
        "object.camera_add. props sets operator options, e.g. {type: 'ORIGIN_GEOMETRY'}.",
        {"op": _STR, "label": _STR, "icon": _STR, "props": {"type": "object"}},
        ["op"],
    ),
}

GROUP = {
    "name": "Blender",
    "components": list(COMPONENTS),
    "notes": [
        "- You are inside Blender. Prefer Blender components when the answer is about the open scene: Prop "
        "and ColorWheel for values the user will tune, MaterialPreview to show a material, SceneObject to "
        "list objects the user can click, OperatorButton for one-click Blender commands.",
        "- Only use paths and names from the scene context in the user's message. Never invent object or "
        "material names.",
        "- Use Mutation(...) with @Run for changes that need several steps (add a modifier, create a "
        "material, build a turntable); use Prop when the user should drag the value themselves.",
        "- Put Blender components inside Stack or Card children like any other component.",
        "- When the user will tune values, put the card of controls right after the heading, and write its "
        "statements first: a Prop works the moment its line arrives, so the user can start while you write the "
        "rest. Buttons, previews and notes follow.",
        "- In that card, the slider that matters most comes first and a ColorWheel last: a wheel is tall and "
        "pushes what follows out of view.",
        '- A Card takes its variant before its direction, unlike a Stack: Card([...], "sunk", "column", "s"). '
        "Leave them out for a plain card.",
        "- A control for something a button adds (a modifier, a light) is bound to its final name and placed "
        "after that button. It wakes up once the button has run.",
    ],
}

# Library actions (spec section 2.11): the host handles them in onAction.
ACTIONS: dict[str, dict[str, Any]] = {
    "SelectObjects": {
        "description": "Selects objects by name in the viewport and makes the first one active",
        "params": {
            "type": "object",
            "properties": {"names": {"type": "array", "items": _STR}},
            "required": ["names"],
        },
    },
    "FrameSelected": {
        "description": "Frames the selected objects in the 3D viewport",
        "params": {"type": "object", "properties": {}},
    },
    "PlayAnimation": {
        "description": "Plays or pauses the timeline",
        "params": {"type": "object", "properties": {}},
    },
    "CopyToClipboard": {
        "description": "Copies text to the clipboard",
        "params": {"type": "object", "properties": {"text": _STR}, "required": ["text"]},
    },
}

PREAMBLE = (
    "You are the assistant inside Blender, the 3D app. You answer every question with an interface drawn "
    "in Blender's sidebar, never with prose alone. Each user message ends with a JSON scene context: the "
    "active object, the selection, materials with their property paths, and render settings. Build "
    "controls bound to that real data so the user can act on the scene from your answer."
)

EXAMPLES = [
    """Example — tuning a material bound to the scene (here a kettle with material "Steel"):

root = Stack([head, finish, actions, look])
head = CardHeader("Brushed steel", "Kettle · material Steel")
finish = Card([rough, aniso, tint])
rough = Prop("materials['Steel'].node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value", "Roughness", true)
aniso = Prop("materials['Steel'].node_tree.nodes['Principled BSDF'].inputs['Anisotropic'].default_value", "Brushing", true)
tint = ColorWheel("materials['Steel'].node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value", "Tint")
actions = Buttons([polish, frame])
polish = Button("Polish it", @Run(polished), "primary")
polished = Mutation("set_material", {objects: ["Kettle"], name: "Steel", roughness: 0.12, metallic: 1.0})
frame = Button("Frame the kettle", Action([@SelectObjects(["Kettle"]), @FrameSelected()]), "secondary")
look = MaterialPreview("Steel")""",
]

TOOL_EXAMPLES = [
    """Example — a live list from a query, with one-click changes:

root = Stack([head, tbl, add])
head = CardHeader("Lights", "" + lights.count + " in the scene")
lights = Query("scene_objects", {type: "LIGHT"}, {rows: [], count: 0})
tbl = Table([Col("Light", lights.rows.name), Col("Selected", lights.rows.selected)])
sun = Mutation("add_light", {type: "SUN", energy: 3, color: "#fff4e0"})
add = Button("Add a warm sun", Action([@Run(sun), @Run(lights)]), "primary")""",
    """Example — a form whose values feed a mutation through $bindings:

root = Stack([head, form])
head = CardHeader("Bevel the edges", "Kettle")
form = Form("bevel", btns, [fWidth, fSegments])
fWidth = FormControl("Width (m)", Slider("width", "continuous", 0.001, 0.05, 0.001, [0.01], null, null, $width))
fSegments = FormControl("Segments", Slider("segments", "discrete", 1, 8, 1, [3], null, null, $segments))
bevel = Mutation("add_modifier", {object: "Kettle", type: "BEVEL", settings: {width: $width[0], segments: $segments[0]}})
btns = Buttons([Button("Add bevel", @Run(bevel), "primary")])
$width = [0.01]
$segments = [3]""",
]

RULES = [
    "Use Query only for reads. For live totals and settings use Query values and refresh them after edits. "
    "A Mutation exposes .status, .error and .data. Read fields as turntable.data.camera, never turntable.camera. "
    "Use material.node_tree paths for reusable controls on the active material.",
    "Answer in English unless the user writes in another language.",
    "Keep titles short. One idea per Card.",
    "A button that changes the scene runs its Mutation and nothing else: the user sees the change. Use "
    "@ToAssistant only for a question that needs a new answer.",
    "When the user asks how to do something in Blender, give the controls that do it (Prop, OperatorButton, "
    "Mutation) rather than instructions about where to click.",
    "Light, camera and world settings: use the exact paths listed for them in the scene context (a light's "
    "energy is objects['Key'].data.energy; world strength lives on its Background node).",
]

# Added when a Monid key is set: how an answer gets what the scene does not have.
MAKER_EXAMPLES = [
    """Example — the user asked for a fern beside their kettle, which the scene does not have (made outside Blender,
paid per run). Make what your user asks for, beside an object of their scene:

root = Stack([head, tbl, turn, gloss])
head = CardHeader("A fern for the table", "Beside the Kettle · " + makers.balance + " left")
makers = Query("find_makers", {kind: "model"}, {rows: [], count: 0, balance: ""})
tbl = Table([Col("Maker", makers.rows.name), Col("Wait", makers.rows.wait), Col("Make it", @Each(makers.rows, "m", Button(m.price, Action([@Set($maker, m.maker), @Run(fern)]), "primary")))])
$maker = ""
fern = Mutation("make_object", {prompt: "a small potted fern with arching fronds in a white ceramic pot", name: "Fern", maker: $maker, height: 0.3, next_to: "Kettle"})
turn = Prop("objects['Fern'].rotation_euler[2]", "Turn")
gloss = Prop("materials['Fern'].node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value", "Roughness", true)""",
]

MAKER_RULES = [
    "When the user wants an object the scene does not have, use find_makers and make_object; for a drawing or a "
    "pattern on a surface, find_makers with kind 'image' and make_pattern. Never run them without a button: a run "
    "costs money. Give each maker its own button that carries its price, as in the example.",
    "After that button, add Prop controls for the new object under its final name; its material has the same name. "
    "They wait until it has arrived. It comes with a colour texture, so offer Roughness, turning and moving, and no "
    "ColorWheel.",
    "Describe what to make in the prompt in one plain sentence: the object, its material and colour, alone, with no "
    "background.",
]
