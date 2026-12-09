"""Port of lang-core src/parser/__tests__/materialize.validation.test.ts."""

from __future__ import annotations

from conftest import match_object

from openui_lang.parser.parser import create_parser, create_streaming_parser
from openui_lang.parser.types import MaterializeCtx
from openui_lang.parser.validation import validate_schema_value

schema = {
    "$defs": {
        "ObjBox": {
            "properties": {
                "info": {
                    "type": "object",
                    "properties": {"author": {"type": "string"}, "views": {"type": "number"}},
                    "required": ["author"],
                }
            },
            "required": [],
        },
        "ArrBox": {
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"label": {"type": "string"}, "value": {"type": "number"}},
                        "required": ["label"],
                    },
                }
            },
            "required": [],
        },
        "TagBox": {"properties": {"tags": {"type": "array", "items": {"type": "string"}}}, "required": []},
        "EnumBox": {"properties": {"status": {"enum": ["active", "inactive"]}}, "required": []},
        "AnyBox": {
            "properties": {"combo": {"anyOf": [{"type": "string"}, {"type": "number"}]}},
            "required": [],
        },
        "ScalarBox": {
            "properties": {
                "title": {"type": "string"},
                "count": {"type": "number"},
                "flag": {"type": "boolean"},
            },
            "required": [],
        },
        "ListBox": {"properties": {"children": {"type": "array"}}, "required": []},
        "CardBox": {"properties": {"text": {"type": "string"}}, "required": []},
        "ReqScalar": {"properties": {"title": {"type": "string"}}, "required": ["title"]},
        "DefBox": {"properties": {"theme": {"type": "string", "default": "dark"}}, "required": ["theme"]},
        "SlotBox": {
            "properties": {"children": {"type": "array", "items": {"anyOf": [{"$ref": "#/$defs/CardBox"}]}}},
            "required": [],
        },
        "ChartBox": {
            "properties": {
                "labels": {"type": "array", "items": {"type": "string"}},
                "variant": {"enum": ["grouped", "stacked"]},
            },
            "required": ["labels"],
        },
        "NestDefBox": {
            "properties": {
                "cfg": {
                    "type": "object",
                    "properties": {
                        "mode": {"enum": ["fast", "slow"], "default": "fast"},
                        "retries": {"type": "number", "default": 3},
                    },
                    "required": ["mode"],
                }
            },
            "required": [],
        },
    }
}

parser = create_parser(schema)


def errors_for(src):
    return parser.parse(src)["meta"]["errors"]


def direct_errors(value, s, partial=False):
    ctx = MaterializeCtx(syms={}, cat=None, errors=[], unres=[], visited=set(), partial=partial)
    validate_schema_value(value, s, "X", "/p", ctx)
    return ctx.errors


def test_accepts_valid_and_reports_paths_and_codes():
    assert errors_for('root = ObjBox({ author: "ann", views: 3 })') == []
    assert match_object(
        errors_for('root = ObjBox({ author: "ann", views: "lots" })')[0],
        {"code": "type-mismatch", "component": "ObjBox", "path": "/info/views"},
    )
    assert match_object(
        errors_for('root = ArrBox([{ label: "a", value: "x" }])')[0], {"path": "/rows/0/value"}
    )
    assert match_object(
        errors_for("root = ObjBox({ views: 3 })")[0], {"code": "missing-required", "path": "/info/author"}
    )
    assert match_object(
        errors_for("root = ObjBox({ author: null, views: 3 })")[0],
        {"code": "null-required", "path": "/info/author"},
    )


def test_container_shape_mismatches_and_accumulates():
    assert "expects object but got string" in errors_for('root = ObjBox("hello")')[0]["message"]
    assert "expects array but got number" in errors_for("root = TagBox(42)")[0]["message"]
    assert "expects string but got object" in errors_for("root = ScalarBox({ a: $x })")[0]["message"]
    by_path = sorted(
        f"{e['code']}:{e['path']}" for e in errors_for('root = ArrBox([{ label: 1 }, { value: "x" }])')
    )
    assert by_path == [
        "missing-required:/rows/1/label",
        "type-mismatch:/rows/0/label",
        "type-mismatch:/rows/1/value",
    ]
    assert sorted(e["code"] for e in errors_for('root = ScalarBox(1, 1, true, "extra")')) == [
        "excess-args",
        "type-mismatch",
    ]


