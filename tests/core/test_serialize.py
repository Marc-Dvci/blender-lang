"""Port of lang-core src/parser/__tests__/serialize.test.ts."""

from __future__ import annotations

import re

from openui_lang.functions import define_action, define_function
from openui_lang.library import create_library, define_component
from openui_lang.parser.builtins import action
from openui_lang.parser.merge import merge_statements
from openui_lang.parser.parser import create_parser, parse
from openui_lang.parser.serialize import json_to_openui
from openui_lang.parser.types import ParamMap, is_element_node
from openui_lang.schema import any_, object_, optional, string

_FAKE_SCHEMA = {
    "$defs": {
        "Stack": {"properties": {"children": {"type": "array"}}, "required": ["children"]},
        "Title": {"properties": {"text": {"type": "string"}}, "required": ["text"]},
        "Table": {
            "properties": {"columns": {"type": "array"}, "rows": {"type": "array"}},
            "required": ["columns", "rows"],
        },
        "Card": {
            "properties": {"title": {"type": "string"}, "subtitle": {"type": "string"}},
            "required": ["title"],
        },
    }
}


class FakeLibrary:
    components: dict = {}
    component_groups = None
    root = None

    def prompt(self, options=None):
        return ""

    def to_spec(self):
        return {"components": {}}

    def to_json_schema(self):
        return _FAKE_SCHEMA


library = FakeLibrary()

schema = ParamMap(
    {
        "Stack": {"params": [{"name": "children", "required": True}]},
        "Title": {"params": [{"name": "text", "required": True}]},
        "Table": {"params": [{"name": "columns", "required": True}, {"name": "rows", "required": True}]},
        "Card": {"params": [{"name": "title", "required": True}, {"name": "subtitle", "required": False}]},
    }
)


def round_trip(input_text):
    result1 = parse(input_text, schema)
    assert result1["root"] is not None
    serialized = json_to_openui(result1["root"], library)
    result2 = parse(serialized, schema)
    return result1, result2, serialized


def strip_dynamic(node):
    rest = {k: v for k, v in node.items() if k not in ("partial", "hasDynamicProps")}
    clean = {}
    for k, v in rest["props"].items():
        if is_element_node(v):
            clean[k] = strip_dynamic(v)
        elif isinstance(v, list):
            clean[k] = [strip_dynamic(el) if is_element_node(el) else el for el in v]
        else:
            clean[k] = v
    return {**rest, "props": clean}


def el(type_name, props, **kw):
    return {"type": "element", "typeName": type_name, "props": props, "partial": False, **kw}


def test_writes_at_before_library_functions_and_actions():
    btn = define_component(
        name="Btn",
        description="",
        props=object_({"label": any_(), "action": optional(action())}),
        component=None,
    )
    upper = define_function(
        name="Upper", description="", params=object_({"s": string()}), fn=lambda a: a["s"].upper()
    )
    copy = define_action(name="Copy", description="", params=object_({"t": string()}))
    lib = create_library(root="Btn", components=[btn], functions=[upper], actions=[copy])
    src = 'root = Btn(@Upper($name), @Copy("x"))'
    root = create_parser(lib.to_json_schema(), "Btn").parse(src)["root"]
    assert json_to_openui(root, lib) == src


def test_serializes_simple_component():
    assert (
        json_to_openui(el("Title", {"text": "Hello"}, hasDynamicProps=False), library)
        == 'root = Title("Hello")'
    )


def test_uses_statement_id_as_root_name():
    assert (
        json_to_openui(el("Title", {"text": "Hi"}, statementId="header"), library) == 'header = Title("Hi")'
    )


def test_extracts_children_with_statement_id():
    child = el("Title", {"text": "Hello"}, statementId="header")
    root = el("Stack", {"children": [child]}, statementId="root")
    result = json_to_openui(root, library)
    assert "root = Stack([header])" in result
    assert 'header = Title("Hello")' in result


def test_inlines_components_without_statement_id():
    child = el("Title", {"text": "Inline"})
    root = el("Stack", {"children": [child]})
    assert json_to_openui(root, library) == 'root = Stack([Title("Inline")])'


def test_serializes_strings_with_escaping():
    node = el("Title", {"text": 'Hello "world"'})
    assert json_to_openui(node, library) == 'root = Title("Hello \\"world\\"")'


def test_serializes_numbers():
    node = el("Table", {"columns": [42], "rows": [[3.14]]})
    result = json_to_openui(node, library)
    assert "42" in result
    assert "3.14" in result


def test_serializes_booleans():
    node = el("Table", {"columns": [True], "rows": [[False]]})
    result = json_to_openui(node, library)
    assert "true" in result
    assert "false" in result


def test_serializes_null():
    node = el("Table", {"columns": [None], "rows": [[]]})
    assert "null" in json_to_openui(node, library)


def test_serializes_plain_objects():
    node = el("Table", {"columns": [{"name": "col1", "key": "id"}], "rows": []})
    assert '{name: "col1", key: "id"}' in json_to_openui(node, library)


def test_maps_props_to_positional_args():
    node = el("Table", {"columns": ["A", "B"], "rows": [[1, 2]]})
    assert json_to_openui(node, library) == 'root = Table(["A", "B"], [[1, 2]])'


def test_trims_trailing_optional_args():
    node = el("Card", {"title": "Hello"})
    assert json_to_openui(node, library) == 'root = Card("Hello")'


def test_fills_middle_gaps_with_null():
    node = el("Table", {"rows": [[1, 2]]})
    assert json_to_openui(node, library) == "root = Table(null, [[1, 2]])"


