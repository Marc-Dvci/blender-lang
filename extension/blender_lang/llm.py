"""Streams a chat completion from any OpenAI-compatible endpoint.

The request runs on a worker thread with the standard library only (``urllib``), so Blender never
waits on the network. Each text delta is handed to the main thread through the extension's event
loop, where the session feeds it to the OpenUI renderer.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import loop

USER_AGENT = "blender-lang/1.2.0"


@dataclass(slots=True)
class Endpoint:
    """Where answers come from: an OpenAI-compatible ``/chat/completions`` base URL."""

    base_url: str
    model: str
    api_key: str = ""
    temperature: float = 0.2
    max_tokens: int = 4096
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StreamStats:
    started: float = 0.0
    first_token: float | None = None
    finished: float | None = None
    chunks: int = 0
    characters: int = 0

    @property
    def time_to_first_token(self) -> float | None:
        return None if self.first_token is None else self.first_token - self.started

    @property
    def duration(self) -> float | None:
        return None if self.finished is None else self.finished - self.started


class Stream:
    """One streamed answer. Callbacks run on Blender's main thread."""

    def __init__(
        self,
        endpoint: Endpoint,
        messages: list[dict[str, str]],
        on_delta: Callable[[str], None],
        on_done: Callable[[StreamStats], None],
        on_error: Callable[[str], None],
    ) -> None:
        self.endpoint = endpoint
        self.messages = messages
        self.stats = StreamStats()
        self._on_delta = on_delta
        self._on_done = on_done
        self._on_error = on_error
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, name="blender-lang-stream", daemon=True)

    def start(self) -> None:
        self.stats.started = time.perf_counter()
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _request(self) -> urllib.request.Request:
        body: dict[str, Any] = {
            "model": self.endpoint.model,
            "messages": self.messages,
            "stream": True,
            "temperature": self.endpoint.temperature,
            "max_tokens": self.endpoint.max_tokens,
            **self.endpoint.extra_body,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": USER_AGENT,
        }
        if self.endpoint.api_key:
            headers["Authorization"] = f"Bearer {self.endpoint.api_key}"
        url = self.endpoint.base_url.rstrip("/") + "/chat/completions"
        return urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")

    def _run(self) -> None:
        try:
            context = ssl.create_default_context()
            with urllib.request.urlopen(self._request(), timeout=120, context=context) as response:
                for raw in response:
                    if self._cancel.is_set():
                        break
                    text = _delta_text(raw)
                    if text is _DONE:
                        break
                    if text:
                        self._deliver(text)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            loop.call_soon_threadsafe(self._on_error, http_error_message(error.code, detail))
            return
        except Exception as error:  # noqa: BLE001 - any failure ends this answer and is shown in the panel
            if not self._cancel.is_set():
                loop.call_soon_threadsafe(self._on_error, f"{type(error).__name__}: {error}")
            return
        if self._cancel.is_set():
            return
        self.stats.finished = time.perf_counter()
        loop.call_soon_threadsafe(self._on_done, self.stats)

    def _deliver(self, text: str) -> None:
        if self.stats.first_token is None:
            self.stats.first_token = time.perf_counter()
        self.stats.chunks += 1
        self.stats.characters += len(text)
        loop.call_soon_threadsafe(self._on_delta, text)


_DONE = object()


def _delta_text(raw: bytes) -> Any:
    """The text in one server-sent event line, ``_DONE`` at the end, or ``""``."""
    line = raw.decode("utf-8", "replace").strip()
    if not line.startswith("data:"):
        return ""
    payload = line[5:].strip()
    if payload == "[DONE]":
        return _DONE
    try:
        event = json.loads(payload)
    except json.JSONDecodeError:
        return ""
    if "error" in event:
        raise RuntimeError(str(event["error"])[:400])
    choices = event.get("choices") or []
    if not choices:
        return ""
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return content if isinstance(content, str) else ""


NO_KEY = (
    "No API key for this model service. Add one in Edit > Preferences > Add-ons > Blender Lang, "
    "or pick Ollama there to run a model on this machine. Replay a recorded answer to try it now."
)


def http_error_message(status: int, body: str) -> str:
    """One readable line for a failed request: the service's own message, not its JSON."""
    message = body.strip()
    try:
        data = json.loads(body)
        error = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(error, dict):
            error = error.get("message") or error
        message = str(error)
    except json.JSONDecodeError:
        pass
    message = " ".join(message.split())[:240]
    if status in (401, 403):
        return (
            f"The model service refused the key (HTTP {status}): {message} Check the key in "
            "Edit > Preferences > Add-ons > Blender Lang, or replay a recorded answer."
        )
    return f"HTTP {status}: {message}"
