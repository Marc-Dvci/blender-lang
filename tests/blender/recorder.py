"""A stand-in for ``bpy.types.UILayout`` that records every call.

Panels only draw when Blender has a window, so tests draw components into this recorder instead and
check what was laid out: labels, properties, operators, panels and their nesting.
"""

from __future__ import annotations

from typing import Any


class OperatorProps:
    """What ``layout.operator()`` returns: accepts any property assignment."""

    def __init__(self, idname: str) -> None:
        object.__setattr__(self, "idname", idname)
        object.__setattr__(self, "values", {})

    def __setattr__(self, key: str, value: Any) -> None:
        self.values[key] = value


class Layout:
    """Records calls as nested dicts: ``{"call": name, "args": {...}, "children": [...]}``."""

    def __init__(self, kind: str = "root", args: dict[str, Any] | None = None) -> None:
        self.kind = kind
        self.args = args or {}
        self.children: list[Any] = []
        self.alert = False
        self.active = True
        self.enabled = True
        self.scale_x = 1.0
        self.scale_y = 1.0
        self.alignment = "EXPAND"
        self.use_property_split = False
        self.use_property_decorate = True
        self.ui_units_x = 0.0
        self.ui_units_y = 0.0

    def _child(self, kind: str, **args: Any) -> Layout:
        child = Layout(kind, args)
        self.children.append(child)
        return child

    def _leaf(self, kind: str, **args: Any) -> dict[str, Any]:
        leaf = {
            "call": kind,
            "args": args,
            "alert": self.alert,
            "active": self.active,
            "enabled": self.enabled,
        }
        self.children.append(leaf)
        return leaf

    # containers
    def row(self, **args: Any) -> Layout:
        return self._child("row", **args)

    def column(self, **args: Any) -> Layout:
        return self._child("column", **args)

    def box(self) -> Layout:
        return self._child("box")

    def split(self, **args: Any) -> Layout:
        return self._child("split", **args)

    def grid_flow(self, **args: Any) -> Layout:
        return self._child("grid_flow", **args)

    def column_flow(self, **args: Any) -> Layout:
        return self._child("column_flow", **args)

    def panel(self, idname: str, default_closed: bool = False) -> tuple[Layout, Layout]:
        panel = self._child("panel", idname=idname, default_closed=default_closed)
        return panel._child("header"), panel._child("body")

    # leaves
    def label(self, **args: Any) -> None:
        self._leaf("label", **args)

    def prop(self, data: Any, prop: str, **args: Any) -> None:
        self._leaf("prop", owner=type(data).__name__, prop=prop, **args)

    def prop_enum(self, data: Any, prop: str, value: str, **args: Any) -> None:
        self._leaf("prop_enum", owner=type(data).__name__, prop=prop, value=value, **args)

    def operator(self, idname: str, **args: Any) -> OperatorProps:
        props = OperatorProps(idname)
        leaf = self._leaf("operator", idname=idname, **args)
        leaf["props"] = props.values
        return props

    def operator_menu_enum(self, idname: str, prop: str, **args: Any) -> None:
        self._leaf("operator_menu_enum", idname=idname, prop=prop, **args)

    def separator(self, **args: Any) -> None:
        self._leaf("separator", **args)

    def progress(self, **args: Any) -> None:
        self._leaf("progress", **args)

    def template_icon(self, **args: Any) -> None:
        self._leaf("template_icon", **args)

    def template_preview(self, id_data: Any, **args: Any) -> None:
        self._leaf("template_preview", id=getattr(id_data, "name", None), **args)

    def template_node_inputs(self, node: Any) -> None:
        self._leaf("template_node_inputs", node=getattr(node, "name", None))

    def template_color_picker(self, data: Any, prop: str, **args: Any) -> None:
        self._leaf("template_color_picker", prop=prop, **args)

    # queries
    def walk(self) -> list[dict[str, Any]]:
        """Every leaf call, depth first."""
        out: list[dict[str, Any]] = []
        for child in self.children:
            if isinstance(child, Layout):
                out.extend(child.walk())
            else:
                out.append(child)
        return out

    def texts(self) -> list[str]:
        return [
            str(leaf["args"].get("text", ""))
            for leaf in self.walk()
            if leaf["call"] in {"label", "operator", "prop", "prop_enum", "progress"}
        ]

    def calls(self, kind: str) -> list[dict[str, Any]]:
        return [leaf for leaf in self.walk() if leaf["call"] == kind]
