"""Port of lang-core src/__tests__/extend.test.ts."""

from __future__ import annotations

import re

import pytest
from conftest import match_object

from openui_lang._js import json_stringify
from openui_lang.functions import define_action, define_function
from openui_lang.library import create_library, define_component
from openui_lang.parser.parser import create_parser
from openui_lang.schema import array, number, object_, optional, string, union


def comp(name, props=None):
    return define_component(
        name=name,
        props=props if props is not None else object_({"label": string()}),
        description=f"{name} desc",
        component=None,
    )


Text = comp("Text")
Image = comp("Image")
Stack = comp("Stack", object_({"children": array(union(Text.ref, Image.ref))}))
Frame = comp("Frame", object_({"image": Image.ref}))
PARTS = {
    "components": [Stack, Text, Image, Frame],
    "component_groups": [
        {"name": "Media", "components": ["Image", "Frame"], "notes": ["Frame wraps one Image"]}
    ],
    "root": "Stack",
    "id": "base",
}
base = create_library(**PARTS)


def sig(lib, name):
    m = re.search(rf"\n{name}\(.*", lib.prompt())
    return m.group(0) if m else None


def test_adds_component_only_and_leaves_base_untouched():
    before = base.prompt()
    lib = base.extend({"components": {"add": [comp("Card")]}})
    assert list(lib.components) == ["Stack", "Text", "Image", "Frame", "Card"]
    assert "Card(label: string)" in sig(lib, "Card")
    assert "children: (Text | Image)[]" in sig(lib, "Stack")
    assert base.prompt() == before


@pytest.mark.parametrize("slot", ["Stack.children", "Stack"])
def test_adds_into_slot_and_parser_accepts(slot):
    program = 'root = Stack([Card("hi")])'
    lib = base.extend({"components": {"add": [{"component": comp("Card"), "slots": [slot]}]}})
    assert "children: (Text | Image | Card)[]" in sig(lib, "Stack")
    parsed = create_parser(lib.to_json_schema(), "Stack").parse(program)
    assert parsed["meta"]["errors"] == []
    assert '"typeName":"Card"' in json_stringify(parsed["root"])


def test_overrides_component_and_rebinds_every_parent():
    lib = base.extend({"components": {"override": [comp("Image", object_({"src": string()}))]}})
    merged = create_library(**{**PARTS, "components": list(lib.components.values())})
    assert lib.prompt() == merged.prompt()
    assert lib.to_json_schema() == merged.to_json_schema()


def test_removes_from_unions_and_groups():
    lib = base.extend({"components": {"remove": ["Frame", "Text"]}})
    assert "children: (Image)[]" in sig(lib, "Stack")
    assert lib.component_groups == [{**PARTS["component_groups"][0], "components": ["Image"]}]


def test_slots_component_that_nests_its_new_parent():
    card = comp("Card", object_({"body": Stack.ref}))
    lib = base.extend({"components": {"add": [{"component": card, "slots": ["Stack"]}]}})
    schema = lib.to_json_schema()
    parsed = create_parser(schema, "Stack").parse('root = Stack([Card(Stack([Text("x")]))])')
    assert parsed["meta"]["errors"] == []
    assert sorted(schema["$defs"]) == ["Card", "Frame", "Image", "Stack", "Text"]
    assert match_object(schema["$defs"]["Card"], {"properties": {"body": {"$ref": "#/$defs/Stack"}}})


def test_rebinds_self_recursive_component_to_itself():
    tree_props = object_({})
    tree = define_component(name="Tree", props=tree_props, description="Tree desc", component=None)
    tree_props["properties"]["children"] = array(union(tree.ref, Text.ref))
    tree_props["required"] = ["children"]
    lib = create_library(components=[tree, Text], root="Tree").extend(
        {"components": {"override": [comp("Text", object_({"value": string()}))]}}
    )
    schema = lib.to_json_schema()
    assert sorted(schema["$defs"]) == ["Text", "Tree"]
    items = {"anyOf": [{"$ref": "#/$defs/Tree"}, {"$ref": "#/$defs/Text"}]}
    assert match_object(schema["$defs"]["Tree"], {"properties": {"children": {"items": items}}})
    assert match_object(schema["$defs"]["Text"], {"properties": {"value": {"type": "string"}}})


def test_replaces_every_member_of_a_slot_in_one_call():
    lib = base.extend(
        {
            "components": {
                "remove": ["Text", "Image", "Frame"],
                "add": [{"component": comp("Card"), "slots": ["Stack"]}],
            }
        }
    )
    assert "children: (Card)[]" in sig(lib, "Stack")


def test_adds_once_when_two_slots_name_same_prop():
    lib = base.extend(
        {"components": {"add": [{"component": comp("Card"), "slots": ["Stack.children", "Stack"]}]}}
    )
    assert "children: (Text | Image | Card)[]" in sig(lib, "Stack")


def test_fails_fast_on_bad_slots_and_names():
    def add(slots):
        return base.extend({"components": {"add": [{"component": comp("Card"), "slots": slots}]}})

    with pytest.raises(ValueError, match='"Frame" has no content slot'):
        add(["Frame"])
    lst = comp("List", object_({"rows": array(Text.ref), "header": optional(Text.ref)}))
    lib = create_library(components=[lst, Text], root="List")
    with pytest.raises(
        ValueError, match=r"a single component type \(z.array\(A.ref\), A.ref.optional\(\)\) is not one"
    ):
        lib.extend({"components": {"add": [{"component": comp("Card"), "slots": ["List"]}]}})
    with pytest.raises(ValueError, match="Candidates: Stack.children."):
        add(["Stack.kids"])
    with pytest.raises(ValueError, match="already exists"):
        base.extend({"components": {"add": [comp("Text")]}})
    with pytest.raises(ValueError, match='Cannot override "Card"'):
        base.extend({"components": {"override": [comp("Card")]}})
    with pytest.raises(ValueError, match="added or overridden in the same call"):
        base.extend({"components": {"add": [comp("Card")], "remove": ["Card"]}})
    with pytest.raises(ValueError, match="only type allowed"):
        base.extend({"components": {"remove": ["Image"]}})
    with pytest.raises(ValueError, match="library root"):
        base.extend({"components": {"remove": ["Stack"]}})


def test_adds_functions_and_actions_derived_library_has_no_id():
    percent = define_function(
        name="Percent",
        description="a / b",
        params=object_({"a": number(), "b": number()}),
        fn=lambda a: a["a"] / a["b"],
    )
    copy = define_action(name="Copy", description="copy", params=object_({}))
    lib = base.extend({"functions": {"add": [percent]}, "actions": {"add": [copy]}})
    assert "@Percent(a: number, b: number)" in lib.prompt()
    assert lib.actions["Copy"] is copy
    assert lib.id is None
    with pytest.raises(ValueError, match='"Percent" collides'):
        lib.extend({"functions": {"add": [percent]}})
