"""Operators behind the sidebar's buttons."""

from __future__ import annotations

import time
from pathlib import Path

import bpy

from .. import replay
from ..session import SESSION, redraw


class BLENDERLANG_OT_send(bpy.types.Operator):
    """Ask about the open scene; the answer appears as panels in this sidebar"""

    bl_idname = "blender_lang.send"
    bl_label = "Send"

    prompt: bpy.props.StringProperty(options={"SKIP_SAVE"})  # type: ignore[valid-type]
    refine: bpy.props.BoolProperty(options={"SKIP_SAVE"})  # type: ignore[valid-type]

    def execute(self, context: bpy.types.Context) -> set[str]:
        wm = context.window_manager
        prompt = (self.prompt or wm.blender_lang_prompt).strip()
        if not prompt:
            return {"CANCELLED"}
        base = SESSION.answers[-1] if self.refine and SESSION.answers else None
        SESSION.ask(prompt, edit_of=base)
        wm.blender_lang_prompt = ""
        redraw()
        return {"FINISHED"}


class BLENDERLANG_OT_stop(bpy.types.Operator):
    """Stop the answer that is streaming"""

    bl_idname = "blender_lang.stop"
    bl_label = "Stop"

    def execute(self, _context: bpy.types.Context) -> set[str]:
        SESSION.stop()
        return {"FINISHED"}


class BLENDERLANG_OT_clear(bpy.types.Operator):
    """Remove every question and answer from the sidebar"""

    bl_idname = "blender_lang.clear"
    bl_label = "Clear"

    def execute(self, _context: bpy.types.Context) -> set[str]:
        SESSION.clear()
        redraw()
        return {"FINISHED"}


class BLENDERLANG_OT_action(bpy.types.Operator):
    """Run this button's action"""

    bl_idname = "blender_lang.action"
    bl_label = "Run"
    # The plan runs inside execute(), so whatever it changes is one undo step.
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    answer_id: bpy.props.StringProperty()  # type: ignore[valid-type]
    action_key: bpy.props.StringProperty()  # type: ignore[valid-type]

    def execute(self, _context: bpy.types.Context) -> set[str]:
        answer = SESSION.find(self.answer_id)
        if answer is None:
            return {"CANCELLED"}
        if not answer.press(self.action_key):
            self.report({"WARNING"}, "Check the highlighted fields")
            redraw()
            return {"CANCELLED"}
        redraw()
        return {"FINISHED"}


class BLENDERLANG_OT_callback(bpy.types.Operator):
    bl_idname = "blender_lang.callback"
    bl_label = "Change view"
    bl_options = {"INTERNAL"}

    answer_id: bpy.props.StringProperty()  # type: ignore[valid-type]
    callback_key: bpy.props.StringProperty()  # type: ignore[valid-type]

    def execute(self, _context: bpy.types.Context) -> set[str]:
        answer = SESSION.find(self.answer_id)
        if answer is not None:
            answer.run_callback(self.callback_key)
            redraw()
        return {"FINISHED"}


class BLENDERLANG_OT_select_object(bpy.types.Operator):
    """Select this object and make it active"""

    bl_idname = "blender_lang.select_object"
    bl_label = "Select object"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    name: bpy.props.StringProperty()  # type: ignore[valid-type]

    def execute(self, context: bpy.types.Context) -> set[str]:
        obj = bpy.data.objects.get(self.name)
        if obj is None:
            return {"CANCELLED"}
        for other in context.view_layer.objects:
            other.select_set(other == obj)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


class BLENDERLANG_OT_copy_text(bpy.types.Operator):
    """Copy to the clipboard"""

    bl_idname = "blender_lang.copy_text"
    bl_label = "Copy"
    bl_options = {"INTERNAL"}

    text: bpy.props.StringProperty()  # type: ignore[valid-type]

    def execute(self, context: bpy.types.Context) -> set[str]:
        context.window_manager.clipboard = self.text
        self.report({"INFO"}, "Copied")
        return {"FINISHED"}


