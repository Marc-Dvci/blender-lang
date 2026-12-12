"""What every component's draw function receives."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import bpy

from .. import engine
from . import fields, text

if TYPE_CHECKING:
    from ..session import Answer

_KEEP: Any = object()

# What a box takes from the width its content can use (padding on both sides and the icon column
# its labels keep), in pixels at scale 1.
BOX = 36.0
# What a collapsible sub-panel indents its body by, in pixels at scale 1.
SUBPANEL = 12.0


@dataclass(slots=True)
class DrawContext:
    """One component's place in the panel: its layout, its answer, its form and its key."""

    answer: Answer
    layout: bpy.types.UILayout
    width: float
    form: str | None = None
    key: str = "root"
    component_type: str | None = None

    def at(
        self,
        layout: bpy.types.UILayout | None = None,
        key: object = None,
        form: Any = _KEEP,
        inset: float = 0.0,
    ) -> DrawContext:
        """A context for a child: a new layout, a longer key, a form scope, or less width (inside a box)."""
        return replace(
            self,
            layout=layout if layout is not None else self.layout,
            width=self.width - inset * text.ui_scale(),
            key=f"{self.key}/{key}" if key is not None else self.key,
            form=self.form if form is _KEEP else form,
        )

    @property
    def streaming(self) -> bool:
        return self.answer.streaming

    @property
    def view(self) -> Any:
        return self.answer.view

    # ─── text ──────────────────────────────────────────────────────────────

    def label(self, value: object, icon: str = "NONE", dim: bool = False, layout: Any = None) -> None:
        text.label(layout or self.layout, text.format_value(value), self.width, icon=icon, dim=dim)

    # ─── fields ────────────────────────────────────────────────────────────

    def state(self, name: str, value: Any = None) -> engine.StateField:
        """The field ``name`` in this context's form, or the ``$binding`` passed as ``value``."""
        return engine.state_field(self.answer, self.form, name, value, self.component_type)

    def field(
        self,
        layout: bpy.types.UILayout,
        spec: fields.FieldSpec,
        state: engine.StateField,
        convert_in: Any = None,
        convert_out: Any = None,
        **draw: Any,
    ) -> None:
        """Draw a native property that reads and writes ``state``."""

        def get() -> Any:
            value = state.value
            return convert_in(value) if convert_in else value

        def put(value: Any) -> None:
            state.set(convert_out(value) if convert_out else value)
            self.answer.on_field_edit(self.form, state.name)

        ident = fields.bind(spec, self.answer.id, get, put)
        if ident is None:
            row = layout.row()
            row.enabled = False
            row.label(text=spec.label or "…")
            return
        owner = fields.owner(bpy.context)
        if spec.kind == "ENUM" and draw.pop("expand", False):
            # One button per option with its label: Blender drops the labels of an expanded enum
            # whose items and value both come from callbacks.
            # Fields work while the answer streams: OpenUI's store keeps what the user set across every re-parse.
            group = layout.column(align=True) if draw.pop("vertical", False) else layout.row(align=True)
            for value, name, _description in spec.items:
                group.prop_enum(owner, ident, value, text=name)
            return
        layout.row().prop(owner, ident, **draw)

    def field_key(self, name: str) -> str:
        return f"{self.answer.id}|{self.form or ''}|{name}"

    def field_error(self, layout: bpy.types.UILayout, name: str) -> None:
        message = self.answer.field_errors.get((self.form, name))
        if message:
            row = layout.row()
            row.alert = True
            row.label(text=message, icon="ERROR")

    # ─── actions ───────────────────────────────────────────────────────────

    def button(
        self,
        layout: bpy.types.UILayout,
        label: str,
        action: Any,
        icon: str = "NONE",
        variant: str = "primary",
        depress: bool = False,
        emboss: bool = True,
        label_for_event: str | None = None,
    ) -> None:
        """A button that runs an OpenUI action plan when pressed.

        ``label_for_event`` is the text the host receives with the event when it differs from the
        visible label (an icon-only button sends its name).
        """
        key = self.answer.register_action(self.key, label_for_event or label, self.form, action, variant)
        row = layout.row()
        # A button waits for the whole answer: its action plan may name statements still to come.
        row.enabled = not self.streaming
        op = row.operator("blender_lang.action", text=label, icon=icon, depress=depress, emboss=emboss)
        op.answer_id = self.answer.id
        op.action_key = key

    def ui_state(self, name: str, default: Any) -> Any:
        """Local, unshared UI state (the open tab, a carousel page)."""
        return self.answer.ui.get(f"{self.key}:{name}", default)

    def set_ui_state(self, name: str, value: Any) -> None:
        self.answer.ui[f"{self.key}:{name}"] = value
