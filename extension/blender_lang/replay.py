"""Recorded answers: save a streamed answer with its timing, play it back without a model.

A recording keeps every chunk the model sent and when it arrived, so a replay streams the same text
at the same pace. The extension ships recordings of its examples, which lets anyone try it with no
API key; any live answer can be saved the same way.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from typing import Any

from . import loop

EXAMPLES_DIR = Path(__file__).parent / "examples"
FORMAT = "blender-lang-recording/1"


@dataclass(slots=True)
class Recording:
    prompt: str
    chunks: list[tuple[float, str]]
    model: str = ""
    scene: str = ""
    notes: dict[str, Any] = field(default_factory=dict)
    # Edit-mode repairs that followed: {"problems": [...], "chunks": [[t, text], ...]}.
    repairs: list[dict[str, Any]] = field(default_factory=list)
    # Edits asked for afterwards: {"prompt": ..., "chunks": [[t, text], ...]}.
    followups: list[dict[str, Any]] = field(default_factory=list)
    # What makers outside Blender returned: {"tool", "result"} for a list, {"tool", "maker", "cost", "seconds", "file"}
    # for something made. Files lie beside the recording.
    runs: list[dict[str, Any]] = field(default_factory=list)

    @property
    def first_token(self) -> float | None:
        return self.chunks[0][0] if self.chunks else None

    @property
    def duration(self) -> float:
        return self.chunks[-1][0] if self.chunks else 0.0

    @property
    def text(self) -> str:
        return "".join(chunk for _, chunk in self.chunks)

    def to_json(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "prompt": self.prompt,
            "model": self.model,
            "scene": self.scene,
            "notes": self.notes,
            "chunks": [[round(t, 4), text] for t, text in self.chunks],
            "repairs": [
                {"problems": r["problems"], "chunks": [[round(t, 4), text] for t, text in r["chunks"]]}
                for r in self.repairs
            ],
            "followups": [
                {"prompt": f["prompt"], "chunks": [[round(t, 4), text] for t, text in f["chunks"]]}
                for f in self.followups
            ],
            **(
                {"runs": [{**r, "file": Path(r["file"]).name} if "file" in r else r for r in self.runs]}
                if self.runs
                else {}
            ),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Recording:
        if data.get("format") != FORMAT:
            raise ValueError(f"not a {FORMAT} file")
        return cls(
            prompt=str(data["prompt"]),
            chunks=[(float(t), str(text)) for t, text in data["chunks"]],
            model=str(data.get("model", "")),
            scene=str(data.get("scene", "")),
            notes=dict(data.get("notes") or {}),
            repairs=[
                {
                    "problems": list(r.get("problems") or []),
                    "chunks": [(float(t), str(x)) for t, x in r["chunks"]],
                }
                for r in data.get("repairs") or []
            ],
            followups=[
                {"prompt": str(f["prompt"]), "chunks": [(float(t), str(x)) for t, x in f["chunks"]]}
                for f in data.get("followups") or []
            ],
            runs=[dict(r) for r in data.get("runs") or []],
        )


def load(path: str | os.PathLike[str]) -> Recording:
    with open(path, encoding="utf-8") as handle:
        recording = Recording.from_json(json.load(handle))
    for run in recording.runs:
        if "file" in run:
            run["file"] = str(Path(path).parent / Path(run["file"]).name)
    return recording


def save(recording: Recording, path: str | os.PathLike[str]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(recording.to_json(), handle, indent=1, ensure_ascii=False)
        handle.write("\n")


def examples() -> list[tuple[str, Recording]]:
    """The recordings shipped with the extension, by file stem."""
    found = []
    for path in sorted(EXAMPLES_DIR.glob("*.json")):
        try:
            found.append((path.stem, load(path)))
        except (OSError, ValueError, KeyError):
            continue
    return found


def play_chunks(
    chunks: list[tuple[float, str]],
    on_delta: Callable[[str], None],
    on_done: Callable[[], None],
    speed: float = 1.0,
) -> list[asyncio.TimerHandle]:
    """Play each burst in file order at its recorded time, then call ``on_done``.

    Returns the scheduled calls, so Stop and Clear can cancel what has not played yet.
    """
    if speed <= 0:
        raise ValueError("speed must be positive")
    event_loop = loop.get_loop()
    start = event_loop.time()
    handles = []

    def deliver(batch: list[str]) -> None:
        for text in batch:
            on_delta(text)

    # asyncio leaves the order of callbacks with equal deadlines unspecified.
    for at, burst in groupby(chunks, key=itemgetter(0)):
        batch = [text for _, text in burst]
        handles.append(event_loop.call_at(start + at / speed, deliver, batch))
    end = chunks[-1][0] if chunks else 0.0
    handles.append(event_loop.call_at(start + end / speed + 0.01, on_done))
    return handles
