"""Structural validator for a library spec. Port of lang-core src/parser/validate-library.ts."""

from __future__ import annotations

import re
from typing import Any

_REF_PATTERN = re.compile(r"^#/\$defs/(.+)$")


def _is_plain_object(value: Any) -> bool:
    return isinstance(value, dict)


def _collect_ref_issues(
    node: Any, path: str, def_names: set[str], issues: list[dict[str, Any]]
) -> None:
    if isinstance(node, list):
        for i, item in enumerate(node):
            _collect_ref_issues(item, f"{path}/{i}", def_names, issues)
        return
    if not _is_plain_object(node):
        return
    ref = node.get("$ref")
    if isinstance(ref, str):
        match = _REF_PATTERN.match(ref)
        if not match or match.group(1) not in def_names:
            issues.append(
                {
                    "code": "unresolved-ref",
                    "message": (
                        f'Unresolvable $ref "{ref}" at {path} — refs must be "#/$defs/<name>" '
                        "pointing at a component in $defs."
                    ),
                    "path": path,
                }
            )
    for key, value in node.items():
        if key == "$ref":
            continue
        _collect_ref_issues(value, f"{path}/{key}", def_names, issues)


def validate_chat_library(library: Any) -> list[dict[str, Any]]:
    """Structural validation of a library spec. Returns ALL issues found (empty = valid)."""
    issues: list[dict[str, Any]] = []

    if not _is_plain_object(library):
        return [{"code": "invalid-shape", "message": "chatLibrary must be an object."}]

    root = library.get("root")
    schema = library.get("schema")
    component_groups = library.get("componentGroups")

    if root is not None and (not isinstance(root, str) or len(root) == 0):
        issues.append(
            {
                "code": "invalid-shape",
                "message": "chatLibrary.root, when present, must be a non-empty string.",
                "path": "root",
            }
        )

    if not _is_plain_object(schema):
        issues.append(
            {
                "code": "invalid-shape",
                "message": "chatLibrary.schema must be an object with a $defs map of component schemas.",
                "path": "schema",
            }
        )
        return issues

    defs = schema.get("$defs")
    if not _is_plain_object(defs) or not defs:
        issues.append(
            {
                "code": "invalid-shape",
                "message": "chatLibrary.schema.$defs must be a non-empty object keyed by component name.",
                "path": "schema/$defs",
            }
        )
        return issues

    def_names = set(defs.keys())

    if isinstance(root, str) and root and root not in def_names:
        issues.append(
            {
                "code": "root-not-found",
                "message": (
                    f'Root component "{root}" was not found in schema.$defs. '
                    f"Available components: {', '.join(def_names)}."
                ),
                "path": "root",
            }
        )

    for name, defn in defs.items():
        def_path = f"$defs/{name}"
        if not _is_plain_object(defn):
            issues.append(
                {
                    "code": "invalid-shape",
                    "message": f"{def_path} must be an object component schema.",
                    "path": def_path,
                }
            )
            continue

        properties = defn.get("properties")
        if properties is not None and not _is_plain_object(properties):
            issues.append(
                {
                    "code": "invalid-shape",
                    "message": f"{def_path}/properties must be an object.",
                    "path": f"{def_path}/properties",
                }
            )

        required = defn.get("required")
        if required is not None:
            if not isinstance(required, list) or any(not isinstance(r, str) for r in required):
                issues.append(
                    {
                        "code": "invalid-required",
                        "message": f"{def_path}/required must be an array of property names.",
                        "path": f"{def_path}/required",
                    }
                )
            else:
                prop_keys = set(properties.keys()) if _is_plain_object(properties) else set()
                for r in required:
                    if r not in prop_keys:
                        issues.append(
                            {
                                "code": "invalid-required",
                                "message": f'{def_path} lists required property "{r}" that is not in properties.',
                                "path": f"{def_path}/required",
                            }
                        )

        _collect_ref_issues(properties, f"{def_path}/properties", def_names, issues)

    for group in component_groups or []:
        if (
            not _is_plain_object(group)
            or not isinstance(group.get("name"), str)
            or not isinstance(group.get("components"), list)
        ):
            issues.append(
                {
                    "code": "invalid-shape",
                    "message": (
                        "Each componentGroups entry must be {name: string, components: string[], notes?: string[]}."
                    ),
                    "path": "componentGroups",
                }
            )
            continue
        for comp in group["components"]:
            if not isinstance(comp, str) or comp not in def_names:
                issues.append(
                    {
                        "code": "unknown-group-component",
                        "message": f'Component group "{group["name"]}" references unknown component "{comp}".',
                        "path": "componentGroups",
                    }
                )

    return issues
