"""Native Blender properties for OpenUI form fields and ``$bindings``.

Blender draws an editable field only for an RNA property. For each field an answer declares, this
module adds a property to one registered ``PropertyGroup`` (attached to the window manager). The
property stores nothing: its ``get`` and ``set`` callbacks read and write the OpenUI runtime's state,
so the store stays the single source of truth, a value typed while the answer is still streaming
survives every re-parse, and an ``@Set`` from a button shows up in the field at once.

Properties are keyed by message, form, field name and shape (type and limits), and created outside
``draw()`` (Blender does not allow registration while drawing). A field drawn before its property
exists shows a placeholder for one redraw.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import bpy

Getter = Callable[[], Any]
Setter = Callable[[Any], None]


@dataclass(slots=True)
class FieldSpec:
    """The shape of one native field. Its identity decides which property draws it."""

    key: str  # message id, form and field name
    kind: str  # STRING | PASSWORD | FLOAT | INT | BOOL | ENUM
    label: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    items: tuple[tuple[str, str, str], ...] = ()
    subtype: str = "NONE"

    @property
    def identifier(self) -> str:
        shape = repr((self.key, self.kind, self.min, self.max, self.step, self.items, self.subtype))
        return "f_" + hashlib.sha1(shape.encode()).hexdigest()[:20]


@dataclass(slots=True)
class _Live:
    """What a property reads and writes right now (replaced on every render)."""

    spec: FieldSpec
    get: Getter
    set: Setter
    message_id: str
    enum_items: list[tuple[str, str, str, int]] = field(default_factory=list)


class BLENDERLANG_PG_fields(bpy.types.PropertyGroup):
    """Holds one dynamic property per answer field (see the module docstring)."""


_live: dict[str, _Live] = {}
_pending: dict[str, FieldSpec] = {}


def _number(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _make_property(spec: FieldSpec) -> Any:
    ident = spec.identifier

    def live() -> _Live | None:
        return _live.get(ident)

    def get_value(_self: Any) -> Any:
        current = live()
        value = current.get() if current else None
        if spec.kind in {"STRING", "PASSWORD"}:
            return "" if value is None else str(value)
        if spec.kind == "BOOL":
            return bool(value)
        if spec.kind == "INT":
            return int(_number(value, spec.min or 0))
        if spec.kind == "FLOAT":
            return _number(value, spec.min or 0.0)
        if spec.kind == "ENUM":
            if current is None:
                return 0
            for item_id, _name, _desc, number in current.enum_items:
                if item_id == value:
                    return number
            return -1
        return value

    def set_value(_self: Any, value: Any) -> None:
        current = live()
        if current is None:
            return
        if spec.kind == "ENUM":
            for item_id, _name, _desc, number in current.enum_items:
                if number == value:
                    current.set(item_id)
                    return
            return
        if spec.kind == "INT":
            value = int(value)
        elif spec.kind == "FLOAT":
            # Blender floats are single precision: 0.4 arrives as 0.4000000059604645. Seven significant
            # digits is what a float32 holds, so the state gets the number the user set.
            value = float(f"{value:.7g}")
        current.set(value)

    common: dict[str, Any] = {"name": spec.label, "get": get_value, "set": set_value}
    if spec.kind in {"STRING", "PASSWORD"}:
        return bpy.props.StringProperty(subtype="PASSWORD" if spec.kind == "PASSWORD" else "NONE", **common)
    if spec.kind == "BOOL":
        return bpy.props.BoolProperty(**common)
    if spec.kind in {"FLOAT", "INT"}:
        limits: dict[str, Any] = {}
        if spec.min is not None:
            limits["min"] = limits["soft_min"] = spec.min
        if spec.max is not None:
            limits["max"] = limits["soft_max"] = spec.max
        if spec.kind == "INT":
            limits = {k: int(v) for k, v in limits.items()}
            if spec.step:
                limits["step"] = max(1, int(spec.step))
            return bpy.props.IntProperty(
                subtype=spec.subtype if spec.subtype != "NONE" else "NONE", **limits, **common
            )
        if spec.step:
            # Blender's float step is in hundredths of a unit.
            limits["step"] = max(1, int(round(spec.step * 100)))
            limits["precision"] = max(0, min(6, len(f"{spec.step:g}".partition(".")[2])))
        return bpy.props.FloatProperty(subtype=spec.subtype, **limits, **common)
    if spec.kind == "ENUM":

        def items(_self: Any, _context: Any) -> list[tuple[str, str, str, int]]:
            current = live()
            # Blender keeps pointers into this list, so it must stay referenced (it lives in _Live).
            return current.enum_items if current else []

        return bpy.props.EnumProperty(items=items, **common)
    raise ValueError(f"unknown field kind {spec.kind}")


def bind(spec: FieldSpec, message_id: str, get: Getter, set: Setter) -> str | None:
    """Point the field's property at the current state accessors.

    Returns the property identifier to draw, or ``None`` when the property is not registered yet
    (it is created by :func:`flush` after the draw, and the panel redraws).
    """
    ident = spec.identifier
    current = _live.get(ident)
    if current is None:
        current = _live[ident] = _Live(spec=spec, get=get, set=set, message_id=message_id)
    else:
        current.get, current.set = get, set
    if spec.kind == "ENUM":
        # Same list object across draws while the items do not change.
        wanted = [(value, name, desc, index) for index, (value, name, desc) in enumerate(spec.items)]
        if current.enum_items != wanted:
            current.enum_items[:] = wanted
    if ident in BLENDERLANG_PG_fields.bl_rna.properties:
        return ident
    _pending[ident] = spec
    return None


def flush() -> bool:
    """Register the properties requested during the last draw. True when any was added."""
    added = False
    for ident, spec in list(_pending.items()):
        if ident not in BLENDERLANG_PG_fields.bl_rna.properties:
            setattr(BLENDERLANG_PG_fields, ident, _make_property(spec))
            added = True
    _pending.clear()
    return added


def release(message_id: str) -> None:
    """Remove the properties of a message that is gone."""
    for ident, current in list(_live.items()):
        if current.message_id == message_id:
            del _live[ident]
            if ident in BLENDERLANG_PG_fields.bl_rna.properties:
                delattr(BLENDERLANG_PG_fields, ident)


def owner(context: bpy.types.Context) -> Any:
    return context.window_manager.blender_lang_fields


def register() -> None:
    bpy.utils.register_class(BLENDERLANG_PG_fields)
    bpy.types.WindowManager.blender_lang_fields = bpy.props.PointerProperty(type=BLENDERLANG_PG_fields)


def unregister() -> None:
    del bpy.types.WindowManager.blender_lang_fields
    for ident in list(_live):
        if ident in BLENDERLANG_PG_fields.bl_rna.properties:
            delattr(BLENDERLANG_PG_fields, ident)
    _live.clear()
    _pending.clear()
    bpy.utils.unregister_class(BLENDERLANG_PG_fields)
