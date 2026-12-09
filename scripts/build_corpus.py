"""Collects the OpenUI Lang programs the differential test compares on: tests/differential/corpus.json.

Sources, all from the OpenUI repository (MIT): the conformance fixtures, every program in a fenced
block of the docs and spec, and the examples of the default library's prompt options. Each entry
keeps where it came from.

Usage: python scripts/build_corpus.py <path to a checkout of thesysdev/openui>
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "differential" / "corpus.json"
FENCE = re.compile(r"^```([\w-]*)[^\n]*\n(.*?)^```", re.S | re.M)
STATEMENT = re.compile(r"^\$?\w+\s*=(?!=)", re.M)


def from_docs(repo: Path) -> list[dict[str, str]]:
    found = []
    paths = [*repo.glob("docs/**/*.md"), *repo.glob("docs/**/*.mdx"), *repo.glob("spec/*.md")]
    for path in sorted(p for p in paths if p.is_file()):
        text = path.read_text(encoding="utf-8")
        for index, match in enumerate(FENCE.finditer(text)):
            lang, body = match.group(1), match.group(2)
            if lang not in {"openui-lang", "openui", "text", ""}:
                continue
            lines = [
                line
                for line in body.strip().splitlines()
                if line.strip() and not line.lstrip().startswith(("//", "#"))
            ]
            if not lines or not STATEMENT.match(lines[0]) or "(" not in body:
                continue
            found.append(
                {"source": f"{path.relative_to(repo).as_posix()}#{index}", "program": body.strip("\n")}
            )
    return found


def from_fixtures() -> list[dict[str, str]]:
    found = []
    fixtures = ROOT / "tests" / "fixtures" / "openui-1.0"
    for case in sorted(p for p in fixtures.glob("*/*") if p.is_dir()):
        if (case / "chunks.json").exists():
            program = "".join(json.loads((case / "chunks.json").read_text(encoding="utf-8")))
        elif (case / "input.oui").exists():
            program = (case / "input.oui").read_text(encoding="utf-8")
        else:
            continue
        found.append({"source": f"fixtures/{case.parent.name}/{case.name}", "program": program})
    return found


def from_prompt_examples() -> list[dict[str, str]]:
    options = json.loads(
        (ROOT / "extension" / "blender_lang" / "data" / "openui-prompt-options.json").read_text(
            encoding="utf-8"
        )
    )
    found = []
    for index, example in enumerate(options.get("examples", [])):
        body = "\n".join(
            line for line in example.splitlines() if STATEMENT.match(line) or line.startswith(" ")
        )
        if body:
            found.append({"source": f"react-ui openuiPromptOptions.examples[{index}]", "program": body})
    return found


def main() -> None:
    repo = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "ref" / "openui"
    corpus = [*from_fixtures(), *from_docs(repo), *from_prompt_examples()]
    seen: set[str] = set()
    unique = [c for c in corpus if not (c["program"] in seen or seen.add(c["program"]))]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(unique, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(unique)} programs -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
