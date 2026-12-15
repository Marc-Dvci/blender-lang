"""The conversation in the sidebar: questions, streamed answers, and what their buttons do.

Each answer owns one OpenUI renderer runtime (through ``engine``). Streamed text goes into it chunk
by chunk; the panel draws its latest tree on every redraw. Button presses run the answer's action
plans on the extension's event loop; ``@ToAssistant`` steps come back here as new questions, with
the form state as context, and edit-mode refinements patch the answer in place.
"""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import bpy

from . import checks, engine, llm, loop, preferences, replay
from .render import fields
from .scene import context as scene_context
from .scene import makers

_ids = itertools.count(1)

# Edit-mode rounds an answer may use to fix problems found when it ends.
MAX_REPAIRS = 2


def scene_id() -> Any:
    scene = bpy.context.scene
    return getattr(scene, "session_uid", getattr(scene, "name_full", None))


@dataclass(slots=True)
class ActionEntry:
    label: str
    form: str | None
    action: Any
    variant: str


@dataclass
class Answer:
    """One question and its streamed, rendered answer."""

    prompt: str
    id: str = field(default_factory=lambda: f"a{next(_ids)}")
    scene_key: Any = field(default_factory=scene_id)
    text: str = ""
    streaming: bool = True
    error: str | None = None
    notice: str | None = None  # something the answer asked for that the panel could not do
    base_program: str | None = None  # set when this answer is an edit of an earlier one
    stats: llm.StreamStats | None = None
    created: float = field(default_factory=time.time)
    ui: dict[str, Any] = field(default_factory=dict)
    field_errors: dict[tuple[str | None, str], str] = field(default_factory=dict)
    render_errors: dict[str, str] = field(default_factory=dict)
    tree: Any = None
    view: Any = None
    stream: llm.Stream | None = None
    replay_timers: list[Any] = field(default_factory=list)  # the chunks of a replay not played yet
    request: str = ""  # what was sent with the question (scene context included), reused by repairs
    recording: list[tuple[float, str]] = field(default_factory=list)
    repairs: list[dict[str, Any]] = field(default_factory=list)
    followups: list[dict[str, Any]] = field(default_factory=list)  # recorded edits this answer can still play
    edits: list[str] = field(default_factory=list)  # the questions whose edits are merged into it
    runs: list[dict[str, Any]] = field(default_factory=list)  # recorded runs of the makers, for a replay
    making: makers.Making | None = None  # the maker at work for this answer
    _actions: dict[str, ActionEntry] = field(default_factory=dict)
    _callbacks: dict[str, Callable[[], None]] = field(default_factory=dict)
    _validators: dict[tuple[str | None, str], tuple[Any, Callable[[], Any]]] = field(default_factory=dict)
    _runtime: Any = None
    _dirty: bool = True
    _merged: tuple[str, str, str] | None = None  # the base, the edit and the program they make

    # ─── rendering ─────────────────────────────────────────────────────────

    @property
    def program(self) -> str:
        """The program the renderer sees: the streamed text, or the earlier answer with it merged in."""
        if self.base_program is None:
            return self.text
        # Read several times a redraw, so the merge is kept until one of its two texts changes.
        if self._merged is None or self._merged[:2] != (self.base_program, self.text):
            self._merged = (self.base_program, self.text, engine.merge(self.base_program, self.text))
        return self._merged[2]

    def update(self) -> None:
        """Render the latest text (called after chunks arrive and when state changes)."""
        if self._runtime is None:
            self._runtime = engine.new_runtime(self, on_change=self.mark_dirty)
        self.tree, self.view = engine.render(self._runtime, self.program, self.streaming)
        if self._validators or self.field_errors:  # nothing to forget while an answer first streams in
            self._forget_fields_gone(engine.field_names(self.tree))
        self._dirty = False

    def _forget_fields_gone(self, present: set[tuple[str | None, str]]) -> None:
        """Drop the rules of fields an edit removed or left without rules (a collapsed panel keeps its fields)."""
        for key in [key for key in self._validators if key not in present]:
            del self._validators[key]
        for key in [key for key in self.field_errors if key not in present]:
            del self.field_errors[key]

    def mark_dirty(self) -> None:
        self._dirty = True

    @property
    def dirty(self) -> bool:
        return self._dirty

    @property
    def statement_count(self) -> int:
        return engine.statement_count(self.tree)

    def errors(self) -> list[dict[str, Any]]:
        return engine.errors(self._runtime) if self._runtime is not None else []

    # ─── registries filled during draw ─────────────────────────────────────

    def register_action(self, key: str, label: str, form: str | None, action: Any, variant: str) -> str:
        self._actions[key] = ActionEntry(label=label, form=form, action=action, variant=variant)
        return key

    def register_callback(self, key: str, fn: Callable[[], None]) -> str:
        self._callbacks[key] = fn
        return key

    def register_validator(self, form: str | None, name: str, rules: Any, get: Callable[[], Any]) -> None:
        self._validators[(form, name)] = (rules, get)

    def report_render_error(self, key: str, component: str, error: Exception, trace: str) -> None:
        self.render_errors[key] = f"{component}: {error}"

    def on_field_edit(self, form: str | None, name: str) -> None:
        self.field_errors.pop((form, name), None)

    # ─── interactions ──────────────────────────────────────────────────────

    def run_callback(self, key: str) -> None:
        fn = self._callbacks.get(key)
        if fn is not None and self.in_scene():
            fn()
            self.mark_dirty()

    def validate_form(self, form: str | None) -> bool:
        """Check every field of ``form`` that declared rules; failing fields show their message."""
        ok = True
        for (field_form, name), (rules, get) in self._validators.items():
            if field_form != form:
                continue
            message = engine.validate(get(), rules)
            if message:
                self.field_errors[(form, name)] = message
                ok = False
            else:
                self.field_errors.pop((form, name), None)
        return ok

    def in_scene(self) -> bool:
        return self.scene_key == scene_id()

    def press(self, key: str) -> bool:
        """Run the action of the button registered under ``key``.

        False while the answer streams (its buttons wait for the whole answer), when the button is unknown,
        or when validation stopped it.
        """
        if self.streaming:
            return False
        entry = self._actions.get(key)
        if entry is None or self.view is None or not self.in_scene():
            return False
        if entry.form and entry.variant == "primary" and engine.needs_validation(entry.action):
            if not self.validate_form(entry.form):
                return False
        # Run the plan now, so the operator that pressed the button owns the undo step.
        engine.trigger(self.view, entry.label, entry.form, entry.action, lambda: self.making is not None)
        self.mark_dirty()
        return True


