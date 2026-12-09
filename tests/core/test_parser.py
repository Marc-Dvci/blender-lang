"""Port of lang-core src/parser/__tests__/parser.test.ts."""

from __future__ import annotations

import re

from conftest import match_object

from openui_lang.parser.parser import create_stream_parser, parse
from openui_lang.parser.types import ParamMap

schema = ParamMap(
    {
        "Stack": {"params": [{"name": "children", "required": True}]},
        "Title": {"params": [{"name": "text", "required": True}]},
        "Table": {"params": [{"name": "columns", "required": True}, {"name": "rows", "required": True}]},
    }
)


def errors(input_text):
    return parse(input_text, schema)["meta"]["errors"]


def codes(input_text):
    return [e["code"] for e in errors(input_text)]


def test_unknown_component_reported():
    result = parse('root = DataTable("col")', schema)
    assert len(result["meta"]["errors"]) == 1
    assert match_object(result["meta"]["errors"][0], {"code": "unknown-component", "component": "DataTable"})


def test_unknown_component_dropped():
    assert parse('root = DataTable("col")', schema)["root"] is None


def test_reports_all_unknown_components_in_tree():
    assert "unknown-component" in codes('root = Stack([Ghost("a")])\n')


def test_no_report_for_known_components():
    result = parse('root = Stack(["hello"])', schema)
    assert "unknown-component" not in codes('root = Stack(["hello"])')
    assert len(result["meta"]["errors"]) == 0


def test_excess_args_still_renders():
    result = parse('root = Title("hello", "extra")', schema)
    assert "excess-args" in codes('root = Title("hello", "extra")')
    assert result["root"] is not None
    assert result["root"]["props"]["text"] == "hello"


def test_excess_args_message_lists_count():
    excess = next(e for e in errors('root = Title("hello", "extra", "more")') if e["code"] == "excess-args")
    assert "2 excess dropped" in excess["message"]


def test_no_excess_when_count_matches():
    assert "excess-args" not in codes('root = Title("hello")')


def test_no_excess_when_fewer_args():
    assert "excess-args" not in codes("root = Table([], [])")


def test_tracks_unresolved_refs():
    assert "tbl" in parse("root = Stack([tbl])", schema)["meta"]["unresolved"]


def test_no_errors_for_unresolved_refs():
    assert len(parse("root = Stack([tbl])", schema)["meta"]["errors"]) == 0


def test_clears_unresolved_when_defined():
    assert len(parse('root = Stack([tbl])\ntbl = Title("hello")', schema)["meta"]["unresolved"]) == 0


def test_streaming_tracks_unresolved_without_errors():
    parser = create_stream_parser(schema)
    mid = parser.push("root = Stack([tbl])\n")
    assert "tbl" in mid["meta"]["unresolved"]
    assert len(mid["meta"]["errors"]) == 0


def test_streaming_resolves_when_defined_later():
    parser = create_stream_parser(schema)
    parser.push("root = Stack([tbl])\n")
    result = parser.push('tbl = Title("hello")\n')
    assert len(result["meta"]["unresolved"]) == 0


def test_streaming_keeps_unresolved_at_end():
    parser = create_stream_parser(schema)
    parser.push("root = Stack([tbl])\n")
    result = parser.get_result()
    assert "tbl" in result["meta"]["unresolved"]
    assert len(result["meta"]["errors"]) == 0


def test_missing_required_shape():
    result = parse("root = Stack()", schema)
    assert len(result["meta"]["errors"]) == 1
    assert match_object(result["meta"]["errors"][0], {"code": "missing-required", "component": "Stack"})


def test_null_required_shape():
    result = parse("root = Stack(null)", schema)
    assert len(result["meta"]["errors"]) == 1
    assert match_object(result["meta"]["errors"][0], {"code": "null-required", "component": "Stack"})


def test_drops_unresolved_refs_from_children():
    result = parse('root = Stack([missing, t1])\nt1 = Title("ok")', schema)
    children = result["root"]["props"]["children"]
    assert len(children) == 1
    assert children[0]["typeName"] == "Title"


def test_drops_invalid_components_from_arrays():
    result = parse('root = Stack([bad, good])\nbad = Title()\ngood = Title("ok")', schema)
    children = result["root"]["props"]["children"]
    assert len(children) == 1
    assert children[0]["props"]["text"] == "ok"


def test_drops_unknown_components_from_arrays():
    result = parse('root = Stack([u, t1])\nu = Ghost("x")\nt1 = Title("ok")', schema)
    children = result["root"]["props"]["children"]
    assert len(children) == 1
    assert children[0]["typeName"] == "Title"


def test_preserves_null_literals_in_arrays():
    result = parse("root = Stack([null, null])", schema)
    assert result["root"]["props"]["children"] == [None, None]


def test_streaming_unresolved_fill_in_later():
    sp = create_stream_parser(schema)
    p1 = sp.push('root = Stack([t1, t2])\nt1 = Title("first")\n')
    assert len(p1["root"]["props"]["children"]) == 1
    p2 = sp.push('t2 = Title("second")\n')
    assert len(p2["root"]["props"]["children"]) == 2