def test_serializes_state_ref():
    node = el("Title", {"text": {"k": "StateRef", "n": "$name"}}, hasDynamicProps=True)
    assert json_to_openui(node, library) == "root = Title($name)"


def test_serializes_runtime_ref():
    node = el(
        "Title", {"text": {"k": "RuntimeRef", "n": "queryData", "refType": "query"}}, hasDynamicProps=True
    )
    assert json_to_openui(node, library) == "root = Title(queryData)"


def test_serializes_binop_with_precedence():
    node = el(
        "Title",
        {
            "text": {
                "k": "BinOp",
                "op": "*",
                "left": {
                    "k": "BinOp",
                    "op": "+",
                    "left": {"k": "StateRef", "n": "$a"},
                    "right": {"k": "StateRef", "n": "$b"},
                },
                "right": {"k": "StateRef", "n": "$c"},
            }
        },
        hasDynamicProps=True,
    )
    assert json_to_openui(node, library) == "root = Title(($a + $b) * $c)"


def test_serializes_ternary():
    node = el(
        "Title",
        {
            "text": {
                "k": "Ternary",
                "cond": {"k": "StateRef", "n": "$active"},
                "then": {"k": "Str", "v": "Yes"},
                "else": {"k": "Str", "v": "No"},
            }
        },
        hasDynamicProps=True,
    )
    assert json_to_openui(node, library) == 'root = Title($active ? "Yes" : "No")'


def test_serializes_member_access():
    node = el(
        "Title",
        {
            "text": {
                "k": "Member",
                "obj": {"k": "RuntimeRef", "n": "data", "refType": "query"},
                "field": "name",
            }
        },
        hasDynamicProps=True,
    )
    assert json_to_openui(node, library) == "root = Title(data.name)"


def test_serializes_index_access():
    node = el(
        "Title",
        {
            "text": {
                "k": "Index",
                "obj": {"k": "RuntimeRef", "n": "items", "refType": "query"},
                "index": {"k": "Num", "v": 0},
            }
        },
        hasDynamicProps=True,
    )
    assert json_to_openui(node, library) == "root = Title(items[0])"


def test_serializes_unary_op():
    node = el(
        "Title",
        {"text": {"k": "UnaryOp", "op": "!", "operand": {"k": "StateRef", "n": "$flag"}}},
        hasDynamicProps=True,
    )
    assert json_to_openui(node, library) == "root = Title(!$flag)"


def test_serializes_builtins_with_at_prefix():
    node = el(
        "Title",
        {
            "text": {
                "k": "Comp",
                "name": "Count",
                "args": [{"k": "RuntimeRef", "n": "items", "refType": "query"}],
            }
        },
        hasDynamicProps=True,
    )
    assert json_to_openui(node, library) == "root = Title(@Count(items))"


def test_serializes_action_without_at_prefix():
    node = el(
        "Title",
        {
            "text": {
                "k": "Comp",
                "name": "Action",
                "args": [
                    {
                        "k": "Arr",
                        "els": [{"k": "Comp", "name": "Run", "args": [{"k": "Ref", "n": "myQuery"}]}],
                    }
                ],
            }
        },
        hasDynamicProps=True,
    )
    assert "Action([@Run(myQuery)])" in json_to_openui(node, library)


def test_includes_non_null_state_declarations():
    node = el("Title", {"text": "Hi"})
    result = json_to_openui(node, library, {"stateDeclarations": {"$count": 0, "$name": "default"}})
    assert "$count = 0" in result
    assert '$name = "default"' in result


def test_omits_null_state_declarations():
    node = el("Title", {"text": "Hi"})
    assert "$filter" not in json_to_openui(node, library, {"stateDeclarations": {"$filter": None}})


def test_round_trips_simple_component():
    r1, r2, _ = round_trip('root = Title("Hello")')
    assert strip_dynamic(r2["root"]) == strip_dynamic(r1["root"])


def test_round_trips_nested_components():
    r1, r2, _ = round_trip(
        'root = Stack([header, tbl])\nheader = Title("Hi")\ntbl = Table(["A", "B"], [[1, 2]])'
    )
    assert strip_dynamic(r2["root"]) == strip_dynamic(r1["root"])


def test_round_trips_with_optional_args():
    r1, r2, _ = round_trip('root = Card("Main Title")')
    assert strip_dynamic(r2["root"]) == strip_dynamic(r1["root"])


def test_serialized_output_works_as_merge_patch():
    existing = 'root = Stack([header])\nheader = Title("Old")'
    modified_child = el("Title", {"text": "New"}, statementId="header")
    modified_root = el("Stack", {"children": [modified_child]}, statementId="root")
    patch = json_to_openui(modified_root, library)
    merged = merge_statements(existing, patch)
    assert merged == 'root = Stack([header])\nheader = Title("New")'
    result = parse(merged, schema)
    assert result["root"] is not None
    assert result["root"]["typeName"] == "Stack"
    assert result["root"]["props"]["children"][0]["props"]["text"] == "New"


def test_handles_empty_children_array():
    assert json_to_openui(el("Stack", {"children": []}), library) == "root = Stack([])"


def test_handles_partial_nodes():
    node = {"type": "element", "typeName": "Title", "props": {"text": "Streaming"}, "partial": True}
    assert json_to_openui(node, library) == 'root = Title("Streaming")'


def test_handles_duplicate_statement_ids():
    child = el("Title", {"text": "Same"}, statementId="shared")
    root = el("Stack", {"children": [child, child]})
    result = json_to_openui(root, library)
    assert "Stack([shared, shared])" in result
    assert len(re.findall(r"shared = Title", result)) == 1