def _show_text(context: bpy.types.Context, name: str, body: str) -> bpy.types.Text:
    text = bpy.data.texts.get(name) or bpy.data.texts.new(name)
    text.clear()
    text.write(body)
    for area in context.screen.areas:
        if area.type == "TEXT_EDITOR":
            area.spaces.active.text = text
            break
    return text


class BLENDERLANG_OT_open_text(bpy.types.Operator):
    """Open this text in Blender's Text Editor"""

    bl_idname = "blender_lang.open_text"
    bl_label = "Open in Text Editor"
    bl_options = {"INTERNAL"}

    name: bpy.props.StringProperty()  # type: ignore[valid-type]
    text: bpy.props.StringProperty()  # type: ignore[valid-type]

    def execute(self, context: bpy.types.Context) -> set[str]:
        _show_text(context, self.name, self.text)
        self.report({"INFO"}, f"'{self.name}' is in the Text Editor")
        return {"FINISHED"}


class BLENDERLANG_OT_view_source(bpy.types.Operator):
    """Open this answer's OpenUI Lang program in the Text Editor"""

    bl_idname = "blender_lang.view_source"
    bl_label = "View OpenUI Lang"
    bl_options = {"INTERNAL"}

    answer_id: bpy.props.StringProperty()  # type: ignore[valid-type]

    def execute(self, context: bpy.types.Context) -> set[str]:
        answer = SESSION.find(self.answer_id)
        if answer is None:
            return {"CANCELLED"}
        _show_text(context, f"answer {answer.id}.oui", answer.program)
        self.report({"INFO"}, f"'answer {answer.id}.oui' is in the Text Editor")
        return {"FINISHED"}


def _recording_items(_self: object, _context: bpy.types.Context) -> list[tuple[str, str, str]]:
    items = [(stem, rec.prompt[:60], rec.prompt) for stem, rec in replay.examples()]
    _recording_items.cache = items  # type: ignore[attr-defined]
    return items or [("NONE", "No recordings", "")]


class BLENDERLANG_OT_replay(bpy.types.Operator):
    """Stream a recorded answer at its original pace, with no model and no key"""

    bl_idname = "blender_lang.replay"
    bl_label = "Replay example"

    recording: bpy.props.EnumProperty(items=_recording_items)  # type: ignore[valid-type]

    def execute(self, _context: bpy.types.Context) -> set[str]:
        for stem, rec in replay.examples():
            if stem == self.recording:
                SESSION.replay(rec)
                redraw()
                return {"FINISHED"}
        return {"CANCELLED"}


class BLENDERLANG_OT_save_recording(bpy.types.Operator):
    """Save this answer with its timing so it can be replayed"""

    bl_idname = "blender_lang.save_recording"
    bl_label = "Save recording"
    bl_options = {"INTERNAL"}

    answer_id: bpy.props.StringProperty()  # type: ignore[valid-type]
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")  # type: ignore[valid-type]

    def invoke(self, context: bpy.types.Context, _event: bpy.types.Event) -> set[str]:
        self.filepath = str(Path(bpy.path.abspath("//")) / f"answer-{int(time.time())}.json")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, _context: bpy.types.Context) -> set[str]:
        answer = SESSION.find(self.answer_id)
        if answer is None or not answer.recording:
            return {"CANCELLED"}
        from .. import preferences

        rec = replay.Recording(
            prompt=answer.prompt,
            chunks=list(answer.recording),
            model=preferences.get().model,
            scene=bpy.path.basename(bpy.data.filepath),
            repairs=[{"problems": r["problems"], "chunks": list(r["chunks"])} for r in answer.repairs],
        )
        replay.save(rec, self.filepath)
        self.report({"INFO"}, f"Saved {self.filepath}")
        return {"FINISHED"}


classes = (
    BLENDERLANG_OT_send,
    BLENDERLANG_OT_stop,
    BLENDERLANG_OT_clear,
    BLENDERLANG_OT_action,
    BLENDERLANG_OT_callback,
    BLENDERLANG_OT_select_object,
    BLENDERLANG_OT_copy_text,
    BLENDERLANG_OT_open_text,
    BLENDERLANG_OT_view_source,
    BLENDERLANG_OT_replay,
    BLENDERLANG_OT_save_recording,
)
