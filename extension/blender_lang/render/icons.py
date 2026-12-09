"""Maps the icon names of OpenUI's default library (Lucide names) to Blender's own icons.

An answer may also name a Blender icon directly (``MOD_BEVEL``, ``RENDER_STILL``); any name the
running Blender does not know falls back to a neutral dot, so an unknown icon never breaks a panel.
"""

from __future__ import annotations

from functools import cache

import bpy

LUCIDE_TO_BLENDER: dict[str, str] = {
    # status
    "check": "CHECKMARK",
    "check-circle": "CHECKMARK",
    "circle-check": "CHECKMARK",
    "x": "X",
    "x-circle": "CANCEL",
    "circle-x": "CANCEL",
    "alert-triangle": "ERROR",
    "triangle-alert": "ERROR",
    "alert-circle": "ERROR",
    "circle-alert": "ERROR",
    "info": "INFO",
    "help-circle": "QUESTION",
    "circle-help": "QUESTION",
    "ban": "CANCEL",
    "shield": "LOCKED",
    "shield-check": "CHECKMARK",
    "lock": "LOCKED",
    "unlock": "UNLOCKED",
    "lock-open": "UNLOCKED",
    "eye": "HIDE_OFF",
    "eye-off": "HIDE_ON",
    "bell": "INFO",
    "flag": "BOOKMARKS",
    "star": "SOLO_ON",
    "heart": "HEART",
    "award": "SOLO_ON",
    "trophy": "SOLO_ON",
    # actions
    "plus": "ADD",
    "plus-circle": "ADD",
    "minus": "REMOVE",
    "trash": "TRASH",
    "trash-2": "TRASH",
    "edit": "GREASEPENCIL",
    "edit-2": "GREASEPENCIL",
    "pencil": "GREASEPENCIL",
    "pen": "GREASEPENCIL",
    "copy": "DUPLICATE",
    "clipboard": "COPYDOWN",
    "save": "FILE_TICK",
    "download": "IMPORT",
    "upload": "EXPORT",
    "share": "URL",
    "share-2": "URL",
    "external-link": "URL",
    "link": "LINKED",
    "unlink": "UNLINKED",
    "refresh-cw": "FILE_REFRESH",
    "refresh-ccw": "FILE_REFRESH",
    "rotate-cw": "FILE_REFRESH",
    "undo": "LOOP_BACK",
    "redo": "LOOP_FORWARDS",
    "search": "VIEWZOOM",
    "filter": "FILTER",
    "settings": "PREFERENCES",
    "sliders": "OPTIONS",
    "sliders-horizontal": "OPTIONS",
    "more-horizontal": "THREE_DOTS",
    "ellipsis": "THREE_DOTS",
    "menu": "COLLAPSEMENU",
    "maximize": "FULLSCREEN_ENTER",
    "minimize": "FULLSCREEN_EXIT",
    "zoom-in": "ZOOM_IN",
    "zoom-out": "ZOOM_OUT",
    "send": "FORWARD",
    "log-out": "QUIT",
    "power": "QUIT",
    # media and time
    "play": "PLAY",
    "pause": "PAUSE",
    "skip-forward": "FF",
    "skip-back": "REW",
    "circle-play": "PLAY",
    "clock": "TIME",
    "timer": "TIME",
    "hourglass": "TIME",
    "calendar": "TIME",
    "calendar-days": "TIME",
    "history": "RECOVER_LAST",
    "music": "SOUND",
    "volume-2": "PLAY_SOUND",
    "mic": "SPEAKER",
    "video": "FILE_MOVIE",
    "film": "FILE_MOVIE",
    "camera": "CAMERA_DATA",
    "image": "IMAGE_DATA",
    "images": "IMAGE_DATA",
    # navigation
    "arrow-up": "TRIA_UP",
    "arrow-down": "TRIA_DOWN",
    "arrow-left": "TRIA_LEFT",
    "arrow-right": "TRIA_RIGHT",
    "chevron-up": "TRIA_UP",
    "chevron-down": "TRIA_DOWN",
    "chevron-left": "TRIA_LEFT",
    "chevron-right": "TRIA_RIGHT",
    "trending-up": "TRIA_UP",
    "trending-down": "TRIA_DOWN",
    "move": "VIEW_PAN",
    "home": "HOME",
    "map": "WORLD",
    "map-pin": "PINNED",
    "pin": "PINNED",
    "compass": "ORIENTATION_GLOBAL",
    "navigation": "ORIENTATION_VIEW",
    "globe": "WORLD",
    "target": "PIVOT_CURSOR",
    "crosshair": "PIVOT_CURSOR",
    # objects and data
    "file": "FILE",
    "file-text": "FILE_TEXT",
    "files": "DOCUMENTS",
    "folder": "FILE_FOLDER",
    "folder-open": "FILE_FOLDER",
    "archive": "FILE_ARCHIVE",
    "package": "PACKAGE",
    "box": "MESH_CUBE",
    "boxes": "MESH_CUBE",
    "cube": "MESH_CUBE",
    "layers": "RENDERLAYERS",
    "layout-grid": "GRID",
    "grid": "GRID",
    "list": "LONGDISPLAY",
    "table": "SPREADSHEET",
    "database": "DISK_DRIVE",
    "server": "NETWORK_DRIVE",
    "hard-drive": "DISK_DRIVE",
    "cpu": "MEMORY",
    "memory-stick": "MEMORY",
    "monitor": "WINDOW",
    "laptop": "WINDOW",
    "smartphone": "WINDOW",
    "code": "SCRIPT",
    "terminal": "CONSOLE",
    "git-branch": "NODETREE",
    "workflow": "NODETREE",
    "network": "NODETREE",
    "tag": "TAG",
    "tags": "TAG",
    "bookmark": "BOOKMARKS",
    "key": "KEYINGSET",
    "user": "USER",
    "users": "COMMUNITY",
    "user-plus": "USER",
    "message-square": "TEXT",
    "message-circle": "TEXT",
    "mail": "TEXT",
    "phone": "SPEAKER",
    "wifi": "INTERNET",
    "wifi-off": "INTERNET_OFFLINE",
    "cloud": "INTERNET",
    "zap": "LIGHT",
    "lightbulb": "LIGHT",
    "sun": "LIGHT_SUN",
    "moon": "LIGHT_HEMI",
    "flame": "FORCE_FORCE",
    "droplet": "MATFLUID",
    "droplets": "MATFLUID",
    "wind": "FORCE_WIND",
    "leaf": "OUTLINER_OB_POINTCLOUD",
    "sparkles": "SHADERFX",
    "wand": "SHADERFX",
    "wand-2": "SHADERFX",
    "palette": "COLOR",
    "paintbrush": "BRUSH_DATA",
    "brush": "BRUSH_DATA",
    "pipette": "EYEDROPPER",
    "scissors": "MOD_BOOLEAN",
    "wrench": "TOOL_SETTINGS",
    "hammer": "TOOL_SETTINGS",
    "ruler": "DRIVER_DISTANCE",
    "activity": "GRAPH",
    "bar-chart": "SEQ_HISTOGRAM",
    "bar-chart-2": "SEQ_HISTOGRAM",
    "bar-chart-3": "SEQ_HISTOGRAM",
    "chart-bar": "SEQ_HISTOGRAM",
    "chart-column": "SEQ_HISTOGRAM",
    "line-chart": "GRAPH",
    "chart-line": "GRAPH",
    "pie-chart": "SEQ_CHROMA_SCOPE",
    "chart-pie": "SEQ_CHROMA_SCOPE",
    "gauge": "PREVIEW_RANGE",
    "dollar-sign": "FUND",
    "credit-card": "FUND",
    "wallet": "FUND",
    "shopping-cart": "FUND",
    "gift": "PACKAGE",
    "rocket": "EXPERIMENTAL",
    "flask-conical": "EXPERIMENTAL",
    "brain": "EXPERIMENTAL",
    "bot": "BLENDER",
}

