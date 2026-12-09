"""Builds the installable extension: dist/blender_lang-<version>.zip.

1. Builds the ``openui_lang`` wheel from ``src/`` into ``extension/blender_lang/wheels/``.
2. Runs Blender's own packager (``blender --command extension build``), which also validates the
   manifest.

Usage: python scripts/build_extension.py [--blender PATH] [--install]

``--install`` then installs the zip into an isolated Blender user folder (``.blender-user/``), the
same way a user installs it from disk, so tests never touch your own Blender preferences.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "extension" / "blender_lang"
DIST = ROOT / "dist"
USER_DIR = ROOT / ".blender-user"


def find_blender(explicit: str | None) -> str:
    candidates = [explicit, os.environ.get("BLENDER"), shutil.which("blender")]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    sys.exit("Blender not found: pass --blender PATH or set BLENDER")


def build_wheel() -> Path:
    wheels = EXTENSION / "wheels"
    shutil.rmtree(wheels, ignore_errors=True)
    wheels.mkdir(parents=True)
    # The PEP 517 hook of the build backend in pyproject.toml (hatchling, a dev dependency).
    subprocess.run(
        [sys.executable, "-c", f"from hatchling.build import build_wheel; build_wheel({str(wheels)!r})"],
        check=True,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
    )
    built = sorted(wheels.glob("openui_lang-*.whl"))
    if len(built) != 1:
        sys.exit(f"expected one wheel, found {built}")
    manifest = tomllib.loads((EXTENSION / "blender_manifest.toml").read_text(encoding="utf-8"))
    listed = [Path(w).name for w in manifest.get("wheels", [])]
    if built[0].name not in listed:
        sys.exit(f"blender_manifest.toml lists {listed}, built {built[0].name}")
    return built[0]


def blender_env() -> dict[str, str]:
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(USER_DIR)
    return env


def build_zip(blender: str) -> Path:
    DIST.mkdir(exist_ok=True)
    subprocess.run(
        [
            blender,
            "--factory-startup",
            "--command",
            "extension",
            "build",
            "--source-dir",
            str(EXTENSION),
            "--output-dir",
            str(DIST),
        ],
        check=True,
        env=blender_env(),
    )
    zips = sorted(DIST.glob("blender_lang-*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1]


def install(blender: str, package: Path) -> None:
    subprocess.run(
        [
            blender,
            "--factory-startup",
            "--command",
            "extension",
            "install-file",
            "-r",
            "user_default",
            "--enable",
            str(package),
        ],
        check=True,
        env=blender_env(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--blender")
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    blender = find_blender(args.blender)
    wheel = build_wheel()
    print(f"wheel  {wheel.relative_to(ROOT)}")
    package = build_zip(blender)
    print(f"zip    {package.relative_to(ROOT)}")
    if args.install:
        install(blender, package)
        print(f"installed into {USER_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
