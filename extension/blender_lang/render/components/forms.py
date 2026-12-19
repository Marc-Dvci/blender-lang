"""Form components. Every field is a native Blender property bound to OpenUI state (``fields.py``)."""

from __future__ import annotations

import datetime
import re
from typing import Any

import bpy

from ... import engine
from .. import fields, icons, images
from ..context import DrawContext
from ..draw import component, draw_value
from . import common

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_date(text: str) -> bool:
    """A real calendar day written YYYY-MM-DD: 2026-02-30 and 2026-99-99 are not."""
    if not _DATE.match(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _register(
    ctx: DrawContext, name: str, rules: Any, state: engine.StateField, per_number: bool = False
) -> None:
    """Register the field's rules for the form's submit. ``per_number`` checks each number of a slider."""
    if rules and not ctx.streaming:
        if per_number:
            ctx.answer.register_validator(
                ctx.form, name, rules, lambda: engine.slider_value_to_validate(state.value, rules)
            )
        else:
            ctx.answer.register_validator(ctx.form, name, rules, lambda: state.value)


def _choices(
    items: list[dict[str, Any]], value_key: str = "value", label_key: str = "label"
) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (
            str(i.get(value_key, "")),
            str(i.get(label_key) or i.get("title") or i.get(value_key, "")),
            str(i.get("description") or i.get("subtitle") or ""),
        )
        for i in items
        if i.get(value_key) is not None
    )


@component("Form")
def form(ctx: DrawContext, p: dict[str, Any]) -> None:
    name = str(p.get("name") or "form")
    inner = ctx.at(form=name, key=f"form:{name}")
    col = ctx.layout.column()
    for index, control in enumerate(p.get("fields") or p.get("children") or []):
        if index:
            col.separator(factor=0.5)
        draw_value(inner.at(layout=col, key=index), control)
    if p.get("buttons") is not None:
        col.separator()
        draw_value(inner.at(layout=col, key="buttons"), p["buttons"])


@component("FormControl")
def form_control(ctx: DrawContext, p: dict[str, Any]) -> None:
    col = ctx.layout.column(align=True)
    if p.get("label"):
        col.label(text=str(p["label"]))
    draw_value(ctx.at(layout=col, key="input"), p.get("input"))
    if p.get("hint"):
        ctx.at(layout=col).label(p["hint"], dim=True)
    name = common.props(p.get("input")).get("name")
    if name:
        ctx.field_error(col, str(name))


@component("Input", "TextArea")
def text_input(ctx: DrawContext, p: dict[str, Any]) -> None:
    name = str(p.get("name") or "input")
    state = ctx.state(name, p.get("value"))
    _register(ctx, name, p.get("rules"), state)
    kind = "PASSWORD" if p.get("type") == "password" else "STRING"
    spec = fields.FieldSpec(key=ctx.field_key(name), kind=kind)
    col = ctx.layout.column(align=True)
    draw: dict[str, Any] = {"text": ""}
    if _HAS_PLACEHOLDER and p.get("placeholder"):
        draw["placeholder"] = str(p["placeholder"])
    ctx.field(col, spec, state, **draw)
    if not _HAS_PLACEHOLDER and p.get("placeholder") and not state.value:
        hint = col.row()
        hint.active = False
        hint.label(text=str(p["placeholder"]))


@component("Select")
def select(ctx: DrawContext, p: dict[str, Any]) -> None:
    name = str(p.get("name") or "select")
    state = ctx.state(name, p.get("value"))
    _register(ctx, name, p.get("rules"), state)
    items = _choices(common.items_of(p.get("items"), "SelectItem"))
    if not items:
        return
    spec = fields.FieldSpec(key=ctx.field_key(name), kind="ENUM", items=items)
    row = ctx.layout.row()
    if p.get("size") == "large":
        row.scale_y = 1.3
    ctx.field(row, spec, state, text="")
    if not state.value and p.get("placeholder"):
        hint = ctx.layout.row()
        hint.active = False
        hint.label(text=str(p["placeholder"]))


@component("SelectItem")
def select_item(ctx: DrawContext, p: dict[str, Any]) -> None:
    ctx.label(p.get("label") or p.get("value"), icon="DOT")


