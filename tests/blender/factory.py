"""Exercise the installed package on a factory file, with no source tree imports."""

import importlib
import time
import types
from pathlib import Path

import bpy

module = "bl_ext.user_default.blender_lang"
bpy.ops.preferences.addon_enable(module=module)


def get(name):
    return importlib.import_module(module + "." + name)


studio = get("scene.studio")
session = get("session").SESSION
loop = get("loop")
original = bpy.context.scene
cube = original.objects["Cube"]
cube.location.x = 3.14
assert bpy.ops.blender_lang.studio() == {"FINISHED"}
scene = bpy.context.scene
assert scene != original and scene.camera.name != "Camera"
examples = dict(get("replay").examples())
assert set(examples) == {"cactus", "glaze", "lighting", "slow-render", "turntable"}
for name, record in examples.items():
    bound = studio.bind(scene, record)
    expected = bound.text
    for repair in bound.repairs:
        expected = get("engine").merge(expected, "".join(c[1] for c in repair["chunks"]))
    assert bpy.ops.blender_lang.replay(recording=name) == {"FINISHED"}
    answer = session.answers[-1]
    t = time.monotonic()
    first = None
    while answer.streaming and time.monotonic() - t < 40:
        interval = loop._step()
        assert (
            expected
            if answer.base_program is None and not bound.repairs
            else (
                bound.text
                if answer.base_program is None
                else "".join(c[1] for c in bound.repairs[0]["chunks"])
            )
        ).startswith(answer.text)
        if name == "glaze" and first is None and "Roughness" in get("ui.pins").program(answer, ("", "")):
            first = round(time.monotonic() - t, 2)
            mug = next(o for o in scene.objects if o.get("blender_lang_role") == "Mug")
            rough = get("scene.nodes").principled_node(mug.active_material).inputs["Roughness"]
            rough.default_value = 0.25
        time.sleep(min(interval, 1 / 60))
    for _ in range(10):
        loop._step()
    assert not answer.streaming and answer.program == expected
    if name == "glaze":
        assert first and abs(rough.default_value - 0.25) < 1e-6
        # The edit that follows adds a control and leaves the value set during the stream.
        assert bpy.ops.blender_lang.follow_up(answer_id=answer.id) == {"FINISHED"}
        while answer.streaming:
            time.sleep(min(loop._step(), 1 / 60))
        loop._step()
        assert "Metallic" in answer.program and abs(rough.default_value - 0.25) < 1e-6
    if name == "cactus":
        # The recorded run needs no key: press the maker, and the object arrives in the scene.
        recorder = types.SimpleNamespace()
        exec((Path(__file__).parent / "recorder.py").read_text(encoding="utf-8"), recorder.__dict__)
        for _ in range(2):
            context = get("render.context").DrawContext(answer=answer, layout=recorder.Layout(), width=420.0)
            get("render.draw").draw_value(context, get("engine").root(answer.tree))
            get("render.fields").flush()
        key = next(k for k, entry in answer._actions.items() if "$0.20" in entry.label)
        assert bpy.ops.blender_lang.action(answer_id=answer.id, action_key=key) == {"FINISHED"}
        assert answer.making is not None and "Cactus" not in scene.objects
        while answer.making is not None:
            time.sleep(min(loop._step(), 1 / 60))
        cactus = scene.objects["Cactus"]
        assert 0.03 < cactus.dimensions.z < 0.3 and "Tripo" in answer.notice, (
            cactus.dimensions,
            answer.notice,
        )
    issues = get("checks").problems(answer)
    print(
        bpy.app.version_string,
        name,
        round(time.monotonic() - t, 2),
        "seconds, first roughness",
        first,
        "issues",
        issues,
        flush=True,
    )
    assert not issues
assert bpy.ops.blender_lang.studio(back=True) == {"FINISHED"}
assert bpy.context.scene == original and abs(cube.location.x - 3.14) < 1e-6
print("FACTORY PASS")
