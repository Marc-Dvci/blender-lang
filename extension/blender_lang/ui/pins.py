"""Pinned controls: an answer's own controls, kept as a small OpenUI program that follows the selection.

Pinning collects the controls an answer bound to the scene and writes them as a new OpenUI Lang program. A path that
named the active material or object (``materials['Mug Glaze']``) starts at ``material`` or ``object`` instead, so the
same program works on whatever is selected next. It is rendered like any answer, by the same runtime and the same draw
functions, and saved in the preferences as text. While the answer it came from lives, a control added by an edit joins
the pinned ones.
"""

from __future__ import annotations

import json
import re
from typing import Any

import bpy

from .. import checks, engine, loop, preferences
from ..render import draw as drawing
from ..render.context import DrawContext
from ..scene import paths, studio
from ..scene.nodes import principled_node
from ..session import SESSION, Answer, redraw

_ROOT = re.compile(r"""^(objects|materials)\[(['"])(.+?)\2\]""")
_seen: tuple[Any, ...] = ()
# The last answer ``available`` was asked about: its state key, its tree and the result.
_available: tuple[tuple[Any, ...], Any, bool] | None = None


def active(context: Any) -> tuple[Any, Any]:
    """The active object and its material."""
    obj = context.view_layer.objects.active if context.view_layer else None
    return obj, obj.active_material if obj is not None else None


def _follow(path: str, names: tuple[str, str]) -> str:
    """The path with the object or material it was made for replaced by the active one."""
    match = _ROOT.match(path.strip())
    if match and match.group(3) == names[match.group(1) == "materials"]:
        return match.group(1)[:-1] + path.strip()[match.end() :]
    return path.strip()


def program(answer: Answer, names: tuple[str, str]) -> str:
    """The controls of ``answer`` as an OpenUI program, or "" when it has none that the scene can show."""
    controls: dict[str, dict[str, Any]] = {}
    waiting = checks.created_names(answer.program)

    def walk(item: Any) -> None:
        if isinstance(item, list | tuple):
            for child in item:
                walk(child)
        if not engine.is_element(item):
            return
        props = item.get("props") or {}
        path = str(props.get("path") or "")
        if item.get("typeName") in {"Prop", "ColorWheel"} and path:
            try:
                paths.resolve(path)
            except paths.PathError as error:
                if error.missing not in waiting:
                    return
            controls.setdefault(_follow(path, names), props)
        for value in props.values():
            walk(value)

    walk(engine.root(answer.tree))
    if not controls:
        return ""
    lines = [f'root = Card([{", ".join(f"c{i + 1}" for i in range(len(controls)))}], "clear")']
    for index, (path, props) in enumerate(controls.items(), start=1):
        # A colour wheel becomes its colour field: pinned controls stay a few rows high.
        values = [path, str(props.get("label") or ""), bool(props.get("slider")), bool(props.get("expand"))]
        lines.append(f"c{index} = Prop({', '.join(json.dumps(v, ensure_ascii=False) for v in values)})")
    return "\n".join(lines)


def names_of(context: Any) -> tuple[str, str]:
    obj, material = active(context)
    return (obj.name if obj else "", material.name if material else "")


def available(context: Any, answer: Answer) -> bool:
    """Whether this answer has controls to pin that are not pinned already.

    The panel asks on every redraw, so the last answer is kept with the state it was computed for.
    """
    global _available
    if SESSION.pin_source == answer.id or not answer.in_scene():
        return False
    names = names_of(context)
    key = (
        answer.id,
        id(answer.tree),
        len(answer.text),
        len(answer.base_program or ""),
        names,
        SESSION.pin_source,
    )
    if _available is not None and _available[0] == key:
        return _available[2]
    result = bool(program(answer, names))
    # The tree is held too, so its id cannot be reused by a newer tree while this entry is kept.
    _available = (key, answer.tree, result)
    return result


def show(text: str) -> None:
    """Render a pinned program, or remove it when it is empty."""
    if SESSION.pin is not None:
        engine.dispose(SESSION.pin)
    SESSION.pin = None
    if text:
        SESSION.pin = Answer(prompt="Pinned controls", text=text, streaming=False)
        SESSION.pin.update()


def pin(context: Any, answer: Answer) -> bool:
    global _seen
    names = names_of(context)
    text = program(answer, names)
    if not text:
        return False
    _save(context, text)
    SESSION.pin_source, SESSION.pin_names, SESSION.pin_enabled = answer.id, names, True
    _seen = ()
    return True


def remove(context: Any) -> None:
    _save(context, "")
    SESSION.pin_source, SESSION.pin_enabled = "", False


def _save(context: Any, text: str) -> None:
    preferences.get(context).pinned_program = text
    context.preferences.is_dirty = True
    show(text)


def tick() -> bool:
    """After every loop step: show what the preferences hold, and take in what the source answer gained."""
    global _seen
    saved = preferences.get().pinned_program
    if saved != (SESSION.pin.text if SESSION.pin else ""):
        show(saved)
        redraw()
    source = SESSION.find(SESSION.pin_source) if SESSION.pin_source else None
    if source is None or not source.in_scene():
        return False
    state = (source.id, len(source.text), len(source.base_program or ""), source.streaming)
    if state != _seen:
        _seen = state
        text = program(source, SESSION.pin_names)
        if text and text != saved:
            _save(bpy.context, text)
            redraw()
    return False


def draw(context: Any, layout: Any, width: float) -> None:
    answer = SESSION.pin
    if answer is None:
        return
    box = layout.box()
    row = box.row()
    row.label(text="Pinned controls", icon="PINNED")
    row.operator("blender_lang.pin", text="", icon="X").remove = True
    if studio.is_studio(context.scene):
        row = box.row(align=True)
        for obj in context.scene.objects:
            if obj.get("blender_lang_role") in ("Mug", "Clay Sculpt"):
                row.operator("blender_lang.select_object", text=obj.name).name = obj.name
    obj, material = active(context)
    if '"material.' in answer.text:
        if principled_node(material) is None:
            box.label(text="Select an object with a Principled material", icon="INFO")
            return
        box.label(text=f"{obj.name} / {material.name}", icon="MATERIAL")
        if material.users > 1:
            box.label(text=f"Shared material ({material.users} users)", icon="LINKED")
    elif '"object.' in answer.text:
        if obj is None:
            box.label(text="Select an object", icon="INFO")
            return
        box.label(text=obj.name, icon="OBJECT_DATA")
    if not SESSION.pin_enabled:
        box.operator("blender_lang.pin", text="Enable controls for this file", icon="UNLOCKED")
    column = box.column()
    column.enabled = SESSION.pin_enabled
    drawing.draw_value(DrawContext(answer=answer, layout=column, width=width), engine.root(answer.tree))


def register() -> None:
    loop.add_tick_hook(tick)


def unregister() -> None:
    loop.remove_tick_hook(tick)
    show("")
