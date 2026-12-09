"""The OpenUI message protocol. Port of lang-core src/message.ts."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, unquote

from ._js import UNDEFINED, is_nullish, json_parse, json_stringify

_PREFIX = "]]>openui:"
_MARKER = re.compile(r"^\]\]>openui:([a-z]+)(?:\?(.*))?$")
# A regenerated response writes its content line right after the cut-off text, with no newline
# before it. Start it on its own line so the last content wins.
_RETRY = re.compile(r"([^\n])(?=\]\]>openui:content(?:\?|\r?\n|$))")
# While streaming, hold back a mid-line `]]>openui:con` that may become a content line.
_RETRY_CUT = re.compile(r"[^\n](\]\]>[a-z:]*)$")


def _encode(s: str) -> str:
    # Same bytes as URLSearchParams.
    return quote(s, safe="-_.*").replace("%20", "+")


def _decode(s: str) -> str:
    try:
        return unquote(s.replace("+", " "), errors="strict")
    except (UnicodeDecodeError, ValueError):
        return s


def _read_attributes(query: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for pair in query.split("&"):
        eq = pair.find("=")
        key = _decode(pair if eq == -1 else pair[:eq])
        if key:
            out[key] = "" if eq == -1 else _decode(pair[eq + 1 :])
    return out


def parse_message(raw: str, streaming: bool = False) -> dict[str, Any]:
    """Split a stored message into its content, context, attributes and end flag."""
    # No marker: all content, except a streaming last line that may still become one.
    if "]]>" not in raw:
        nl = raw.rfind("\n")
        last = raw[nl + 1 :]
        held = streaming and last != "" and _PREFIX.startswith(last)
        content = re.sub(r"\r$", "", raw[: max(nl, 0)]) if held else raw
        return {"content": content, "context": None, "attributes": {}, "end": False}

    text = _RETRY.sub(r"\1\n", raw)
    cut = _RETRY_CUT.search(text) if streaming else None
    if cut and (_PREFIX + "content").startswith(cut.group(1)):
        text = text[: cut.start() + 1]
    lines = text.split("\n")
    last = lines[-1]
    held = streaming and last != "" and (last.startswith(_PREFIX) or _PREFIX.startswith(last))
    if held:
        lines.pop()

    sections: list[dict[str, Any]] = [{"kind": None, "attributes": {}, "lines": []}]

    def close() -> None:
        # The newline (and its \r) before a marker is not part of the body.
        body = sections[-1]["lines"]
        if body:
            body[-1] = re.sub(r"\r$", "", body[-1])

    end_at = -1
    for i, line in enumerate(lines):
        match = _MARKER.match(re.sub(r"\r$", "", line))
        if not match:
            sections[-1]["lines"].append(line)
            continue
        close()
        if match.group(1) == "end":
            end_at = len(sections) - 1
            if i == len(lines) - 2 and lines[i + 1] == "":
                break
            continue
        sections.append(
            {"kind": match.group(1), "attributes": _read_attributes(match.group(2) or ""), "lines": []}
        )
    if held:
        close()

    # Last content wins; text before the first marker is content only when there is none.
    kinds = [s["kind"] for s in sections]
    win = max(0, _last_index(kinds, "content"))
    ctx = _last_index(kinds, "context")
    context: Any = "\n".join(sections[ctx]["lines"]) if ctx > win else None
    if isinstance(context, str):
        try:
            context = json_parse(context)
        except ValueError:
            pass  # not JSON (yet): keep the raw text
    winner = sections[win]
    # Like context, an `end` before the winning content belongs to an earlier attempt.
    end = end_at >= win
    return {
        "content": "\n".join(winner["lines"]),
        "context": context,
        "attributes": winner["attributes"],
        "end": end,
    }


def _last_index(items: list[Any], value: Any) -> int:
    for i in range(len(items) - 1, -1, -1):
        if items[i] == value:
            return i
    return -1


def build_message(
    content: str,
    context: Any = UNDEFINED,
    attributes: dict[str, str] | None = None,
    end: bool = False,
) -> str:
    """Write a stored message with its marker lines."""
    query = "&".join(f"{_encode(k)}={_encode(v)}" for k, v in (attributes or {}).items())
    out = f"{_PREFIX}content{'?' + query if query else ''}\n{content}"
    if not is_nullish(context):
        body = context if isinstance(context, str) else json_stringify(context)
        out += f"\n{_PREFIX}context\n{body}"
    return f"{out}\n{_PREFIX}end" if end else out
