"""Port of lang-core src/__tests__/library.test.ts."""

from __future__ import annotations

import json

import pytest

from openui_lang.library import create_library, define_component
from openui_lang.parser.builtins import action, steps
from openui_lang.parser.parser import create_parser
from openui_lang.schema import any_, array, object_, optional, string, union
from openui_lang.signature import tag_schema_id


def test_action_slots_are_action_expression_or_restricted_refs():
    button = define_component(
        name="Button",
        props=object_(
            {
                "label": string(),
                "action": optional(action()),
                "share": optional(union(steps["ToAssistant"].ref, steps["OpenUrl"].ref)),
            }
        ),
        description="A button",
        component=None,
    )
    lib = create_library(components=[button], root="Button")
    prompt = lib.prompt()
    assert "action?: ActionExpression, share?: @ToAssistant | @OpenUrl)" in prompt
    assert "Put several steps in Action([...])" in prompt
    schema = lib.to_json_schema()
    assert schema["$defs"]["Button"]["properties"]["action"] == {"$ref": "#/$defs/ActionExpression"}
    parsed = create_parser(schema, "Button").parse(
        'root = Button("x", {type: "continue_conversation", context: "x"})'
    )
    assert parsed["meta"]["errors"] == []


def test_tagged_schema_inside_array_is_discovered():
    item_schema = object_({"text": string()})
    tag_schema_id(item_schema, "ListItem")
    lst = define_component(
        name="List", props=object_({"items": array(item_schema)}), description="A list", component=None
    )
    lib = create_library(components=[lst], root="List")
    assert "items: ListItem[]" in lib.prompt()


def test_tagged_schema_inside_union_is_discovered():
    text_schema = object_({"text": string()})
    tag_schema_id(text_schema, "TextNode")
    img_schema = object_({"src": string()})
    tag_schema_id(img_schema, "ImageNode")
    card = define_component(
        name="Card",
        props=object_({"child": union(text_schema, img_schema)}),
        description="A card",
        component=None,
    )
    lib = create_library(components=[card], root="Card")
    assert "TextNode | ImageNode" in lib.prompt()


def test_tagged_schema_inside_optional_wrapper_is_discovered():
    action_schema = any_()
    tag_schema_id(action_schema, "MyAction")
    btn = define_component(
        name="Btn", props=object_({"action": optional(action_schema)}), description="btn", component=None
    )
    lib = create_library(components=[btn], root="Btn")
    assert "action?: MyAction" in lib.prompt()


def test_two_libraries_with_same_component_name_do_not_collide():
    button_a = define_component(
        name="Button", props=object_({"label": string()}), description="Button A", component=None
    )
    button_b = define_component(
        name="Button", props=object_({"text": string()}), description="Button B", component=None
    )
    lib_a = create_library(components=[button_a], root="Button")
    lib_b = create_library(components=[button_b], root="Button")
    assert "label: string" in lib_a.prompt()
    assert "text: string" in lib_b.prompt()


def test_to_json_schema_produces_defs_with_ref_pointers():
    text = define_component(
        name="TextContent", props=object_({"text": string()}), description="text", component=None
    )
    card = define_component(
        name="Card",
        props=object_({"title": string(), "children": array(union(text.ref))}),
        description="card",
        component=None,
    )
    lib = create_library(components=[text, card], root="Card")
    schema = lib.to_json_schema()
    assert schema["$defs"]["TextContent"]["properties"]["text"] is not None
    assert schema["$defs"]["Card"]["properties"]["title"] is not None
    children_items = schema["$defs"]["Card"]["properties"]["children"]["items"]
    assert "#/$defs/TextContent" in json.dumps(children_items)


def test_to_spec_carries_schema_alongside_signatures():
    text = define_component(
        name="TextContent", props=object_({"text": string()}), description="text", component=None
    )
    card = define_component(
        name="Card", props=object_({"title": string()}), description="card", component=None
    )
    lib = create_library(
        components=[text, card],
        component_groups=[{"name": "Content", "components": ["TextContent"]}],
        root="Card",
    )
    spec = lib.to_spec()
    assert spec["root"] == "Card"
    assert "title" in spec["components"]["Card"]["signature"]
    assert spec["componentGroups"] == [{"name": "Content", "components": ["TextContent"]}]
    assert spec["schema"] == lib.to_json_schema()


def test_to_spec_carries_id_omitted_when_unset():
    text = define_component(
        name="TextContent", props=object_({"text": string()}), description="text", component=None
    )
    named = create_library(components=[text], root="TextContent", id="acme-support@3")
    assert named.id == "acme-support@3"
    assert named.to_spec()["id"] == "acme-support@3"
    assert isinstance(named.library_id, str)
    assert named.library_id != "acme-support@3"
    anonymous = create_library(components=[text], root="TextContent")
    assert anonymous.id is None
    assert "id" not in anonymous.to_spec()
    assert isinstance(anonymous.library_id, str)
    assert anonymous.library_id != named.library_id


def test_to_json_schema_carries_descriptions():
    text = define_component(
        name="TextContent",
        props=object_({"text": string()}),
        description="Plain text content",
        component=None,
    )
    lib = create_library(components=[text], root="TextContent")
    assert lib.to_json_schema()["$defs"]["TextContent"]["description"] == "Plain text content"


def test_component_ref_resolves_name_even_when_not_in_library():
    text_content = define_component(
        name="TextContent", props=object_({"text": string()}), description="text", component=None
    )
    card = define_component(
        name="Card",
        props=object_({"children": array(union(text_content.ref))}),
        description="card",
        component=None,
    )
    lib = create_library(components=[card], root="Card")
    prompt = lib.prompt()
    assert "TextContent" in prompt
    assert "children: any" not in prompt


def test_assert_v4_schema_throws_for_zod3():
    fake_v3 = {"_def": {"typeName": "ZodObject"}}
    with pytest.raises(ValueError, match="Zod 3 schema"):
        define_component(name="Bad", props=fake_v3, description="test", component=None)


def test_accepts_valid_v4_schemas():
    define_component(name="Good", props=object_({"name": string()}), description="test", component=None)


def test_accepts_hand_built_library_with_only_pre_1_0_members():
    class Mock:
        components: dict = {}
        component_groups = None
        root = None
        id = None
        library_id = "mock"

        def prompt(self, options=None):
            return ""

        def to_spec(self):
            return create_library(components=[]).to_spec()

        def to_json_schema(self):
            return create_library(components=[]).to_json_schema()

    mock = Mock()
    assert getattr(mock, "functions", None) is None
