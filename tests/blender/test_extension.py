"""Tests that run inside Blender, on the installed extension and the demo scene.

Run them with ``python scripts/blender_tests.py`` (it builds and installs the extension into an
isolated Blender user folder, then runs this file with ``blender -b``).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import bpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from recorder import Layout  # noqa: E402

MODULE = "bl_ext.user_default.blender_lang"


def module(name: str) -> Any:
    return importlib.import_module(f"{MODULE}.{name}")


class ExtensionTest(unittest.TestCase):
    maxDiff = None
    session: Any
    engine: Any
    checks: Any
    draw: Any
    fields: Any
    loop: Any

    @classmethod
    def setUpClass(cls) -> None:
        # Built by script so the same scene exists on every supported Blender version.
        sys.path.insert(0, str(ROOT / "scripts"))
        importlib.import_module("build_demo_scene").build()
        bpy.ops.preferences.addon_enable(module=MODULE)
        cls.session = module("session")
        cls.engine = module("engine")
        cls.checks = module("checks")
        cls.draw = module("render.draw")
        cls.fields = module("render.fields")
        cls.loop = module("loop")
        cls.context_module = module("render.context")

    def setUp(self) -> None:
        self.session.SESSION.clear()

    # ─── helpers ───────────────────────────────────────────────────────────

    def answer(self, program: str, streaming: bool = False) -> Any:
        answer = self.session.Answer(prompt="test")
        answer.text = program
        answer.streaming = streaming
        self.session.SESSION.answers.append(answer)
        answer.update()
        return answer

    def render(self, answer: Any) -> Layout:
        """Draw twice, as Blender does after new field properties are registered."""
        layout = Layout()
        for _ in range(2):
            layout = Layout()
            ctx = self.context_module.DrawContext(answer=answer, layout=layout, width=420.0)
            self.draw.draw_value(ctx, self.engine.root(answer.tree))
            self.fields.flush()
        return layout

    def render_panel(self, answer: Any) -> list[str]:
        """The texts of the whole answer as the sidebar panel draws it (header rows, notices, details)."""
        layout = Layout()
        module("ui.panel").draw_answer(layout, answer, 420.0, True)
        return layout.texts()

    def settle(self, answer: Any) -> None:
        for _ in range(20):
            self.loop._step()
            if answer.dirty:
                answer.update()
        self.loop.get_loop().run_until_complete(answer._runtime.driver.settled())
        answer.update()

    def button_key(self, answer: Any, label: str) -> str:
        for key, entry in answer._actions.items():
            if entry.label == label:
                return str(key)
        raise AssertionError(f"no button {label!r} in {[e.label for e in answer._actions.values()]}")

    # ─── library ───────────────────────────────────────────────────────────

    def test_every_library_component_has_a_native_draw_function(self) -> None:
        spec = module("library").library_spec()
        missing = sorted(set(spec["components"]) - set(self.draw.REGISTRY))
        self.assertEqual(missing, [])
        self.assertEqual(len(spec["components"]), 88)

    def test_a_component_that_throws_shows_its_error_and_the_rest_still_draws(self) -> None:
        # Spec section 10: generated content, including a renderer that throws, must not crash the host.
        def broken(ctx: Any, props: Any) -> None:
            raise ValueError("cannot draw this")

        answer = self.answer(
            'root = Stack([c, t])\nc = Callout("info", "Title", "Body")\nt = TextContent("still here")'
        )
        with patch.dict(self.draw.REGISTRY, {"Callout": broken}):
            texts = self.render(answer).texts()
        self.assertEqual(list(answer.render_errors.values()), ["Callout: cannot draw this"])
        self.assertIn("Callout: cannot draw this", texts)
        self.assertIn("still here", texts)

    def test_a_component_with_no_draw_function_is_named_not_left_blank(self) -> None:
        # Spec section 10: a host hook for unknown components shows a diagnostic instead of blank space.
        answer = self.answer(
            'root = Stack([c, t])\nc = Callout("info", "Title", "Body")\nt = TextContent("still here")'
        )
        registry = {k: v for k, v in self.draw.REGISTRY.items() if k != "Callout"}
        with patch.dict(self.draw.REGISTRY, registry, clear=True):
            layout = self.render(answer)
        named = [c for c in layout.calls("label") if c["args"].get("text") == "Callout"]
        self.assertEqual([c["args"].get("icon") for c in named], ["QUESTION"])
        self.assertIn("still here", layout.texts())
        self.assertEqual(answer.render_errors, {})

    def test_system_prompt_teaches_the_blender_group_and_scene_tools(self) -> None:
        prompt = self.engine.system_prompt()
        self.assertIn("### Blender", prompt)
        self.assertIn("Prop(path: string", prompt)
        self.assertIn("heaviest_objects", prompt)
        self.assertIn("@SelectObjects", prompt)

    # ─── drawing ───────────────────────────────────────────────────────────

    def test_gallery_of_all_components_draws_natively(self) -> None:
        program = (ROOT / "extension" / "blender_lang" / "examples" / "gallery.oui").read_text(
            encoding="utf-8"
        )
        answer = self.answer(program)
        layout = self.render(answer)
        self.assertEqual(answer.render_errors, {})
        self.assertEqual(answer.errors(), [])
        kinds = {leaf["call"] for leaf in layout.walk()}
        for call in (
            "label",
            "prop",
            "operator",
            "progress",
            "template_icon",
            "template_preview",
            "template_node_inputs",
            "template_color_picker",
        ):
            self.assertIn(call, kinds)
        self.assertGreater(len(layout.calls("prop")), 20)

    def test_gallery_streams_frame_by_frame(self) -> None:
        program = (ROOT / "extension" / "blender_lang" / "examples" / "gallery.oui").read_text(
            encoding="utf-8"
        )
        answer = self.answer("", streaming=True)
        timings = []
        for start in range(0, len(program), 23):
            answer.text += program[start : start + 23]
            began = time.perf_counter()
            answer.update()
            self.render(answer)
            timings.append(time.perf_counter() - began)
            self.assertEqual(answer.render_errors, {}, f"after {start + 23} characters")
        answer.streaming = False
        answer.update()
        self.render(answer)
        timings.sort()
        # One entry per Blender version, so the report keeps every version the tests ran on.
        path = ROOT / "tests" / "blender" / "streaming-report.json"
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = {}
        if "blender" in report:  # the single-run format this file had before
            report = {}
        report[bpy.app.version_string] = {
            "os": sys.platform,
            "mode": "blender -b; the panel's draw functions called by the test into a recorded layout",
            "frames": len(timings),
            "characters": len(program),
            "chunk_characters": 23,
            "median_ms": round(1000 * timings[len(timings) // 2], 2),
            "p95_ms": round(1000 * timings[int(len(timings) * 0.95)], 2),
        }
        path.write_text(json.dumps(dict(sorted(report.items())), indent=1) + "\n", encoding="utf-8")

    # ─── bindings ──────────────────────────────────────────────────────────

    def test_prop_binds_the_real_material_socket(self) -> None:
        path = "materials['Mug Glaze'].node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value"
        layout = self.render(self.answer(f'root = Stack([p])\np = Prop("{path}", "Roughness", true)'))
        props = layout.calls("prop")
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["args"]["prop"], "default_value")
        self.assertTrue(props[0]["args"]["slider"])

    def test_prop_paths_only_reach_rna_properties(self) -> None:
        paths = module("scene.paths")
        for bad in (
            "bpy.ops.wm.quit_blender",
            "__import__('os')",
            "objects['Mug'].__class__",
            "object",
            "nothing.here",
        ):
            with self.assertRaises(paths.PathError, msg=bad):
                paths.resolve(bad)
        self.assertEqual(paths.resolve("objects['Mug'].location[2]").index, 2)

    def test_a_path_through_an_empty_slot_or_a_plain_value_is_a_problem_not_a_crash(self) -> None:
        paths = module("scene.paths")
        for path in ("camera.data.dof.focus_object.location", "object.location.x.y", "object.name.upper"):
            with self.subTest(path=path), self.assertRaises(paths.PathError):
                paths.resolve(path)
        answer = self.answer(
            'root = Stack([f])\nf = Prop("camera.data.dof.focus_object.location", "Focus point")'
        )
        self.assertEqual([p["statementId"] for p in self.checks.problems(answer)], ["f"])
        self.assertIn("Focus point: not on this selection", self.render(answer).texts())

    def test_typed_value_reaches_openui_state(self) -> None:
        answer = self.answer(
            'root = Stack([f])\nf = Form("f", Buttons([]), [FormControl("Name", Input("name"))])'
        )
        layout = self.render(answer)
        ident = next(p["args"]["prop"] for p in layout.calls("prop"))
        setattr(bpy.context.window_manager.blender_lang_fields, ident, "Turntable")
        self.assertEqual(answer.view.get_field_value("f", "name"), "Turntable")
        self.assertEqual(getattr(bpy.context.window_manager.blender_lang_fields, ident), "Turntable")

    def test_a_slider_drag_writes_the_number_the_user_set(self) -> None:
        answer = self.answer(
            'root = Stack([s, t])\n$r = 0.6\ns = Slider("r", "continuous", 0.1, 2.0, 0.01, [0.6], "R", null, $r)\n'
            't = TextContent("radius " + $r[0] + " m")'
        )
        layout = self.render(answer)
        ident = next(p["args"]["prop"] for p in layout.calls("prop"))
        # Blender floats are single precision; the drag must not leak 0.4000000059604645 into the answer.
        setattr(bpy.context.window_manager.blender_lang_fields, ident, 0.4)
        self.settle(answer)
        self.assertEqual(answer.view.store.get("$r"), [0.4])
        self.assertIn("radius 0.4 m", self.render(answer).texts())

    def test_a_field_works_while_the_answer_streams_and_keeps_its_value(self) -> None:
        head = 'root = Stack([f, more])\nf = Form("f", Buttons([b]), [FormControl("Name", Input("name"))])\n'
        tail = 'b = Button("Go", @ToAssistant("Go"))\nmore = TextContent("' + "and more " * 30 + '")'
        answer = self.answer(head, streaming=True)
        layout = self.render(answer)
        field = next(p for p in layout.calls("prop"))
        self.assertTrue(field["enabled"])  # usable before the answer ends
        setattr(bpy.context.window_manager.blender_lang_fields, field["args"]["prop"], "Studio")
        for start in range(0, len(tail), 17):  # the rest of the answer arrives
            answer.text += tail[start : start + 17]
            answer.update()
            self.render(answer)
        self.assertEqual(answer.view.get_field_value("f", "name"), "Studio")
        buttons = [op for op in self.render(answer).calls("operator") if op["args"].get("text") == "Go"]
        self.assertFalse(buttons[0]["enabled"])  # a button waits for the whole answer
        answer.streaming = False
        answer.update()
        buttons = [op for op in self.render(answer).calls("operator") if op["args"].get("text") == "Go"]
        self.assertTrue(buttons[0]["enabled"])
        self.assertEqual(answer.view.get_field_value("f", "name"), "Studio")

    def test_the_loop_wakes_at_once_for_ready_work_and_on_time_for_a_timer(self) -> None:
        # loop.py reads CPython's ready queue and timer heap; this fails if a Python release changes them.
        aio = self.loop.get_loop()
        aio.call_soon(lambda: None)
        self.assertEqual(self.loop._next_interval(aio, False), self.loop._BUSY_INTERVAL)
        self.loop._step()
        handle = aio.call_later(0.05, lambda: None)
        self.assertLess(self.loop._next_interval(aio, False), 0.06)
        self.assertGreaterEqual(self.loop._next_interval(aio, False), self.loop._BUSY_INTERVAL)
        handle.cancel()

    def test_the_panel_counts_a_problem_as_fixed_only_when_the_fresh_check_no_longer_finds_it(self) -> None:
        answer = self.answer('root = Stack([t])\nt = TextContent("Hi")')
        a = {"code": "state-shape", "statementId": "$a", "message": "a"}
        b = {"code": "state-shape", "statementId": "$b", "message": "b"}
        new = {"code": "blender-tool", "statementId": "q", "message": "new"}
        answer.repairs = [{"problems": [a, b], "chunks": [], "left": [b, new]}]
        answer.streaming = False
        texts = " ".join(self.render_panel(answer))
        self.assertIn("1 fixed in edit mode, 2 left", texts)

    def test_binding_and_set_action_update_each_other(self) -> None:
        answer = self.answer(
            'root = Stack([s, b])\n$n = [64]\ns = Slider("n", "discrete", 0, 128, 1, [64], "N", null, $n)\nb = Button("Max", @Set($n, [128]))'
        )
        self.render(answer)
        self.assertTrue(answer.press(self.button_key(answer, "Max")))
        self.settle(answer)
        self.assertEqual(answer.view.store.get("$n"), [128])

    # ─── actions and tools ─────────────────────────────────────────────────

    def test_mutation_button_changes_the_scene(self) -> None:
        answer = self.answer(
            'root = Stack([b])\nm = Mutation("add_modifier", {object: "Mug", type: "DECIMATE", settings: {ratio: 0.5}})\n'
            'b = Button("Decimate", @Run(m))'
        )
        self.render(answer)
        before = len(bpy.data.objects["Mug"].modifiers)
        self.assertTrue(answer.press(self.button_key(answer, "Decimate")))
        self.settle(answer)
        modifiers = bpy.data.objects["Mug"].modifiers
        self.assertEqual(len(modifiers), before + 1)
        self.assertAlmostEqual(modifiers[-1].ratio, 0.5)
        modifiers.remove(modifiers[-1])

    def test_query_result_fills_a_table(self) -> None:
        answer = self.answer(
            'root = Stack([t])\nq = Query("heaviest_objects", {limit: 3}, {rows: []})\nt = Table([Col("Object", q.rows.name), Col("Faces", q.rows.faces, "number")])'
        )
        self.render(answer)
        self.settle(answer)
        texts = self.render(answer).texts()
        self.assertIn("Clay Sculpt", texts)

    def test_validation_stops_a_submit_and_shows_the_rule(self) -> None:
        answer = self.answer(
            'root = Stack([f])\nf = Form("f", Buttons([Button("Send", @ToAssistant("go"), "primary")]), '
            '[FormControl("Name", Input("name", "", "text", {required: true}))])'
        )
        self.render(answer)
        self.assertFalse(answer.press(self.button_key(answer, "Send")))
        self.assertIn(("f", "name"), answer.field_errors)
        self.assertEqual(len(self.session.SESSION.answers), 1)

    def test_a_range_slider_is_checked_number_by_number(self) -> None:
        def slider_form(value: str, rules: str) -> Any:
            self.session.SESSION.clear()
            return self.answer(
                'root = Stack([f])\nf = Form("f", Buttons([Button("Send", @SelectObjects(["Table"]), '
                '"primary")]), [FormControl("Price", Slider("price", "continuous", 0, 100, 1, '
                f'{value}, "Price", {rules}))])'
            )

        # The upper number breaks the rule: the submit stops and the field says why.
        answer = slider_form("[20, 80]", "{max: 50}")
        self.render(answer)
        self.assertFalse(answer.press(self.button_key(answer, "Send")))
        self.assertEqual(answer.field_errors[("f", "price")], "Must be no more than 50")
        # Both numbers meet the rule; and numeric accepts a slider that has a value.
        for value, rules in (("[20, 80]", "{max: 100}"), ("[40]", "{numeric: true}")):
            answer = slider_form(value, rules)
            self.render(answer)
            self.assertTrue(answer.press(self.button_key(answer, "Send")), rules)
            self.assertEqual(answer.field_errors, {})

    def test_series_with_one_stack_id_share_a_bar(self) -> None:
        charts = module("render.charts")
        series = [("Desktop", [11.0]), ("Android", [10.0]), ("iOS", [9.0])]
        groups = {"Android": "mobile", "iOS": "mobile"}
        answer = self.answer(
            'root = Stack([c])\nc = BarChart(["Mon"], [Series("Desktop", [11]), Series("Android", [10]), '
            'Series("iOS", [9])], "grouped", "Day", "Users", null, {Android: "mobile", iOS: "mobile"})'
        )
        texts = self.render(answer).texts()
        self.assertEqual(answer.render_errors, {})
        # Android and iOS stack to 19, so the axis reaches 19, not 11.
        self.assertTrue(any("range 0 to 19" in text for text in texts), texts)

        def image(variant: str, stack_groups: Any) -> Any:
            return charts.cartesian("bar", ["Mon"], series, variant, (240, 240), stack_groups)

        self.assertFalse((image("grouped", groups) == image("grouped", None)).all())
        # A stacked chart ignores stack groups, as OpenUI's own BarChart does.
        self.assertTrue((image("stacked", groups) == image("stacked", None)).all())

    def test_a_field_an_edit_removes_stops_blocking_the_form(self) -> None:
        send = 'Button("Send", @SelectObjects(["Table"]), "primary")'
        name = 'FormControl("Name", Input("name", "", "text", {required: true}))'
        email = 'FormControl("Email", Input("email", "", "text", {required: true}))'
        answer = self.answer(f'root = Stack([f])\nf = Form("f", Buttons([{send}]), [{name}, {email}])')
        self.render(answer)
        self.assertFalse(answer.press(self.button_key(answer, "Send")))
        # An edit of this answer, as a repair or a recorded refinement makes one, removes the email field.
        answer.base_program = answer.program
        answer.text = f'f = Form("f", Buttons([{send}]), [{name}])'
        answer.update()
        # The name is typed in, as a user would type it.
        field = self.render(answer).calls("prop")[0]
        setattr(bpy.context.window_manager.blender_lang_fields, field["args"]["prop"], "Ada")
        self.assertTrue(answer.press(self.button_key(answer, "Send")))

    def test_a_rule_an_edit_removes_stops_blocking_the_form(self) -> None:
        send = 'Button("Send", @SelectObjects(["Table"]), "primary")'
        answer = self.answer(
            f'root = Stack([f])\nf = Form("f", Buttons([{send}]), '
            '[FormControl("Email", Input("email", "", "text", {required: true}))])'
        )
        self.render(answer)
        self.assertFalse(answer.press(self.button_key(answer, "Send")))
        # The edit keeps the field and drops its rule.
        answer.base_program = answer.program
        answer.text = f'f = Form("f", Buttons([{send}]), [FormControl("Email", Input("email", "", "text"))])'
        answer.update()
        self.render(answer)
        self.assertNotIn(("f", "email"), answer.field_errors)
        self.assertTrue(answer.press(self.button_key(answer, "Send")))

    def test_a_button_waits_while_its_answer_streams(self) -> None:
        answer = self.answer(
            'root = Stack([b])\n$n = [64]\nb = Button("Max", @Set($n, [128]))', streaming=True
        )
        self.render(answer)
        key = self.button_key(answer, "Max")
        self.assertFalse(answer.press(key))
        self.assertEqual(answer.view.store.get("$n"), [64])
        answer.streaming = False
        answer.update()
        self.render(answer)
        self.assertTrue(answer.press(key))
        self.settle(answer)
        self.assertEqual(answer.view.store.get("$n"), [128])

    def test_a_rule_in_a_closed_panel_survives_a_redraw(self) -> None:
        # Only the first accordion item starts open, so the form in the second is not drawn. A panel that was
        # open registers its rule during the draw; here it is registered by hand, and update() must keep it.
        answer = self.answer(
            'root = Accordion([AccordionItem("one", "One", [t]), AccordionItem("two", "Two", [f])])\n'
            't = TextContent("Hi")\n'
            'f = Form("f", Buttons([]), [FormControl("Name", Input("name", "", "text", {required: true}))])'
        )
        answer.register_validator("f", "name", {"required": True}, lambda: "")
        answer.update()
        self.assertFalse(answer.validate_form("f"))
        self.assertIn(("f", "name"), answer.field_errors)

    def test_a_date_field_accepts_only_real_calendar_days(self) -> None:
        for value, warned in (
            ("2026-02-28", False),
            ("2026-02-30", True),
            ("2026-99-99", True),
            ("soon", True),
        ):
            answer = self.answer(
                f'root = Stack([d])\n$when = "{value}"\nd = DatePicker("when", "single", null, $when)'
            )
            self.assertEqual("Use YYYY-MM-DD" in self.render(answer).texts(), warned, value)

    def test_custom_action_selects_objects(self) -> None:
        answer = self.answer('root = Stack([b])\nb = Button("Pick the table", @SelectObjects(["Table"]))')
        self.render(answer)
        self.assertTrue(answer.press(self.button_key(answer, "Pick the table")))
        self.settle(answer)
        self.assertTrue(bpy.data.objects["Table"].select_get())
        self.assertFalse(bpy.data.objects["Mug"].select_get())

    def test_edit_mode_patch_replaces_only_the_named_statements(self) -> None:
        base = self.answer('root = Stack([t, u])\nt = TextContent("Old")\nu = TextContent("Kept")')
        edit = self.session.Answer(prompt="refine", base_program=base.program)
        edit.text = 't = TextContent("New")'
        edit.streaming = False
        edit.update()
        texts = self.render(edit).texts()
        self.assertIn("New", texts)
        self.assertIn("Kept", texts)
        self.assertNotIn("Old", texts)

    def test_an_edited_program_is_merged_once_per_change(self) -> None:
        edit = self.session.Answer(prompt="refine", base_program='root = Stack([t])\nt = TextContent("Old")')
        edit.text = 't = TextContent("New")'
        with patch.object(self.engine, "merge", wraps=self.engine.merge) as merge:
            self.assertEqual(edit.program, edit.program)
            self.assertEqual(merge.call_count, 1)
            edit.text = 't = TextContent("Newer")'
            self.assertIn("Newer", edit.program)
            self.assertEqual(merge.call_count, 2)

    def test_problems_name_the_statements_a_repair_must_fix(self) -> None:
        answer = self.answer(
            'root = Stack([a, b, c, d])\na = Prop("scene.render.use_denoise", "Denoise")\n'
            'b = Prop("objects[\'Key\'].energy", "Key")\nc = SceneObject("Teapot")\nd = OperatorButton("wm.quit_blender")'
        )
        found = {p["statementId"]: p["message"] for p in self.checks.problems(answer)}
        self.assertEqual(sorted(found), ["a", "c", "d"])  # b resolves to objects['Key'].data.energy
        self.assertIn("use_denoise", found["a"])

    def test_problems_catch_tools_and_properties_the_scene_does_not_have(self) -> None:
        answer = self.answer(
            'root = Stack([t, b, ok])\nt = Table([Col("Object", q.rows.name)])\n'
            'q = Query("scene_stats", {}, {rows: []})\n'
            "m = Mutation(\"set_property\", {path: \"objects['Clay Sculpt'].modifiers['Detail'].levels_viewport\", "
            "value: 1})\n"
            'b = Button("Fix", Action([@Run(m)]))\nheavy = Query("heaviest_objects", {limit: 3}, {rows: []})\n'
            'ok = Table([Col("Object", heavy.rows.name)])'
        )
        found = {p["statementId"]: p["message"] for p in self.checks.problems(answer)}
        self.assertEqual(sorted(found), ["m", "q"])  # heavy names a real tool
        self.assertIn("heaviest_objects", found["q"])  # the message lists the tools that exist
        self.assertIn("levels_viewport", found["m"])

    def test_problems_catch_state_read_as_a_list_but_declared_as_one_value(self) -> None:
        # A slider stores a list: "$frames[0]" of "$frames = 120" is null until the slider first moves.
        answer = self.answer(
            "root = Stack([s, t])\n$frames = 120\n$lens = [50]\n"
            's = Slider("frames", "discrete", 24, 360, 12, [120], null, null, $frames)\n'
            't = TextContent("Over " + $frames[0] + " frames, lens " + $lens[0] + ", not \\"$x[0]\\"")'
        )
        found = {p["statementId"]: p["message"] for p in self.checks.problems(answer)}
        self.assertEqual(sorted(found), ["$frames"])  # $lens is a list; text inside a string is not code
        self.assertIn("[120]", found["$frames"])
        # Nor is a comment: a repair is never asked for what only a comment mentions.
        commented = self.answer(
            "root = Stack([t])\n$frames = 120\n# read $frames[0] once the slider moves\n"
            't = TextContent("Turntable") // not $frames[0] yet'
        )
        self.assertEqual(self.checks.problems(commented), [])

    def test_the_recorded_answers_have_no_problem_left_to_repair(self) -> None:
        replay = module("replay")
        for path in sorted((Path(replay.__file__).parent / "examples").glob("*.json")):
            recording = json.loads(path.read_text(encoding="utf-8"))
            program = "".join(chunk[1] for chunk in recording["chunks"])
            for repair in recording.get("repairs") or []:
                patch = "".join(chunk[1] for chunk in repair["chunks"])
                program = self.engine.merge(program, patch)
            answer = self.answer(program)
            self.settle(answer)
            with self.subTest(recording=path.name):
                self.assertEqual(
                    [p for p in self.checks.problems(answer) if p["code"] in {"state-shape", "blender-tool"}],
                    [],
                )

    def test_answers_cannot_reach_file_paths(self) -> None:
        answer = self.answer(
            'root = Stack([p, o])\np = Prop("render.filepath", "Output")\n'
            'o = OperatorButton("render.render", "Render", null, {write_still: true, animation: true})\n'
            'm = Mutation("set_property", {path: "render.filepath", value: "C:/out.png"})'
        )
        found = {p["statementId"]: p["message"] for p in self.checks.problems(answer)}
        self.assertIn("file path", found["p"])
        self.assertIn("file path", found["m"])
        layout = self.render(answer)
        alerts = [leaf["args"].get("text", "") for leaf in layout.walk() if leaf["alert"]]
        self.assertTrue(any("write_still" in a for a in alerts))
        self.assertTrue(any("animation" in a for a in alerts))

    def test_an_answer_opens_only_web_links(self) -> None:
        # The system's browser is replaced for the test, so nothing is ever opened for real.
        opened: list[str] = []
        real = self.session.open_in_browser
        self.session.open_in_browser = opened.append
        self.addCleanup(setattr, self.session, "open_in_browser", real)
        answer = self.answer('root = Stack([t])\nt = TextContent("Hi")')
        for url in ("file:///C:/Windows/notepad.exe", "ms-settings:privacy", "javascript:alert(1)"):
            answer.notice = None
            self.session.SESSION.on_action(answer, {"type": "open_url", "params": {"url": url}})
            self.assertIn("only web links", answer.notice or "", url)
        self.assertEqual(opened, [])
        self.session.SESSION.on_action(
            answer, {"type": "open_url", "params": {"url": "https://docs.blender.org"}}
        )
        self.assertEqual(opened, ["https://docs.blender.org"])

    def test_images_load_only_from_web_links(self) -> None:
        images = module("render.images")
        for src in ("file:///C:/Windows/win.ini", "C:/Users/someone/secret.png", "/etc/passwd"):
            self.assertIsNone(images.icon_for(src))
            self.assertNotIn(src, images._state, src)  # no download or file read was started

    def test_an_action_blender_lang_does_not_run_is_shown_not_dropped(self) -> None:
        answer = self.answer('root = Stack([t])\nt = TextContent("Hi")')
        self.session.SESSION.on_action(answer, {"type": "Teleport", "params": {}})
        self.assertIn("Teleport", answer.notice)
        self.assertIn("Teleport", " ".join(self.render_panel(answer)))

    # ─── model service ─────────────────────────────────────────────────────

    def keep_preferences(self) -> Any:
        prefs = module("preferences").get()
        saved = {name: getattr(prefs, name) for name in ("provider", "base_url", "model", "api_key")}
        self.addCleanup(lambda: [setattr(prefs, k, v) for k, v in saved.items()])
        return prefs

    def test_asking_without_a_key_says_what_to_do_and_sends_nothing(self) -> None:
        prefs = self.keep_preferences()
        prefs.provider = "GATEWAY"
        prefs.api_key = ""
        os.environ.pop("THESYS_API_KEY", None)
        answer = self.session.SESSION.ask("Make the mug blue")
        self.assertFalse(answer.streaming)
        self.assertIsNone(answer.stream)  # no request left Blender
        self.assertIn("Preferences", answer.error)
        self.assertIn("Replay", answer.error)

    def test_a_local_server_needs_no_key(self) -> None:
        preferences = module("preferences")
        prefs = self.keep_preferences()
        prefs.provider = "OPENAI"
        prefs.base_url = "http://localhost:1234/v1"
        self.assertFalse(preferences.needs_key())
        prefs.base_url = "https://api.openai.com/v1"
        self.assertTrue(preferences.needs_key())

    def test_stop_drops_the_text_still_on_its_way_and_keeps_the_answer_out_of_the_history(self) -> None:
        import http.server
        import threading

        release = threading.Event()

        def event(text: str) -> bytes:
            return b"data: " + json.dumps({"choices": [{"delta": {"content": text}}]}).encode() + b"\n\n"

        class Slow(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the http.server hook
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(event("root = Stack([t])\n"))
                self.wfile.flush()
                release.wait(5)
                try:
                    for text in ('t = TextContent("late")\n', "x = 1\n"):
                        self.wfile.write(event(text))
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                except ConnectionError:
                    pass  # Blender Lang closed the connection after Stop, as it should

            def log_message(self, *args: Any) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        prefs = self.keep_preferences()
        prefs.provider = "OPENAI"
        prefs.base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        prefs.api_key = ""
        event_loop = self.loop.get_loop()

        answer = self.session.SESSION.ask("Make the mug blue")
        deadline = time.monotonic() + 5
        while not answer.text and time.monotonic() < deadline:
            event_loop.run_until_complete(asyncio.sleep(0.02))
        self.assertEqual(answer.text, "root = Stack([t])\n")
        self.session.SESSION.stop()
        release.set()
        answer.stream._thread.join(5)
        event_loop.run_until_complete(asyncio.sleep(0.1))
        self.assertEqual(answer.text, "root = Stack([t])\n")
        self.assertEqual(answer.error, "Stopped")
        self.assertFalse(answer.streaming)
        self.assertEqual(self.session.SESSION.prompt_history, [])

    def test_stop_and_clear_also_end_a_recorded_answer(self) -> None:
        replay = module("replay")
        recording = replay.Recording(
            prompt="hello", chunks=[(0.0, "root = Stack([t])\n"), (0.3, 't = TextContent("late")')]
        )
        event_loop = self.loop.get_loop()
        answer = self.session.SESSION.replay(recording)
        event_loop.run_until_complete(asyncio.sleep(0.05))
        self.assertTrue(answer.streaming)
        self.session.SESSION.stop()
        event_loop.run_until_complete(asyncio.sleep(0.4))
        self.assertEqual(answer.text, "root = Stack([t])\n")
        self.assertEqual(answer.error, "Stopped")
        self.assertFalse(answer.streaming)

        cleared = self.session.SESSION.replay(recording)
        event_loop.run_until_complete(asyncio.sleep(0.05))
        self.session.SESSION.clear()
        event_loop.run_until_complete(asyncio.sleep(0.4))
        self.assertEqual(cleared.text, "root = Stack([t])\n")
        self.assertEqual(self.session.SESSION.answers, [])

    def test_a_failed_answer_stays_out_of_the_conversation(self) -> None:
        import http.server
        import threading

        class Refuse(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the http.server hook
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                body = b'{"error": {"message": "No key provided."}}'
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refuse)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        prefs = self.keep_preferences()
        prefs.provider = "OPENAI"
        prefs.base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        prefs.api_key = ""
        event_loop = self.loop.get_loop()
        answer = self.session.SESSION.ask("Make the mug blue")
        answer.stream._thread.join(5)
        event_loop.run_until_complete(asyncio.sleep(0.1))
        self.assertIn("No key provided.", answer.error or "")
        self.assertFalse(answer.streaming)
        self.assertEqual(self.session.SESSION.prompt_history, [])

    def test_a_refused_key_reads_as_one_sentence_not_json(self) -> None:
        llm = module("llm")
        body = '{"error": {"message": "No key provided.", "param": null}}'
        message = llm.http_error_message(401, body)
        self.assertIn("No key provided.", message)
        self.assertNotIn("{", message)
        self.assertEqual(llm.http_error_message(500, "upstream timeout"), "HTTP 500: upstream timeout")

    # ─── replay ────────────────────────────────────────────────────────────

    def test_replay_preserves_burst_order_on_a_coarse_clock(self) -> None:
        replay = module("replay")
        event_loop = self.loop.get_loop()
        records = dict(replay.examples())
        self.assertIn("turntable", records)
        for name, recording in records.items():
            streams = [recording.chunks, *(repair["chunks"] for repair in recording.repairs)]
            for index, chunks in enumerate(streams):
                with self.subTest(recording=name, stream=index):
                    received: list[str] = []
                    done = event_loop.create_future()
                    # All deadlines are already due when the loop starts. Equal times stay equal.
                    with patch.object(event_loop, "time", return_value=event_loop.time() - 60):
                        replay.play_chunks(chunks, received.append, lambda fut=done: fut.set_result(None))
                    event_loop.run_until_complete(asyncio.wait_for(done, timeout=2))
                    self.assertEqual(received, [text for _, text in chunks])

    def test_official_interactions_via_blender_fields_and_operators(self) -> None:
        fixtures = ROOT / "tests" / "fixtures" / "openui-1.0"
        spec = json.loads((fixtures / "library.json").read_text(encoding="utf-8"))
        library = self.engine.from_spec(spec, spec["schema"]["actions"])
        cases = sorted(fixtures.rglob("interactions.json"))
        self.assertEqual(len(cases), 12)
        for file in cases:
            with (
                self.subTest(case=file.parent.name),
                patch.object(self.engine, "library", return_value=library),
            ):
                self.run_interaction(file)

    def run_interaction(self, file: Path) -> None:
        self.session.SESSION.clear()
        data = json.loads(file.read_text(encoding="utf-8"))
        program = file.with_name("input.oui").read_text(encoding="utf-8")
        events: list[dict[str, Any]] = []
        calls: list[dict[str, Any]] = []
        tools: dict[str, Any] = {}

        def tool(step: dict[str, Any]) -> None:
            def invoke(args: dict[str, Any]) -> Any:
                call = {"tool": step["tool"], "args": args}
                if not calls or calls[-1] != call:
                    calls.append(call)
                return step["result"]

            tools[step["tool"]] = invoke

        steps = list(data["interactions"])
        while steps and "tool" in steps[0]:
            tool(steps.pop(0))
        with (
            patch.object(
                self.session.SESSION, "on_action", side_effect=lambda _, event: events.append(event)
            ),
            patch.object(module("scene.tools"), "SceneTools", return_value=tools),
        ):
            answer = self.answer(program)
            self.settle(answer)
            for step in steps:
                layout = self.render(answer)
                if "tool" in step:
                    tool(step)
                elif "type" in step:
                    sid, value = step["type"]
                    self.assertIn(sid + " = Input(", program)
                    props = layout.calls("prop")
                    self.assertEqual(len(props), 1)
                    setattr(bpy.context.window_manager.blender_lang_fields, props[0]["args"]["prop"], value)
                else:
                    label = program.split(step["click"] + ' = Button("', 1)[1].split('"', 1)[0]
                    self.click(answer, label)
                self.settle(answer)
        expected = data["expected"]
        self.assertEqual(len(events), len(expected["events"]))
        for got, want in zip(events, expected["events"], strict=True):
            for key, value in want.items():
                self.assertEqual(got.get(key), value)
        for key, value in expected.get("state", {}).items():
            self.assertEqual(answer.view.store.get(key), value)
        if "toolCalls" in expected:
            self.assertEqual(calls, expected["toolCalls"])

    def click(self, answer: Any, label: str) -> None:
        self.assertEqual(
            bpy.ops.blender_lang.action(answer_id=answer.id, action_key=self.button_key(answer, label)),
            {"FINISHED"},
        )
        self.settle(answer)

    def test_query_cannot_change_the_scene_or_leave_a_partial_modifier(self) -> None:
        scene = bpy.context.scene
        before = scene.cycles.samples
        answer = self.answer(
            'root = Stack([TextContent("" + q.samples)])\nq = Query("set_render", {samples: 11}, {})'
        )
        self.settle(answer)
        self.assertEqual(scene.cycles.samples, before)
        self.assertTrue(self.checks.tool_problems(answer.program))
        tools = module("scene.tools")
        obj = scene.objects["Mug"]
        count = len(obj.modifiers)
        with self.assertRaises(tools.ToolError):
            tools.add_modifier({"object": obj.name, "type": "DECIMATE", "settings": {"unknown": 1}})
        self.assertEqual(len(obj.modifiers), count)

    def test_the_recorded_examples_fit_a_second_studio(self) -> None:
        self.assertEqual(bpy.ops.blender_lang.studio(), {"FINISHED"})
        try:
            records = dict(module("replay").examples())
            self.assertEqual(sorted(records), ["cactus", "glaze", "lighting", "slow-render", "turntable"])
            for name, rec in records.items():
                bound = module("scene.studio").bind(bpy.context.scene, rec)
                self.assertEqual([x[0] for x in bound.chunks], [x[0] for x in rec.chunks])
                program = bound.text
                for step in [*bound.repairs, *bound.followups]:
                    program = self.engine.merge(program, "".join(c[1] for c in step["chunks"]))
                answer = self.answer(program)
                self.settle(answer)
                self.render(answer)
                self.assertFalse(self.checks.problems(answer), name)
        finally:
            bpy.ops.blender_lang.studio(back=True)

    def roughness(self, obj: Any) -> Any:
        return module("scene.nodes").principled_node(obj.active_material).inputs["Roughness"]

    def draw_pins(self) -> Layout:
        pins = module("ui.pins")
        pins.tick()
        layout = Layout()
        pins.draw(bpy.context, layout, 420.0)
        return layout

    def test_pinned_controls_are_an_openui_program_that_follows_the_selection(self) -> None:
        original = bpy.context.scene
        session = self.session.SESSION
        self.assertEqual(bpy.ops.blender_lang.studio(), {"FINISHED"})
        try:
            roles = {obj.get("blender_lang_role"): obj for obj in bpy.context.scene.objects}
            mug, clay = roles["Mug"], roles["Clay Sculpt"]
            bpy.ops.blender_lang.select_object(name=mug.name)
            rec = module("scene.studio").bind(bpy.context.scene, dict(module("replay").examples())["glaze"])
            # Roughness has arrived and the rest of the answer has not: the control works and can be pinned.
            early = self.answer(rec.text.split("coat = ")[0], streaming=True)
            early.followups = list(rec.followups)
            self.assertEqual(bpy.ops.blender_lang.pin(answer_id=early.id), {"FINISHED"})
            self.assertEqual(len(self.draw_pins().calls("prop")), 1)
            self.roughness(mug).default_value = 0.17
            early.text, early.streaming = rec.text, False
            early.update()
            self.assertEqual(len(self.draw_pins().calls("prop")), 3)
            # The recorded edit adds a slider to the answer, and to the pinned controls with it.
            self.assertEqual(bpy.ops.blender_lang.follow_up(answer_id=early.id), {"FINISHED"})
            while early.streaming:
                self.loop._step()
                time.sleep(0.005)
            early.update()
            self.assertFalse(self.checks.problems(early))
            labels = [leaf["args"]["text"] for leaf in self.draw_pins().calls("prop")]
            self.assertIn("Metallic", labels)
            self.assertEqual(len(labels), 4)
            # What is pinned is OpenUI Lang: no name of this mug is left in it.
            saved = module("preferences").get().pinned_program
            self.assertIn("root = Card([c1, c2, c3, c4]", saved)
            self.assertIn('"material.node_tree', saved)
            self.assertNotIn("Mug", saved)
            # On another material whose shader node has another name, the same program edits that material.
            session.clear()
            bpy.ops.blender_lang.select_object(name=clay.name)
            module("scene.nodes").principled_node(clay.active_material).name = "Skin shader"
            owners = [leaf["args"]["data"] for leaf in self.draw_pins().calls("prop")]
            self.assertIn(self.roughness(clay), owners)
            self.assertAlmostEqual(self.roughness(mug).default_value, 0.17, places=5)
        finally:
            bpy.ops.blender_lang.pin(remove=True)
            bpy.ops.blender_lang.studio(back=True)
        self.assertIsNone(session.pin)
        self.assertEqual(bpy.context.scene, original)

    def test_pinned_controls_wait_for_a_click_after_another_file_opens(self) -> None:
        preferences = module("preferences").get()
        preferences.pinned_program = (
            'root = Card([c1], "clear")\nc1 = Prop("object.location", "Place", false, false)'
        )
        try:
            self.session.SESSION.pin_enabled = False
            bpy.context.view_layer.objects.active = bpy.data.objects["Mug"]
            layout = self.draw_pins()
            self.assertIn(
                "Enable controls for this file", [c["args"].get("text") for c in layout.calls("operator")]
            )
            self.assertFalse(layout.calls("prop")[0]["enabled"])
            bpy.ops.blender_lang.pin()
            self.assertTrue(self.draw_pins().calls("prop")[0]["enabled"])
        finally:
            bpy.ops.blender_lang.pin(remove=True)

    def test_the_pin_button_check_is_worked_out_once_per_state(self) -> None:
        answer = self.answer('root = Stack([p])\np = Prop("scene.render.resolution_x", "Width")')
        pins = module("ui.pins")
        with patch(f"{MODULE}.ui.pins.checks.created_names", wraps=self.checks.created_names) as created:
            self.assertTrue(pins.available(bpy.context, answer))
            self.assertTrue(pins.available(bpy.context, answer))
            self.assertEqual(created.call_count, 1)
            # A new state (more text, then a new tree) is worked out again.
            answer.text += "\n"
            answer.update()
            self.assertTrue(pins.available(bpy.context, answer))
            self.assertEqual(created.call_count, 2)
            answer.text = 'root = Stack([t])\nt = TextContent("Hi")'
            answer.update()
            self.assertFalse(pins.available(bpy.context, answer))
            self.assertEqual(created.call_count, 3)

    def test_a_control_waits_for_what_a_button_of_its_answer_adds(self) -> None:
        answer = self.answer(
            'root = Stack([add, width, lamp, gone])\nadd = Button("Round the edges", @Run(bevel), "primary")\n'
            'bevel = Mutation("add_modifier", {object: "Mug", type: "BEVEL", name: "Soft edge", settings: {width: 0.002}})\n'
            "width = Prop(\"objects['Mug'].modifiers['Soft edge'].width\", \"Width\", true)\n"
            'lamp = Prop("objects[\'Key\'].data.energy", "Key power")\n'
            'gone = Prop("objects[\'Teapot\'].location", "Teapot")'
        )
        # The bevel is on its way, so only the teapot goes back to the model.
        self.assertEqual([p["statementId"] for p in self.checks.problems(answer)], ["gone"])
        layout = self.render(answer)
        self.assertIn("Width: waits for Soft edge", layout.texts())
        self.assertIn("Teapot: not on this selection", layout.texts())
        self.assertEqual([leaf for leaf in layout.walk() if leaf["alert"]], [])
        mug = bpy.data.objects["Mug"]
        try:
            self.click(answer, "Round the edges")
            self.assertIn("Width", [c["args"].get("text") for c in self.render(answer).calls("prop")])
        finally:
            mug.modifiers.remove(mug.modifiers["Soft edge"])

    # ─── makers outside Blender ────────────────────────────────────────────

    MAKE = (
        'root = Stack([tbl, turn])\nmakers = Query("find_makers", {kind: "model"}, {rows: [], count: 0, balance: ""})\n'
        'tbl = Table([Col("Maker", makers.rows.name), Col("Make it", @Each(makers.rows, "m", '
        'Button(m.price, Action([@Set($maker, m.maker), @Run(crate)]), "primary")))])\n$maker = ""\n'
        'crate = Mutation("make_object", {prompt: "a small crate", name: "Crate", maker: $maker, height: 0.05, '
        'next_to: "Mug"})\nturn = Prop("objects[\'Crate\'].rotation_euler[2]", "Turn")'
    )

    def crate(self, folder: str) -> Path:
        """A model file as a maker would return it: two parts under an empty, off its origin, with maps."""
        path = Path(folder) / "crate.glb"
        scene = bpy.context.scene
        kept = set(scene.objects)
        parent = bpy.data.objects.new("world", None)
        scene.collection.objects.link(parent)
        for x in (4.0, 5.0):
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(x, 0, 3))
            bpy.context.object.parent = parent
        made = [o for o in scene.objects if o not in kept]
        for obj in scene.objects:
            obj.select_set(obj in made)
        bpy.ops.export_scene.gltf(filepath=str(path), use_selection=True)
        for obj in made:
            bpy.data.objects.remove(obj)
        return path

    def made_answer(self, path: Path) -> Any:
        answer = self.session.Answer(prompt="a crate", streaming=False, text=self.MAKE)
        row = {"maker": "acme /sculpt", "name": "Sculptor", "does": "", "price": "$0.20", "wait": "85 s"}
        answer.runs = [
            {"tool": "find_makers", "result": {"rows": [row], "count": 1, "balance": "$0.80"}},
            {"tool": "make_object", "maker": "Sculptor", "cost": 0.2, "seconds": 84.6, "file": str(path)},
        ]
        self.session.SESSION.answers.append(answer)
        answer.update()
        self.settle(answer)
        return answer

    def until(self, done: Any, seconds: float = 10.0) -> None:
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            self.loop._step()
            time.sleep(0.005)
        self.assertTrue(done())

    def forget_crates(self) -> None:
        for obj in [o for o in bpy.data.objects if o.name.startswith("Crate")]:
            bpy.data.objects.remove(obj)
        for material in [m for m in bpy.data.materials if m.name.startswith("Crate")]:
            bpy.data.materials.remove(material)

    def test_a_made_object_arrives_beside_its_neighbour_and_its_controls_wake_up(self) -> None:
        makers = module("scene.makers")
        with tempfile.TemporaryDirectory() as folder, patch.object(makers, "REPLAY_SECONDS", 0.2):
            answer = self.made_answer(self.crate(folder))
            layout = self.render(answer)
            self.assertIn("Sculptor", layout.texts())
            self.assertIn("Turn: waits for Crate", layout.texts())
            try:
                started = time.monotonic()
                key = self.button_key(answer, "$0.20")
                self.assertEqual(
                    bpy.ops.blender_lang.action(answer_id=answer.id, action_key=key), {"FINISHED"}
                )
                # The button returns at once and Blender goes on; the panel says who is at work.
                self.assertLess(time.monotonic() - started, 0.15)
                self.assertTrue(self.session.SESSION.making)
                self.assertTrue(any("Sculptor makes Crate" in t for t in self.render_panel(answer)))
                self.until(lambda: not self.session.SESSION.making and "Crate" in bpy.data.objects)
                self.settle(answer)
                crate = bpy.data.objects["Crate"]
                low, high = makers._bounds([crate])
                mug_low, mug_high = makers._bounds([bpy.data.objects["Mug"]])
                self.assertAlmostEqual(high.z - low.z, 0.05, places=4)
                self.assertAlmostEqual(low.z, mug_low.z, places=4)
                self.assertTrue(low.x > mug_high.x or high.x < mug_low.x)
                self.assertEqual(len([o for o in bpy.data.objects if o.name.startswith("Crate")]), 1)
                self.assertNotIn("Turn: waits for Crate", self.render(answer).texts())
                self.assertIn("Turn", [c["args"].get("text") for c in self.render(answer).calls("prop")])
                self.assertEqual(
                    answer.notice, "Recorded run. Sculptor made this in 85 s for $0.20, through Monid."
                )
            finally:
                self.forget_crates()

    def test_an_object_made_beside_something_the_scene_lacks_is_sent_back(self) -> None:
        answer = self.answer(self.MAKE.replace('next_to: "Mug"', 'next_to: "Kettle"'))
        found = [p["message"] for p in self.checks.problems(answer) if p["code"] == "blender-tool"]
        self.assertEqual(len(found), 1)
        self.assertIn("there is no 'Kettle' in this scene; it has", found[0])

    def test_an_axis_written_as_python_reads_it_binds(self) -> None:
        paths = module("scene.paths")
        for path, index in (("objects['Mug'].location.x", 0), ("objects['Mug'].rotation_euler.z", 2)):
            binding = paths.resolve(path)
            self.assertEqual((binding.index, binding.prop), (index, path.split(".")[1]))
        with self.assertRaises(paths.PathError):
            paths.resolve("objects['Mug'].name.x")

    def test_a_query_listed_among_widgets_is_sent_back_and_draws_nothing(self) -> None:
        program = self.MAKE.replace("Stack([tbl, turn])", "Stack([tbl, makers, crate, turn])")
        with tempfile.TemporaryDirectory() as folder, patch.object(self, "MAKE", program):
            answer = self.made_answer(Path(folder) / "unused.glb")
            found = [p for p in self.checks.problems(answer) if p["code"] == "data-as-widget"]
            self.assertEqual(
                [p["message"].split(",")[0] for p in found], ["makers is a Query", "crate is a Mutation"]
            )
            texts = " ".join(self.render(answer).texts())
            self.assertNotIn("status", texts)
            self.assertNotIn("balance", texts)

    def test_a_made_object_stands_where_the_user_sees_it(self) -> None:
        makers = module("scene.makers")
        mug = bpy.data.objects["Mug"]
        with tempfile.TemporaryDirectory() as folder:
            path = self.crate(folder)
            try:
                # The sidebar covers everything right of the mug, so the left side wins.
                hidden = lambda _view, box, _others: float(box[1].x > 0.05)  # noqa: E731
                with patch.object(makers, "_hidden", hidden):
                    crate = makers.place(makers.import_model(path, "Crate"), mug, 0.05)
                self.assertLess(makers._bounds([crate])[1].x, makers._bounds([mug])[0].x)
                # A spot something already stands on is never taken, however well it is seen.
                second = makers.place(makers.import_model(path, "Crate"), mug, 0.05)
                with patch.object(makers, "_hidden", hidden):
                    third = makers.place(makers.import_model(path, "Crate"), mug, 0.05)
                boxes = [makers._bounds([o]) for o in (crate, second, third)]
                for a, b in ((0, 1), (0, 2), (1, 2)):
                    apart = any(
                        boxes[a][1][i] <= boxes[b][0][i] or boxes[b][1][i] <= boxes[a][0][i] for i in (0, 1)
                    )
                    self.assertTrue(apart, (a, b))
            finally:
                self.forget_crates()

    def test_a_narrow_table_gives_a_column_the_width_its_text_needs(self) -> None:
        tables = module("render.components.tables")
        rows = '[Col("Maker", ["Tripo h-series", "Meshy, mesh only"]), Col("Wait", ["85 s", "44 s"]), Col("Price", ["$0.20", "$0.15"])]'
        answer = self.answer(f"root = Stack([t])\nt = Table({rows})")
        context = self.context_module.DrawContext(answer=answer, layout=Layout(), width=300.0)
        cols = [{"label": "Maker"}, {"label": "Wait"}, {"label": "Price"}]
        data = [["Tripo h-series", "Meshy, mesh only"], ["85 s", "44 s"], ["$0.20", "$0.15"]]
        widths = tables._widths(context, cols, data, [0, 1])
        self.assertGreater(widths[0], 2 * widths[1])
        context.width = 900.0
        self.assertIsNone(tables._widths(context, cols, data, [0, 1]))
        self.assertIn("Tripo h-series", self.render(answer).texts())

    def test_the_newest_made_object_has_the_name_its_controls_use(self) -> None:
        makers = module("scene.makers")
        with tempfile.TemporaryDirectory() as folder:
            path = self.crate(folder)
            try:
                first = makers.import_model(path, "Crate")
                second = makers.import_model(path, "Crate")
                self.assertEqual(second.name, "Crate")
                self.assertNotEqual(first.name, "Crate")
                own = bpy.data.objects["Mug"]
                third = makers.import_model(path, "Mug")  # the user's own object keeps its name
                self.assertEqual(own.name, "Mug")
                bpy.data.objects.remove(third)
            finally:
                self.forget_crates()

    def test_stop_ends_a_run_and_leaves_the_scene_alone(self) -> None:
        makers = module("scene.makers")
        with tempfile.TemporaryDirectory() as folder, patch.object(makers, "REPLAY_SECONDS", 0.2):
            answer = self.made_answer(self.crate(folder))
            self.render(answer)
            before = len(bpy.data.objects)
            bpy.ops.blender_lang.action(answer_id=answer.id, action_key=self.button_key(answer, "$0.20"))
            self.session.SESSION.stop()
            self.until(lambda: not self.session.SESSION.making)
            self.settle(answer)
            self.assertEqual(len(bpy.data.objects), before)
            self.assertEqual(answer.notice, "Stopped")

    def test_a_run_above_the_limit_is_refused_before_anything_is_spent(self) -> None:
        makers, monid = module("scene.makers"), module("monid")
        prefs = module("preferences").get()
        ran: list[Any] = []

        class Client:
            def makers(self, _kind: str) -> list[Any]:
                return [self.maker("acme", "/sculpt", "model", "")]

            def maker(self, provider: str, endpoint: str, _kind: str, prompt: str) -> Any:
                return monid.Maker(
                    provider, endpoint, "Sculptor", "", {"prompt": prompt, "texture": True}, 0.9, True
                )

            def balance(self) -> float:
                return 5.0

            def make(self, *args: Any) -> Any:
                ran.append(args)

        prefs.monid_key = "test"
        makers._listed.clear()
        try:
            with patch.object(makers, "_client", Client):
                answer = self.answer(self.MAKE)
                self.until(lambda: "Sculptor" in self.render(answer).texts())
                bpy.ops.blender_lang.action(answer_id=answer.id, action_key=self.button_key(answer, "$0.90"))
                self.settle(answer)
                self.until(lambda: any("more than the $0.50" in str(e) for e in answer.errors()))
                self.assertEqual(ran, [])
        finally:
            prefs.monid_key = ""
            makers._listed.clear()

    def test_the_model_hears_about_makers_only_with_a_key(self) -> None:
        self.assertNotIn("make_object", self.engine.system_prompt())
        self.assertIn("make_object", self.engine.system_prompt(makers=True))
        with patch.dict(os.environ, {"MONID_API_KEY": ""}):
            answer = self.answer(self.MAKE)
            self.settle(answer)
            self.assertIn("app.monid.ai", answer.notice)

    def test_a_pattern_wraps_the_glaze_and_replaces_the_one_before(self) -> None:
        makers = module("scene.makers")
        glaze = bpy.data.materials["Mug Glaze"]
        with tempfile.TemporaryDirectory() as folder:
            image = bpy.data.images.new("made", 8, 8)
            image.filepath_raw, image.file_format = str(Path(folder) / "made.png"), "PNG"
            image.save()
            try:
                for _ in range(2):
                    makers.paint(glaze, Path(folder) / "made.png", 2.0)
                added = [n for n in glaze.node_tree.nodes if n.get("blender_lang_pattern")]
                self.assertEqual(len(added), 3)
                node = module("scene.context").principled_node(glaze)
                self.assertEqual(node.inputs["Base Color"].links[0].from_node.type, "TEX_IMAGE")
                self.assertTrue(node.inputs["Base Color"].links[0].from_node.image.packed_file)
            finally:
                for n in [n for n in glaze.node_tree.nodes if n.get("blender_lang_pattern")]:
                    glaze.node_tree.nodes.remove(n)

    def test_live_studio_changes_and_turntable_result(self) -> None:
        bpy.ops.blender_lang.studio()
        try:
            scene = bpy.context.scene
            studio = module("scene.studio")
            records = dict(module("replay").examples())
            answer = self.answer(studio.bind(scene, records["slow-render"]).text)
            self.settle(answer)
            self.render(answer)
            self.click(answer, "Simplify and denoise")
            texts = " ".join(self.render(answer).texts()).replace(",", "")
            heavy = module("scene.tools").heaviest_objects({})
            self.assertIn(str(heavy["rows"][0]["faces"]), texts)
            self.assertIn(str(heavy["total_faces"]), texts)
            self.assertIn("Denoise is ON", texts)
            self.assertIn("256", texts)
            self.assertNotIn("4096", texts)
            self.assertEqual(scene.cycles.samples, 256)
            self.assertTrue(scene.cycles.use_denoising)
            scene.cycles.samples = 117
            self.session._refresh(None)
            self.settle(answer)
            self.assertIn("117", " ".join(self.render(answer).texts()))
            rec = studio.bind(scene, records["turntable"])
            program = self.engine.merge(rec.text, "".join(c[1] for c in rec.repairs[0]["chunks"]))
            answer = self.answer(program)
            self.settle(answer)
            self.render(answer)
            self.click(answer, "Build turntable")
            text = " ".join(self.render(answer).texts())
            self.assertIn(scene.camera.name, text)
            self.assertIn("120 frames", text)
            self.assertIn("0.6 m", text)
            self.assertNotIn("null", text)
            self.assertTrue(
                self.checks.state_problems(program.replace("turntable.data.camera", "turntable.camera"))
            )
        finally:
            bpy.ops.blender_lang.studio(back=True)

    def test_recorded_answer_replays_with_its_chunks(self) -> None:
        replay = module("replay")
        recording = replay.Recording(
            prompt="hello", chunks=[(0.0, "root = Stack([t])\n"), (0.01, 't = TextContent("Hi")')]
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "r.json"
            replay.save(recording, path)
            loaded = replay.load(path)
        answer = self.session.SESSION.replay(loaded)
        event_loop = self.loop.get_loop()
        event_loop.run_until_complete(asyncio.sleep(0.1))
        answer.update()
        self.assertFalse(answer.streaming)
        self.assertIn("Hi", self.render(answer).texts())


if __name__ == "__main__":
    argv = [sys.argv[0]] + (sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    result = unittest.main(argv=argv, exit=False, verbosity=2).result
    sys.exit(0 if result.wasSuccessful() else 1)