def test_messages_self_sufficient_and_attributed():
    assert errors_for("root = ReqScalar()")[0]["message"] == (
        'missing required field "/title" — signature: ReqScalar(title*: string)'
    )
    assert errors_for('root = ChartBox(null, "grouped")')[0]["message"] == (
        'required field "/labels" cannot be null — signature: ChartBox(labels*: array, variant: "grouped"|"stacked")'
    )
    assert "Available components: ObjBox, ArrBox" in errors_for("root = Nope()")[0]["message"]
    assert match_object(
        errors_for('root = ListBox([inner])\ninner = ObjBox({ author: "ann", views: "lots" })')[0],
        {"component": "ObjBox", "statementId": "inner"},
    )


def test_prunes_optional_edges_and_array_items():
    assert parser.parse('root = ObjBox({ author: "ann", views: "lots" })')["root"]["props"]["info"] == {
        "author": "ann"
    }
    top = parser.parse("root = ScalarBox(5)")
    assert top["root"] is not None
    assert "title" not in top["root"]["props"]
    assert "info" not in parser.parse("root = ObjBox({ views: 3 })")["root"]["props"]
    assert parser.parse('root = TagBox(["a", 2, "c"])')["root"]["props"]["tags"] == ["a", "c"]
    assert parser.parse('root = ArrBox([{ label: "a", value: 1 }, { value: 2 }])')["root"]["props"][
        "rows"
    ] == [{"label": "a", "value": 1}]


def test_propagates_through_required_edges():
    nested = parser.parse('root = ObjBox({ author: { first: "a" }, views: 3 })')
    assert nested["root"] is not None
    assert "info" not in nested["root"]["props"]
    assert parser.parse("root = ReqScalar(5)")["root"] is None


def test_substitutes_defaults_at_every_edge():
    defn = parser.parse("root = DefBox(5)")
    assert defn["root"]["props"]["theme"] == "dark"
    assert len(defn["meta"]["errors"]) == 1
    assert parser.parse("root = DefBox()")["meta"]["errors"] == []
    opt = parser.parse('root = NestDefBox({ mode: "warp", retries: 1 })')
    assert opt["root"]["props"]["cfg"] == {"mode": "fast", "retries": 1}
    assert match_object(opt["meta"]["errors"][0], {"code": "type-mismatch", "path": "/cfg/mode"})
    assert parser.parse('root = NestDefBox({ mode: "slow", retries: "many" })')["root"]["props"]["cfg"] == {
        "mode": "slow",
        "retries": 3,
    }
    absent = parser.parse("root = NestDefBox({ retries: 2 })")
    assert absent["root"]["props"]["cfg"] == {"mode": "fast", "retries": 2}
    assert absent["meta"]["errors"] == []
    nulled = parser.parse("root = NestDefBox({ mode: null, retries: 2 })")
    assert nulled["root"]["props"]["cfg"] == {"mode": "fast", "retries": 2}
    assert nulled["meta"]["errors"] == []


def test_elements_in_data_slots_follow_edge_rule():
    dropped = parser.parse('root = ChartBox(CardBox("x"), "grouped")')
    assert dropped["root"] is None
    assert 'expects array but got component "CardBox"' in dropped["meta"]["errors"][0]["message"]
    pruned = parser.parse('root = ChartBox(["a"], CardBox("x"))')
    assert "variant" not in pruned["root"]["props"]
    assert "expects a literal value but got component" in pruned["meta"]["errors"][0]["message"]
    assert parser.parse('root = TagBox(["a", CardBox("x"), "b"])')["root"]["props"]["tags"] == ["a", "b"]


def test_component_slots_accept_any_component():
    slot = parser.parse('root = SlotBox([CardBox("hi"), EnumBox("active")])')
    assert slot["meta"]["errors"] == []
    assert len(slot["root"]["props"]["children"]) == 2
    errs = errors_for("root = ObjBox({ author: CardBox(9) })")
    assert len(errs) == 2
    assert match_object(next(e for e in errs if e["component"] == "CardBox"), {"path": "/text"})
    assert match_object(next(e for e in errs if e["component"] == "ObjBox"), {"path": "/info/author"})


