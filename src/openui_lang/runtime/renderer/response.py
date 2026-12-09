"""Response bundles: stored messages plus Cloud scripts. Port of lang-core src/runtime/renderer/response.ts."""

from __future__ import annotations

import re
from typing import Any

from ..._js import json_parse, json_stringify, locale_compare
from ...message import parse_message

_SCRIPTS = "]]>openui:scripts"
_CONTENT_LINE = re.compile(r"^\]\]>openui:content(?:\?.*)?\r?$(\n?)", re.MULTILINE)
# A scripts line without its JSON would read as a message marker; keep it in the content.
_BARE_SCRIPTS = re.compile(r"^\]\]>openui:scripts(?=\?|\r?$)", re.MULTILINE)


def _marker_index(text: str) -> int:
    """Markers inside DSL/JSON strings are ordinary content."""
    if "]]>" not in text:
        return -1
    quote = ""
    escaped = False
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == quote:
                quote = ""
        elif c == "#" or text.startswith("//", i):
            newline = text.find("\n", i)
            if newline < 0:
                return -1
            i = newline
        elif c in "\"'":
            quote = c
        elif text.startswith("]]>", i):
            return i
        i += 1
    return -1


def _read_scripts(header: str, payload: str) -> dict[str, Any] | None:
    try:
        count = json_parse(header).get("count")
        values = json_parse(payload)
        if not isinstance(values, list) or not isinstance(count, int) or isinstance(count, bool):
            return None
        if count != len(values):
            return None
        names: set[str] = set()
        for script in values:
            if (
                not isinstance(script, dict)
                or not isinstance(script.get("name"), str)
                or not script["name"]
                or not isinstance(script.get("code"), str)
                or script["name"] in names
            ):
                return None
            names.add(script["name"])
        revision = json_stringify(
            sorted(
                [{"name": s["name"], "code": s["code"]} for s in values],
                key=lambda s: _SortKey(s["name"]),
            )
        )
        return {"names": names, "revision": revision}
    except (ValueError, AttributeError, TypeError):
        return None


class _SortKey:
    """localeCompare ordering for script names."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __lt__(self, other: _SortKey) -> bool:
        return locale_compare(self.name, other.name) < 0


def parse_response_bundle(response: str | None, streaming: bool) -> dict[str, Any]:
    """Read an OpenUI Cloud response: a stored message plus its scripts section."""
    text = response or ""
    # Framed once a content line is in. A line still streaming does not count yet.
    line = _CONTENT_LINE.search(text)
    framed = line is not None and (not streaming or line.group(1) == "\n")
    parsed = parse_message(_BARE_SCRIPTS.sub(lambda m: m.group(0) + " ", text), streaming)
    program = parsed["content"]
    end = parsed["end"]

    section = False
    scripts: dict[str, Any] | None = None
    at = _marker_index(program)
    if at >= 0 and program.startswith(_SCRIPTS, at):
        section = True
        newline = program.find("\n", at)
        to = len(program)
        if newline >= 0:
            nxt = _marker_index(program[newline + 1 :])
            if nxt >= 0:
                to = newline + 1 + nxt
            scripts = _read_scripts(program[at + len(_SCRIPTS) : newline], program[newline + 1 : to])
        # The newline before the section belongs to its marker, unless the program is empty.
        before = re.sub(r"\r?\n$", "", program[:at]) if at > 0 else ""
        after = program[to:]
        program = f"{before}\n{after}" if after else before

    if not framed and not section and not end:
        return {"program": program, "scripts": set(), "complete": True, "isBundle": False}

    error = "Invalid scripts bundle" if section and scripts is None else None
    bundle: dict[str, Any] = {
        "program": program,
        "scripts": scripts["names"] if scripts else set(),
        # The end line only says the response is finished; a stored message renders without one.
        "complete": error is None and (end or not streaming or not framed),
        "isBundle": True,
    }
    if not streaming and error is not None:
        bundle["error"] = error
    if scripts and scripts["names"]:
        bundle["scriptRevision"] = scripts["revision"]
    return bundle
