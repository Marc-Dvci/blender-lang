"""Port of lang-core src/__tests__/message.test.ts."""

from __future__ import annotations

from conftest import match_object

from openui_lang.message import build_message, parse_message


def test_round_trips_content_context_attributes_and_end():
    content = 'root = Card([title])\ntitle = TextContent("a ]]>openui:end")'
    attributes = {"library": "@acme/support@1.2.0", "note": "a b!"}
    raw = build_message(content=content, context=[{"note": "rush"}], attributes=attributes, end=True)
    # new URLSearchParams(attributes).toString()
    expected_query = "library=%40acme%2Fsupport%401.2.0&note=a+b%21"
    assert raw.split("\n")[0] == "]]>openui:content?" + expected_query
    assert parse_message(raw) == {
        "content": content,
        "context": [{"note": "rush"}],
        "attributes": attributes,
        "end": True,
    }
    assert parse_message(f"{raw}\n")["content"] == content


def test_keeps_plain_text_byte_for_byte():
    plain = "Hi\r\n```openui-lang\nroot = A()\n```\n"
    assert match_object(parse_message(plain), {"content": plain, "context": None, "end": False})


def test_uses_last_content_and_keeps_non_json_context_as_text():
    raw = ']]>openui:content\nold\n]]>openui:context\n{}\n]]>openui:content?v=2\nnew\r\n]]>openui:context\n{"a":'
    assert parse_message(raw) == {
        "content": "new",
        "context": '{"a":',
        "attributes": {"v": "2"},
        "end": False,
    }


def test_holds_back_a_marker_line_cut_mid_stream():
    raw = "]]>openui:content\nroot = A()\n]]>open"
    assert parse_message(raw, streaming=True)["content"] == "root = A()"
    assert parse_message(raw)["content"] == "root = A()\n]]>open"


def test_reads_content_line_starting_mid_line_after_cut_off_attempt():
    header = "]]>openui:content?v=2"
    raw = f'{header}\nroot = A("Broken{header}\nroot = B()\n]]>openui:end'
    assert match_object(parse_message(raw), {"content": "root = B()", "attributes": {"v": "2"}, "end": True})


def test_holds_back_mid_line_content_line_cut_mid_stream():
    raw = ']]>openui:content\nroot = A("Broken]]>openui:content?v=2\nroot = B()'
    header = raw.index("]]>", 3)
    for end in [header + 3, header + 14, raw.index("\nroot = B")]:
        assert parse_message(raw[:end], streaming=True)["content"] == 'root = A("Broken'
    assert match_object(
        parse_message(raw, streaming=True), {"content": "root = B()", "attributes": {"v": "2"}}
    )


def test_ignores_end_line_before_winning_content():
    raw = ']]>openui:context\n{"$x":1}\n]]>openui:end\n]]>openui:content\nroot = A()'
    assert match_object(parse_message(raw), {"content": "root = A()", "context": None, "end": False})
