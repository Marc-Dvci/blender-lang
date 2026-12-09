"""Remote images for Image components, loaded off the main thread into preview icons."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import urllib.request
from typing import Any

import bpy
import bpy.utils.previews

from .. import loop

MAX_BYTES = 8 * 1024 * 1024
_previews: Any = None
_state: dict[str, str] = {}  # url -> "loading" | "ready" | "failed"
_redraw: list[Any] = []


def _cache_dir() -> str:
    path = os.path.join(tempfile.gettempdir(), "blender_lang_images")
    os.makedirs(path, exist_ok=True)
    return path


def _download(url: str, name: str) -> None:
    path = os.path.join(_cache_dir(), name)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "blender-lang/1.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("image too large")
        with open(path, "wb") as handle:
            handle.write(data)
        loop.call_soon_threadsafe(_loaded, url, name, path)
    except Exception:  # noqa: BLE001 - a missing image shows its alt text instead
        loop.call_soon_threadsafe(_failed, url)


def _loaded(url: str, name: str, path: str) -> None:
    if _previews is None:
        return
    try:
        _previews.load(name, path, "IMAGE")
        _state[url] = "ready"
    except (KeyError, RuntimeError):
        _state[url] = "failed"
    for fn in _redraw:
        fn()


def _failed(url: str) -> None:
    _state[url] = "failed"
    for fn in _redraw:
        fn()


def icon_for(url: Any) -> int | None:
    """The preview icon of ``url`` once loaded; starts the download the first time it is asked."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")) or _previews is None:
        return None
    name = hashlib.sha1(url.encode()).hexdigest()[:24]
    status = _state.get(url)
    if status == "ready" and name in _previews:
        preview = _previews[name]
        preview.icon_size  # noqa: B018 - touching it makes Blender generate the icon
        return int(preview.icon_id)
    if status is None:
        _state[url] = "loading"
        threading.Thread(target=_download, args=(url, name), daemon=True).start()
    return None


def status(url: Any) -> str:
    return _state.get(url, "loading") if isinstance(url, str) else "failed"


def draw(layout: bpy.types.UILayout, url: Any, alt: Any = "", scale: float = 6.0) -> None:
    icon = icon_for(url)
    if icon is not None:
        layout.template_icon(icon_value=icon, scale=scale)
        if alt:
            row = layout.row()
            row.active = False
            row.label(text=str(alt))
        return
    row = layout.row()
    row.active = False
    state = status(url)
    text = str(alt or url or "image")
    row.label(text=f"{text} (loading)" if state == "loading" else text, icon="IMAGE_DATA")


def on_loaded(fn: Any) -> None:
    _redraw.append(fn)


def register() -> None:
    global _previews
    _previews = bpy.utils.previews.new()


def unregister() -> None:
    global _previews
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
    _previews = None
    _state.clear()
    _redraw.clear()
