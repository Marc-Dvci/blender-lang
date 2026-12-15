"""The sidebar panel: the conversation, each answer drawn natively, and the question box."""

from __future__ import annotations

from typing import Any

import bpy

from .. import engine, preferences
from ..render import draw, text
from ..render.context import SUBPANEL, DrawContext
from ..scene import studio
from ..session import SESSION, Answer
from . import pins

EXAMPLE_PROMPTS = (
    ("Make the selected object glossy blue ceramic", "MATERIAL"),
    ("Why is this scene slow to render?", "RENDER_STILL"),
    ("Make a turntable of the selected object", "CAMERA_DATA"),
)


def _details(layout: bpy.types.UILayout, answer: Answer) -> None:
    row = layout.row(align=True)
    row.active = False
    parts = [f"{answer.statement_count} statements"]
    if answer.stats is not None:
        if answer.stats.time_to_first_token is not None:
            parts.append(f"first {answer.stats.time_to_first_token:.2f} s")
        if answer.stats.duration is not None:
            parts.append(f"done {answer.stats.duration:.2f} s")
    errors = answer.errors()
    if answer.repairs:
        # A problem counts as fixed only when the check after the repair no longer finds that same problem.
        key = lambda p: (p.get("code"), p.get("statementId"), p.get("message"))  # noqa: E731
        sent = {key(p) for r in answer.repairs for p in r["problems"]}
        left = {key(p) for p in answer.repairs[-1].get("left") or []}
        fixed = len(sent - left)
        parts.append(f"{fixed} fixed in edit mode" + (f", {len(left)} left" if left else ""))
    row.label(text=" · ".join(parts), icon="INFO")
    op = row.operator("blender_lang.view_source", text="", icon="TEXT", emboss=False)
    op.answer_id = answer.id
    if answer.recording and not answer.streaming:
        op = row.operator("blender_lang.save_recording", text="", icon="FILE_TICK", emboss=False)
        op.answer_id = answer.id
    if errors and not answer.streaming:
        # For whoever wants to know what the model got wrong; the answer itself draws around it.
        header, col = layout.panel(f"blang_notes_{answer.id}", default_closed=True)
        header.label(text=f"{len(errors)} note{'s' if len(errors) > 1 else ''} on this answer", icon="INFO")
        for error in errors[:6] if col is not None else []:
            line = col.row()
            line.active = False
            line.label(
                text=f"{error.get('code')}: {error.get('statementId') or ''} {error.get('message') or ''}"[
                    :120
                ],
                icon="ERROR",
            )


HEADER_CHARS = 48
# What a sub-panel header spends before its label: the disclosure arrow and the user icon.
HEADER_INDENT = 72


def draw_answer(layout: bpy.types.UILayout, answer: Answer, width: float, show_details: bool) -> None:
    if not text.fits(answer.prompt, width, extra=HEADER_INDENT):
        # The panel header shows the question; repeat it in full only when the header cut it.
        question = layout.row()
        question.active = False
        text.label(question, answer.prompt, width, icon="USER")
    for edit in answer.edits:
        row = layout.row()
        row.active = False
        text.label(row, edit, width, icon="ADD")
    body = layout.column()
    root = engine.root(answer.tree)
    if root is not None:
        draw.draw_value(DrawContext(answer=answer, layout=body, width=width), root)
    elif answer.streaming:
        body.label(text="Thinking…", icon="SORTTIME")
    if answer.streaming and root is not None:
        tail = layout.row()
        tail.active = False
        if answer.repairs:
            problems = answer.repairs[-1]["problems"]
            first = problems[0].get("message") or problems[0].get("code") if problems else ""
            text.label(tail, f"Fixing {len(problems)}: {first}", width, icon="TOOL_SETTINGS")
        else:
            tail.label(text=f"Streaming · {answer.statement_count} statements", icon="SORTTIME")
    if answer.making is not None:
        row = layout.row()
        text.label(row, f"{answer.making.text} · {answer.making.seconds} s", width, icon="SORTTIME")
    if answer.error:
        row = layout.row()
        row.alert = True
        text.label(row, answer.error, width, icon="ERROR")
    if answer.notice:
        # The answer's sub-panel and its scroll bar take a little of the width.
        text.label(layout.row(), answer.notice, width - SUBPANEL * 2 * text.ui_scale(), icon="INFO")
    if show_details and not answer.streaming:
        _details(layout, answer)