def test_data_in_component_slot_pruned_also_through_reference():
    inline = parser.parse('root = SlotBox([CardBox("hi"), { text: "a" }, "b", 3, [CardBox("x")]])')
    assert len(inline["root"]["props"]["children"]) == 1
    assert [e["message"] for e in inline["meta"]["errors"]] == [
        'field "/children/1" expects CardBox but got plain object',
        'field "/children/2" expects CardBox but got string',
        'field "/children/3" expects CardBox but got number',
        'field "/children/4" expects CardBox but got array',
    ]
    via_ref = parser.parse('root = SlotBox(items)\nitems = [{ text: "a" }]')
    assert via_ref["root"]["props"]["children"] == []
    assert match_object(via_ref["meta"]["errors"][0], {"code": "type-mismatch", "path": "/children/0"})


def test_ref_to_non_component_def_is_not_a_component_slot():
    p = create_parser(
        {
            "properties": {"Tree": {}},
            "$defs": {
                "Tree": {"properties": {"node": {"$ref": "#/$defs/__schema0"}}, "required": ["node"]},
                "__schema0": {"type": "object", "properties": {"label": {"type": "string"}}},
            },
        }
    )
    r = p.parse('root = Tree({ label: "a" })')
    assert r["meta"]["errors"] == []
    assert r["root"]["props"]["node"] == {"label": "a"}


def test_skips_dynamic_composites_null_and_extra_keys():
    assert errors_for('root = TagBox(["a", $x])') == []
    assert errors_for('root = ObjBox({ author: "a", views: Sum([1, 2]) })') == []
    assert errors_for("root = AnyBox({ anything: true })") == []
    assert errors_for("root = ObjBox(null)") == []
    assert errors_for("root = ObjBox()") == []
    assert errors_for('root = ObjBox({ author: "a", bonus: 99 })') == []
    assert errors_for('root = ListBox([1, "a", true])') == []


def test_skips_malformed_schemas_and_leaf_edges_direct():
    assert direct_errors(5, None) == []
    assert direct_errors(5, "string") == []
    assert direct_errors(5, {"$ref": "#/$defs/Thing"}) == []
    assert direct_errors(5, {"oneOf": [{"type": "string"}]}) == []
    assert direct_errors([5], {"type": "array", "items": [{"type": "string"}]}) == []
    assert direct_errors("x", {"type": "date"}) == []
    assert direct_errors({}, {"type": "object", "required": "author"}) == []
    assert match_object(
        direct_errors({}, {"type": "object", "required": ["a"]})[0], {"code": "missing-required"}
    )
    assert direct_errors(1.5, {"type": "integer"}) == []
    assert len(direct_errors("3", {"type": "integer"})) == 1
    assert 'one of ["fixed"]' in direct_errors("loose", {"const": "fixed"})[0]["message"]
    assert direct_errors({"a": 1}, {"enum": ["active"]}) == []


def test_defers_required_and_enum_while_partial():
    req = create_streaming_parser(schema)
    assert req.push("root = ObjBox({ views: 3 ")["meta"]["errors"] == []
    assert match_object(
        req.push("})\n")["meta"]["errors"][0],
        {"code": "missing-required", "path": "/info/author", "statementId": "root"},
    )
    en = create_streaming_parser(schema)
    assert en.push('root = EnumBox("bogus" ')["meta"]["errors"] == []
    assert match_object(en.push(")\n")["meta"]["errors"][0], {"path": "/status"})


def test_keeps_scalar_type_checks_mid_stream():
    sp = create_streaming_parser(schema)
    res = sp.push('root = ObjBox({ author: "a", views: "lots" ')
    assert res["meta"]["incomplete"] is True
    assert match_object(
        next(e for e in res["meta"]["errors"] if e["code"] == "type-mismatch"), {"path": "/info/views"}
    )
    assert direct_errors({}, {"type": "object", "required": ["a"]}, True) == []
    assert direct_errors("act", {"enum": ["active"]}, True) == []
    assert len(direct_errors(5, {"type": "string"}, True)) == 1