class Session:
    """The sidebar conversation. One per Blender session."""

    def __init__(self) -> None:
        # The pinned controls (ui/pins.py), the answer they follow and the names they were made for.
        self.pin: Answer | None = None
        self.pin_enabled = False
        self.pin_source = ""
        self.pin_names = ("", "")
        self.answers: list[Answer] = []
        self.prompt_history: list[dict[str, str]] = []

    @property
    def busy(self) -> bool:
        return any(a.streaming for a in self.answers)

    @property
    def making(self) -> bool:
        return any(a.making is not None for a in self.answers)

    def find(self, answer_id: str) -> Answer | None:
        return next((a for a in self.answers if a.id == answer_id), None)

    def clear(self) -> None:
        for answer in self.answers:
            _halt(answer)
            fields.release(answer.id)
            engine.dispose(answer)
        self.answers.clear()
        self.prompt_history.clear()

    # ─── asking ────────────────────────────────────────────────────────────

    def ask(self, prompt: str, context: Any = None, edit_of: Answer | None = None) -> Answer:
        """Send ``prompt`` with the scene context and stream the answer into a new panel entry."""
        scene = scene_context.summarize()
        content = prompt
        if context is not None:
            content += "\n\nContext from the interface: " + (
                context if isinstance(context, str) else json.dumps(context)
            )
        content += "\n\nScene context: " + json.dumps(scene, separators=(",", ":"))
        answer = Answer(prompt=prompt)
        if edit_of is not None:
            answer.base_program = edit_of.program
            if self.pin_source == edit_of.id:
                self.pin_source = answer.id
            content += "\n\nCurrent program:\n" + edit_of.program
        self.answers.append(answer)
        answer.request = content
        endpoint = preferences.get().endpoint()
        if not endpoint.api_key and preferences.needs_key():
            answer.error = llm.NO_KEY
            answer.streaming = False
            answer.mark_dirty()
            return answer
        prompt_for = engine.system_prompt(edit_mode=edit_of is not None, makers=makers.available())
        messages = [{"role": "system", "content": prompt_for}]
        messages += self.prompt_history[-6:]
        messages.append({"role": "user", "content": content})
        self._stream(answer, messages, answer.recording)
        return answer

    def _stream(
        self, answer: Answer, messages: list[dict[str, str]], recording: list[tuple[float, str]]
    ) -> None:
        started = time.perf_counter()
        stream: llm.Stream | None = None

        def stopped() -> bool:
            # After Stop, text already on its way from the network thread is dropped, and the answer stays as it was.
            return stream is not None and stream.cancelled

        def on_delta(text: str) -> None:
            if stopped():
                return
            recording.append((time.perf_counter() - started, text))
            answer.text += text
            answer.mark_dirty()

        def on_done(stats: llm.StreamStats) -> None:
            if stopped():
                return
            if answer.stats is None:
                answer.stats = stats
            self._finish(answer)

        def on_error(message: str) -> None:
            if stopped():
                return
            answer.error = message
            self._finish(answer)

        stream = llm.Stream(preferences.get().endpoint(), messages, on_delta, on_done, on_error)
        answer.stream = stream
        stream.start()

    def _finish(self, answer: Answer) -> None:
        answer.streaming = False
        answer.update()
        found = checks.problems(answer) if answer.error is None else []
        if answer.repairs:
            # What the last repair left: the panel counts only what a check after the repair no longer finds.
            answer.repairs[-1]["left"] = found
        if found and len(answer.repairs) < MAX_REPAIRS:
            self._repair(answer, found)
            return
        if answer.error is not None:
            # A failed or stopped answer is not part of the conversation the model sees next.
            return
        self.prompt_history.append({"role": "user", "content": answer.prompt})
        self.prompt_history.append({"role": "assistant", "content": answer.program})

    def _repair(self, answer: Answer, found: list[dict[str, Any]]) -> None:
        """Send the problems back in edit mode; the corrected statements merge into the answer."""
        listed = "\n".join(
            f"- {p.get('statementId') or 'program'}: {p.get('code')}: {p.get('message')}" for p in found
        )
        content = (
            f"{answer.request}\n\nCurrent program:\n{answer.program}\n\n"
            f"These statements have problems:\n{listed}\n\n"
            "Reply with only the corrected statements, keeping their names. Use only paths and names from the scene context."
        )
        chunks: list[tuple[float, str]] = []
        answer.repairs.append({"problems": found, "chunks": chunks})
        answer.base_program = answer.program
        answer.text = ""
        answer.streaming = True
        answer.mark_dirty()
        messages = [
            {"role": "system", "content": engine.system_prompt(edit_mode=True, makers=makers.available())},
            {"role": "user", "content": content},
        ]
        self._stream(answer, messages, chunks)

    def replay(self, recording: replay.Recording, speed: float = 1.0) -> Answer:
        """Stream a recorded answer, and its repairs, with their original timing (no model or key)."""
        answer = Answer(
            prompt=recording.prompt, followups=list(recording.followups), runs=list(recording.runs)
        )
        self.answers.append(answer)

        def on_delta(text: str) -> None:
            answer.text += text
            answer.mark_dirty()

        def play_repair(index: int) -> None:
            answer.streaming = False
            answer.update()
            if index >= len(recording.repairs):
                if answer.repairs:
                    answer.repairs[-1]["left"] = checks.problems(answer)
                answer.stats = llm.StreamStats(
                    started=0.0,
                    first_token=recording.first_token,
                    finished=recording.duration,
                    chunks=len(recording.chunks),
                    characters=sum(len(c) for _, c in recording.chunks),
                )
                answer.mark_dirty()
                return
            repair = dict(recording.repairs[index])
            answer.repairs.append(repair)
            answer.base_program = answer.program
            answer.text = ""
            answer.streaming = True
            answer.replay_timers = replay.play_chunks(
                repair["chunks"], on_delta, lambda: play_repair(index + 1), speed
            )

        answer.replay_timers = replay.play_chunks(recording.chunks, on_delta, lambda: play_repair(0), speed)
        return answer

    def follow_up(self, answer: Answer, speed: float = 1.0) -> bool:
        """Stream the next recorded edit into an answer, as a live refinement merges into the one it edits."""
        if self.busy or not answer.followups:
            return False
        step = answer.followups.pop(0)
        answer.edits.append(str(step["prompt"]))
        answer.base_program = answer.program
        answer.text = ""
        answer.streaming = True

        def on_delta(text: str) -> None:
            answer.text += text
            answer.mark_dirty()

        def on_done() -> None:
            answer.streaming = False
            answer.mark_dirty()

        answer.replay_timers = replay.play_chunks(step["chunks"], on_delta, on_done, speed)
        answer.mark_dirty()
        return True

    def stop(self) -> None:
        """Stop every answer still arriving, from the network or from a recording, and every maker at work."""
        for answer in self.answers:
            if answer.making is not None:
                answer.making.stop.set()
            if answer.streaming:
                _halt(answer)
                answer.streaming = False
                answer.error = "Stopped"
                answer.mark_dirty()

    # ─── events from answers ───────────────────────────────────────────────

    def on_action(self, answer: Answer, event: dict[str, Any]) -> None:
        """Host side of OpenUI action events (spec section 6)."""
        kind = event.get("type")
        params = event.get("params") or {}
        if kind == "continue_conversation":
            message = event.get("humanFriendlyMessage") or params.get("message") or "Continue"
            context: dict[str, Any] = {}
            if params.get("context") is not None:
                context["context"] = params["context"]
            if event.get("formState"):
                context["form"] = event["formState"]
            self.ask(str(message), context or None)
        elif kind == "open_url" and params.get("url"):
            url = str(params["url"])
            if url.lower().startswith(("https://", "http://")):
                open_in_browser(url)
            else:
                # A file or an app link from an answer is never handed to the system.
                answer.notice = "Blender Lang opens only web links (http or https)."
                answer.mark_dirty()
        elif kind == "SelectObjects":
            names = params.get("names") or []
            from .scene import tools

            tools.select_objects({"names": names})
        elif kind == "FrameSelected":
            _in_view3d(lambda: bpy.ops.view3d.view_selected())
        elif kind == "PlayAnimation":
            _in_view3d(lambda: bpy.ops.screen.animation_play())
        elif kind == "CopyToClipboard":
            bpy.context.window_manager.clipboard = str(params.get("text", ""))
        else:
            # Never drop an action in silence: the panel says what was asked for.
            answer.notice = f"This answer asked for '{kind}', which Blender Lang does not run."
            answer.mark_dirty()


