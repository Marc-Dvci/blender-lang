"""Builds and installs the extension, then runs tests/blender inside Blender in background mode.

Usage: python scripts/blender_tests.py [--blender PATH] [-k PATTERN]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_extension  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--blender")
    parser.add_argument("-k", dest="pattern")
    args = parser.parse_args()
    blender = build_extension.find_blender(args.blender)
    build_extension.build_wheel()
    package = build_extension.build_zip(blender)
    build_extension.install(blender, package)
    extra = ["-k", args.pattern] if args.pattern else []
    result = subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "-P",
            str(ROOT / "tests" / "blender" / "test_extension.py"),
            "--",
            *extra,
        ],
        env=build_extension.blender_env(),
    )
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