@component("DatePicker")
def date_picker(ctx: DrawContext, p: dict[str, Any]) -> None:
    name = str(p.get("name") or "date")
    state = ctx.state(name, p.get("value"))
    _register(ctx, name, p.get("rules"), state)
    col = ctx.layout.column(align=True)
    if p.get("mode") == "range":
        for part in ("from", "to"):
            part_state = engine.LocalState(
                f"{name}.{part}",
                lambda part=part: (state.value or {}).get(part, "") if isinstance(state.value, dict) else "",
                lambda v, part=part: state.set(
                    {**(state.value if isinstance(state.value, dict) else {}), part: v}
                ),
            )
            spec = fields.FieldSpec(key=ctx.field_key(f"{name}.{part}"), kind="STRING", label=part.title())
            ctx.field(col, spec, part_state, text=part.title())
    else:
        spec = fields.FieldSpec(key=ctx.field_key(name), kind="STRING")
        options: dict[str, Any] = {"text": ""}
        if _HAS_PLACEHOLDER:
            options["placeholder"] = "YYYY-MM-DD"
        ctx.field(col, spec, state, **options)
    value = state.value
    texts = list(value.values()) if isinstance(value, dict) else [value]
    if any(isinstance(t, str) and t and not _is_date(t) for t in texts):
        warn = col.row()
        warn.alert = True
        warn.label(text="Use YYYY-MM-DD", icon="ERROR")


@component("Slider")
def slider(ctx: DrawContext, p: dict[str, Any]) -> None:
    name = str(p.get("name") or "slider")
    low = float(p.get("min") if isinstance(p.get("min"), int | float) else 0)
    high = float(p.get("max") if isinstance(p.get("max"), int | float) else 100)
    step = p.get("step") if isinstance(p.get("step"), int | float) else None
    default = p.get("defaultValue") if isinstance(p.get("defaultValue"), list) else [low]
    state = ctx.state(name, p.get("value"))
    engine.apply_default(ctx.answer, ctx.form, name, "slider", default)
    _register(ctx, name, p.get("rules"), state, per_number=True)
    discrete = p.get("variant") == "discrete" and (step is None or float(step).is_integer())
    kind = "INT" if discrete else "FLOAT"
    col = ctx.layout.column(align=True)
    if p.get("label"):
        col.label(text=str(p["label"]))
    count = 2 if isinstance(default, list) and len(default) == 2 else 1
    for index in range(count):

        def get(index: int = index) -> Any:
            value = state.value if isinstance(state.value, list) else default
            return value[index] if index < len(value) else low

        def put(v: Any, index: int = index) -> None:
            value = list(state.value if isinstance(state.value, list) else default)
            while len(value) <= index:
                value.append(low)
            value[index] = v
            state.set(value)

        spec = fields.FieldSpec(
            key=ctx.field_key(f"{name}[{index}]"), kind=kind, min=low, max=high, step=step
        )
        ctx.field(
            col,
            spec,
            engine.LocalState(name, get, put),
            text=("From" if index == 0 else "To") if count == 2 else "",
            slider=True,
        )


def _bool_group(ctx: DrawContext, p: dict[str, Any], item_type: str, toggle: bool) -> None:
    name = str(p.get("name") or "group")
    state = ctx.state(name, p.get("value"))
    items = common.items_of(p.get("items"), item_type)
    defaults = {str(i.get("name")): bool(i.get("defaultChecked")) for i in items if i.get("name")}
    engine.apply_default(ctx.answer, ctx.form, name, item_type.lower(), defaults)
    _register(ctx, name, p.get("rules"), state)
    box = ctx.layout.box().column() if p.get("variant") in {"card", "sunk"} else ctx.layout.column(align=True)
    for item in items:
        key = str(item.get("name") or item.get("label") or "")

        def get(key: str = key) -> Any:
            value = state.value if isinstance(state.value, dict) else defaults
            return bool(value.get(key))

        def put(v: Any, key: str = key) -> None:
            state.set({**(state.value if isinstance(state.value, dict) else defaults), key: bool(v)})

        spec = fields.FieldSpec(
            key=ctx.field_key(f"{name}.{key}"), kind="BOOL", label=str(item.get("label") or key)
        )
        ctx.field(box, spec, engine.LocalState(name, get, put), toggle=toggle)
        if item.get("description"):
            ctx.at(layout=box).label(item["description"], icon="BLANK1", dim=True)