# The icon a category falls back to when the exact name is unknown (the library asks models to
# pass a category for this reason).
CATEGORY_FALLBACK: dict[str, str] = {
    "status": "INFO",
    "action": "PLAY",
    "actions": "PLAY",
    "media": "FILE_MOVIE",
    "file": "FILE",
    "files": "FILE",
    "data": "SPREADSHEET",
    "chart": "GRAPH",
    "charts": "GRAPH",
    "navigation": "TRIA_RIGHT",
    "communication": "TEXT",
    "user": "USER",
    "people": "COMMUNITY",
    "commerce": "FUND",
    "finance": "FUND",
    "weather": "LIGHT_SUN",
    "nature": "WORLD",
    "time": "TIME",
    "devices": "WINDOW",
    "development": "SCRIPT",
    "design": "COLOR",
    "security": "LOCKED",
}


@cache
def blender_icons() -> frozenset[str]:
    items = bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items
    return frozenset(item.identifier for item in items)


def icon(name: object, category: object = None, default: str = "NONE") -> str:
    """A Blender icon id for an OpenUI icon name, a Blender icon name, or a category."""
    known = blender_icons()
    if isinstance(name, str) and name:
        if name in known:
            return name
        mapped = LUCIDE_TO_BLENDER.get(name.strip().lower())
        if mapped and mapped in known:
            return mapped
        upper = name.strip().upper().replace("-", "_")
        if upper in known:
            return upper
    if isinstance(category, str):
        fallback = CATEGORY_FALLBACK.get(category.strip().lower())
        if fallback and fallback in known:
            return fallback
    if isinstance(name, str) and name:
        return "DOT" if "DOT" in known else default
    return default


VARIANT_ICONS = {
    "info": "INFO",
    "success": "CHECKMARK",
    "warning": "ERROR",
    "error": "CANCEL",
    "danger": "CANCEL",
    "neutral": "DOT",
}


def variant_icon(variant: object) -> str:
    return icon(VARIANT_ICONS.get(str(variant or "neutral"), "DOT"))
