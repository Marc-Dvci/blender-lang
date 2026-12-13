"""The one shader node the extension looks for in a material."""

from __future__ import annotations

import bpy


def principled_node(material: bpy.types.Material | None) -> bpy.types.Node | None:
    tree = material.node_tree if material is not None else None
    if tree is None:
        return None
    for node in tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    return None