class BLENDERLANG_PT_main(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenUI"
    bl_label = "Blender Lang"

    def draw_header(self, _context: bpy.types.Context) -> None:
        self.layout.label(text="", icon="SHADERFX")

    def draw(self, context: bpy.types.Context) -> None:
        layout = self.layout
        prefs = preferences.get(context)
        width = float(context.region.width)
        if studio.is_studio(context.scene):
            row = layout.row(align=True)
            if context.scene.get("blender_lang_previous"):
                row.operator("blender_lang.studio", text="Back to my scene", icon="BACK").back = True
            row.operator("blender_lang.studio", text="New studio", icon="ADD")
            layout.operator_menu_enum(
                "blender_lang.replay", "recording", text="Replay an example", icon="PLAY"
            )
            layout.operator(
                "blender_lang.replay", text="Try the glaze controls", icon="MATERIAL"
            ).recording = "glaze"
        else:
            layout.operator("blender_lang.studio", text="Try in a new demo scene", icon="SCENE_DATA")
            text.label(
                layout,
                "No key needed. Adds a scene to this file and clears the conversation.",
                width,
                dim=True,
            )
        pins.draw(context, layout, width)
        if not SESSION.answers and not studio.is_studio(context.scene):
            self._welcome(layout, width)
        for index, answer in enumerate(SESSION.answers):
            if not answer.in_scene():
                layout.label(text="Answer belongs to another scene", icon="INFO")
                continue
            last = index == len(SESSION.answers) - 1
            header, body = layout.panel(f"blang_answer_{answer.id}", default_closed=not last)
            header.label(
                text=answer.prompt[:HEADER_CHARS] + ("…" if len(answer.prompt) > HEADER_CHARS else ""),
                icon="USER",
            )
            if body is not None:
                if last and not answer.streaming and pins.available(context, answer):
                    body.operator(
                        "blender_lang.pin", text="Pin these controls", icon="UNPINNED"
                    ).answer_id = answer.id
                if last and answer.followups and not answer.streaming and not answer.error:
                    body.operator(
                        "blender_lang.follow_up", text=answer.followups[0]["prompt"], icon="ADD"
                    ).answer_id = answer.id
                draw_answer(body, answer, width, prefs.show_source)
        layout.separator()
        self._composer(layout, context)

    def _welcome(self, layout: bpy.types.UILayout, width: float) -> None:
        col = layout.column()
        text.label(
            col,
            "Ask about your scene. Answers arrive as Blender panels you can use: sliders bound to your "
            "materials, tables of your objects, buttons that change the scene.",
            width,
            dim=True,
        )
        col.separator()
        col.label(text="Ask your model", icon="WORLD")
        for prompt, icon in EXAMPLE_PROMPTS:
            op = col.operator("blender_lang.send", text=prompt, icon=icon)
            op.prompt = prompt

    def _composer(self, layout: bpy.types.UILayout, context: bpy.types.Context) -> None:
        wm = context.window_manager
        col = layout.column(align=True)
        options: dict[str, Any] = {"text": "", "icon": "SHADERFX"}
        if _HAS_PLACEHOLDER:
            options["placeholder"] = "Ask about the scene"
        col.prop(wm, "blender_lang_prompt", **options)
        row = col.row(align=True)
        if SESSION.busy or SESSION.making:
            row.operator("blender_lang.stop", text="Stop", icon="CANCEL")
        else:
            op = row.operator("blender_lang.send", text="Send", icon="FORWARD")
            op.refine = wm.blender_lang_refine
        row.prop(wm, "blender_lang_refine", text="", icon="GREASEPENCIL", toggle=True)
        row.operator("blender_lang.clear", text="", icon="TRASH")
        if wm.blender_lang_refine and SESSION.answers:
            hint = layout.row()
            hint.active = False
            hint.label(text="Edits the last answer in place", icon="INFO")


_HAS_PLACEHOLDER = "placeholder" in {
    p.identifier for p in bpy.types.UILayout.bl_rna.functions["prop"].parameters
}


def _send_on_enter(wm: Any, context: bpy.types.Context) -> None:
    if wm.blender_lang_prompt.strip() and not SESSION.busy:
        bpy.ops.blender_lang.send(refine=wm.blender_lang_refine)


def register() -> None:
    bpy.types.WindowManager.blender_lang_prompt = bpy.props.StringProperty(
        name="Question", description="Press Enter to send", update=_send_on_enter
    )
    bpy.types.WindowManager.blender_lang_refine = bpy.props.BoolProperty(
        name="Refine", description="Edit the last answer in place instead of adding a new one"
    )


def unregister() -> None:
    del bpy.types.WindowManager.blender_lang_prompt
    del bpy.types.WindowManager.blender_lang_refine


classes = (BLENDERLANG_PT_main,)