def test_detects_unreachable_statements():
    result = parse('root = Stack([t1])\nt1 = Title("used")\norphan = Title("unused")', schema)
    assert "orphan" in result["meta"]["orphaned"]
    assert "t1" not in result["meta"]["orphaned"]
    assert "root" not in result["meta"]["orphaned"]


def test_no_orphans_when_all_reachable():
    result = parse('root = Stack([t1, t2])\nt1 = Title("a")\nt2 = Title("b")', schema)
    assert len(result["meta"]["orphaned"]) == 0


def test_orphaned_during_streaming():
    sp = create_stream_parser(schema)
    p1 = sp.push('root = Stack([t1])\nt1 = Title("a")\norphan = Title("stray")\n')
    assert "orphan" in p1["meta"]["orphaned"]
    assert "t1" not in p1["meta"]["orphaned"]


def test_detects_multiple_orphans():
    result = parse('root = Stack([t1])\nt1 = Title("used")\na = Title("x")\nb = Title("y")', schema)
    assert "a" in result["meta"]["orphaned"]
    assert "b" in result["meta"]["orphaned"]
    assert len(result["meta"]["orphaned"]) == 2


def test_deeply_nested_refs_not_orphaned():
    result = parse(
        'root = Stack([t1])\nt1 = Table([col], rows)\ncol = Title("Name")\nrows = [["Alice"]]', schema
    )
    assert len(result["meta"]["orphaned"]) == 0


def test_preserves_js_fences_inside_strings():
    code = 'root = Title("```js\\nconsole.log(\\"Hello World\\");\\n```")'
    result = parse(code, schema)
    assert len(result["meta"]["errors"]) == 0
    assert result["root"] is not None
    assert result["root"]["props"]["text"] == '```js\nconsole.log("Hello World");\n```'


def test_preserves_python_fences_inside_strings():
    code = "root = Title(\"```python\\nprint('hi')\\n```\")"
    result = parse(code, schema)
    assert len(result["meta"]["errors"]) == 0
    assert result["root"] is not None
    assert result["root"]["props"]["text"] == "```python\nprint('hi')\n```"


def test_preserves_slashes_inside_multiline_strings():
    code = 'root = Title("\nHello // World\nhttps://example.com/\n")'
    result = parse(code, schema)
    assert len(result["meta"]["errors"]) == 0
    assert result["root"] is not None
    assert result["root"]["props"]["text"] == "\nHello // World\nhttps://example.com/\n"


def test_preserves_hash_inside_multiline_strings():
    code = 'root = Title("\nHello # World\nhttps://example.com/\n")'
    result = parse(code, schema)
    assert len(result["meta"]["errors"]) == 0
    assert result["root"] is not None
    assert result["root"]["props"]["text"] == "\nHello # World\nhttps://example.com/\n"


def test_apostrophes_not_string_delimiters_when_stripping_fences():
    code = 'Here\'s the code:\n\n```js\nroot = Title("hello")\n```'
    result = parse(code, schema)
    assert len(result["meta"]["errors"]) == 0
    assert result["root"] is not None
    assert result["root"]["props"]["text"] == "hello"


WITH_NEWLINE = 'root = Stack([a])\na = Title("x")\na = Title("y")\n'
WITHOUT_NEWLINE = 'root = Stack([a])\na = Title("x")\na = Title("y")'


def title_text(result):
    children = result["root"]["props"]["children"] if result["root"] else None
    return children[0]["props"]["text"] if children else None


def push_all(text, write):
    sp = create_stream_parser(schema)
    write(sp, text)
    return title_text(sp.get_result())


def test_parse_last_wins_with_and_without_newline():
    assert title_text(parse(WITH_NEWLINE, schema)) == "y"
    assert title_text(parse(WITHOUT_NEWLINE, schema)) == "y"


def test_stream_last_wins_single_push():
    assert push_all(WITH_NEWLINE, lambda sp, t: sp.push(t)) == "y"
    assert push_all(WITHOUT_NEWLINE, lambda sp, t: sp.push(t)) == "y"


def test_stream_last_wins_line_and_char_by_char():
    def by_line(sp, t):
        for line in re.split(r"(?<=\n)", t):
            if line:
                sp.push(line)

    def by_char(sp, t):
        for ch in t:
            sp.push(ch)

    assert push_all(WITH_NEWLINE, by_line) == "y"
    assert push_all(WITH_NEWLINE, by_char) == "y"
    assert push_all(WITHOUT_NEWLINE, by_char) == "y"


def test_stream_last_wins_two_chunk_split():
    def write1(sp, _t):
        sp.push('root = Stack([a])\na = Title("x")\n')
        sp.push('a = Title("y")\n')

    def write2(sp, _t):
        sp.push('root = Stack([a])\na = Title("x")\n')
        sp.push('a = Title("y")')

    assert push_all("", write1) == "y"
    assert push_all("", write2) == "y"


def test_stream_last_wins_via_set():
    sp = create_stream_parser(schema)
    assert title_text(sp.set(WITHOUT_NEWLINE)) == "y"


def test_incomplete_pending_redefinition_does_not_clobber_completed():
    sp = create_stream_parser(schema)
    sp.push('root = Stack([a])\na = Title("x")\n')
    assert title_text(sp.push('a = Title("y')) == "x"
    assert title_text(sp.push('")\n')) == "y"
