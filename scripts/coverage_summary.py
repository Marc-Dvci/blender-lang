"""Write the coverage of openui_lang as a Markdown table, one row per module, for the CI run page.

Usage: python scripts/coverage_summary.py coverage.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(path: str) -> None:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    total = data["totals"]
    print(
        f"\n#### Coverage of the language core: {total['percent_covered']:.1f} % "
        f"({total['covered_lines']}/{total['num_statements']} lines, "
        f"{total['covered_branches']}/{total['num_branches']} branches)\n"
    )
    print("| Module | Lines | Branches | Total |")
    print("|---|---:|---:|---:|")
    for name, entry in sorted(data["files"].items()):
        summary = entry["summary"]
        if not summary["num_statements"]:
            continue
        lines = 100 * summary["covered_lines"] / summary["num_statements"]
        branches = (
            100 * summary["covered_branches"] / summary["num_branches"] if summary["num_branches"] else 100.0
        )
        module = name.replace("\\", "/").split("openui_lang/", 1)[-1]
        print(f"| `{module}` | {lines:.0f} % | {branches:.0f} % | {summary['percent_covered']:.0f} % |")


if __name__ == "__main__":
    main(sys.argv[1])