def _halt(answer: Answer) -> None:
    """Cancel what is still on its way to an answer: its network stream, the chunks of a replay, a maker's run."""
    if answer.making is not None:
        answer.making.stop.set()
    if answer.stream is not None:
        answer.stream.cancel()
    for timer in answer.replay_timers:
        timer.cancel()
    answer.replay_timers = []


def open_in_browser(url: str) -> None:
    """Hand a web link to the system's browser (the only action that opens something outside Blender)."""
    bpy.ops.wm.url_open(url=url)


def _in_view3d(fn: Callable[[], Any]) -> None:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                with bpy.context.temp_override(window=window, area=area, region=region):
                    fn()
                return


SESSION = Session()


def tick() -> bool:
    """Run after every loop step: re-render answers that changed and redraw the sidebar."""
    changed = False
    for answer in SESSION.answers:
        if answer.dirty:
            answer.update()
            changed = True
    if fields.flush():
        changed = True
    if changed or SESSION.making:  # the panel counts the seconds of a run
        redraw()
    return SESSION.busy


def redraw() -> None:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "UI":
                        region.tag_redraw()


@bpy.app.handlers.persistent
def _reset_file(_unused: Any) -> None:
    from .scene import studio

    SESSION.clear()
    SESSION.pin_enabled = False
    studio.clear_views()


@bpy.app.handlers.persistent
def _refresh(_unused: Any) -> None:
    for answer in SESSION.answers:
        if answer.in_scene() and answer.view is not None:
            answer.view.query_manager.invalidate()
            answer.mark_dirty()


def register() -> None:
    bpy.app.handlers.load_pre.append(_reset_file)
    bpy.app.handlers.undo_post.append(_refresh)
    bpy.app.handlers.redo_post.append(_refresh)
    loop.add_tick_hook(tick)


def unregister() -> None:
    SESSION.clear()
    loop.remove_tick_hook(tick)
    bpy.app.handlers.load_pre.remove(_reset_file)
    bpy.app.handlers.undo_post.remove(_refresh)
    bpy.app.handlers.redo_post.remove(_refresh)
