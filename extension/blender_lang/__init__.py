"""Blender Lang: AI answers drawn as native Blender panels, streamed from OpenUI Lang.

The model answers in OpenUI Lang. ``openui_lang`` (bundled as a wheel) parses and evaluates the
answer while it streams; ``render`` draws the evaluated tree with Blender's own layout calls, and
``scene`` binds controls and tools to the open scene.
"""

from __future__ import annotations

import bpy

from . import loop, preferences, session
from .render import charts, fields, images
from .render import components as _components  # noqa: F401 - registers every component's draw function
from .ui import operators, panel, pins

_CLASSES = (*preferences.classes, *operators.classes, *panel.classes)


def register() -> None:
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    fields.register()
    panel.register()
    charts.register()
    images.register()
    images.on_loaded(session.redraw)
    loop.register()
    session.register()
    pins.register()


def unregister() -> None:
    pins.unregister()
    session.unregister()
    loop.unregister()
    images.unregister()
    charts.unregister()
    panel.unregister()
    fields.unregister()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
