"""Builds examples/studio.blend, the scene the recorded answers were made on.

Run: blender -b --factory-startup -P scripts/build_demo_scene.py -- <output.blend>

The shipped studio.blend is saved by Blender 5.2; on 4.2 to 4.5, run this script to make one.

A ceramic mug on a table in a small studio (three area lights and a camera), a teapot-sized sculpt
that holds most of the scene's faces, and a Cycles setup with more samples than it needs: the
three example questions (a glaze, a slow render, a turntable) all have something real to act on.
"""

from __future__ import annotations

import sys
from pathlib import Path

import bpy


def build() -> None:
    """Create a standalone file in a background Blender process."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extension/blender_lang/scene"))
    import studio

    bpy.ops.wm.read_factory_settings(use_empty=True)
    studio.populate()


def main() -> None:
    out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "studio.blend"
    build()
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
    print(f"saved {out}")


if __name__ == "__main__":
    main()