@component("CheckBoxGroup")
def checkbox_group(ctx: DrawContext, p: dict[str, Any]) -> None:
    _bool_group(ctx, p, "CheckBoxItem", toggle=False)


@component("SwitchGroup")
def switch_group(ctx: DrawContext, p: dict[str, Any]) -> None:
    _bool_group(ctx, p, "SwitchItem", toggle=False)


@component("CheckBoxItem", "SwitchItem", "RadioItem", "ChipItem", "OptionCard")
def choice_item(ctx: DrawContext, p: dict[str, Any]) -> None:
    ctx.label(p.get("label") or p.get("title") or p.get("value") or "", icon="DOT")


@component("RadioGroup")
def radio_group(ctx: DrawContext, p: dict[str, Any]) -> None:
    name = str(p.get("name") or "radio")
    state = ctx.state(name, p.get("value"))
    if p.get("defaultValue") is not None:
        engine.apply_default(ctx.answer, ctx.form, name, "radio", p["defaultValue"])
    _register(ctx, name, p.get("rules"), state)
    items = _choices(common.items_of(p.get("items"), "RadioItem"))
    if not items:
        return
    spec = fields.FieldSpec(key=ctx.field_key(name), kind="ENUM", items=items)
    ctx.field(ctx.layout.column(), spec, state, expand=True, vertical=True)


def _multi_choice(ctx: DrawContext, p: dict[str, Any], item_type: str, draw_item: Any) -> None:
    name = str(p.get("name") or "choice")
    state = ctx.state(name, p.get("value"))
    multiple = p.get("type") == "multiple"
    default = p.get("defaultValue")
    if default is not None:
        engine.apply_default(ctx.answer, ctx.form, name, item_type.lower(), default)
    _register(ctx, name, p.get("rules"), state)
    items = common.items_of(p.get("items"), item_type)
    grid = ctx.layout.grid_flow(row_major=True, columns=0, even_columns=True, align=item_type == "ChipItem")
    for item in items:
        value = str(item.get("value", ""))

        def get(value: str = value) -> Any:
            current = state.value
            return value in current if isinstance(current, list) else current == value

        def put(on: Any, value: str = value) -> None:
            current = state.value
            if multiple:
                chosen = [v for v in (current if isinstance(current, list) else []) if v != value]
                state.set(chosen + [value] if on else chosen)
            else:
                state.set(value if on else None)

        spec = fields.FieldSpec(
            key=ctx.field_key(f"{name}={value}"),
            kind="BOOL",
            label=str(item.get("label") or item.get("title") or value),
        )
        draw_item(ctx, grid, item, spec, engine.LocalState(name, get, put))


def _chip(
    ctx: DrawContext, layout: Any, item: dict[str, Any], spec: fields.FieldSpec, state: engine.LocalState
) -> None:
    icon_name = common.props(item.get("icon")).get("name") if item.get("icon") else None
    cell = layout.row(align=True)
    cell.enabled = not item.get("disabled")
    ctx.field(cell, spec, state, toggle=True, icon=icons.icon(icon_name) if icon_name else "NONE")


def _option_card(
    ctx: DrawContext, layout: Any, item: dict[str, Any], spec: fields.FieldSpec, state: engine.LocalState
) -> None:
    box = layout.box().column(align=True)
    box.enabled = not item.get("disabled")
    top = item.get("topContent")
    if common.is_type(top, "Icon"):
        icon_props = common.props(top)
        spec_icon = icons.icon(icon_props.get("name"), icon_props.get("category"))
    else:
        spec_icon = "NONE"
        if common.is_type(top, "Image"):
            images.draw(box, common.props(top).get("src"), "", scale=3.0)
    row = box.row()
    row.scale_y = 1.4
    ctx.field(row, spec, state, toggle=True, icon=spec_icon)
    if item.get("subtitle"):
        ctx.at(layout=box).label(item["subtitle"], dim=True)


@component("Chips")
def chips(ctx: DrawContext, p: dict[str, Any]) -> None:
    _multi_choice(ctx, p, "ChipItem", _chip)


@component("OptionCards")
def option_cards(ctx: DrawContext, p: dict[str, Any]) -> None:
    _multi_choice(ctx, p, "OptionCard", _option_card)


_HAS_PLACEHOLDER = "placeholder" in {
    prm.identifier for prm in bpy.types.UILayout.bl_rna.functions["prop"].parameters
}
