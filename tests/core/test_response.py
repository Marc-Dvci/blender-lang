"""Port of lang-core src/runtime/renderer/__tests__/response.test.ts."""

from __future__ import annotations

import pytest

from openui_lang._js import json_stringify
from openui_lang.runtime.renderer.response import parse_response_bundle

program = '```openui-lang\nroot = Text("Hello")\n```\n'
body = program.rstrip()
script = {"name": "sales_total", "code": "async ({ tools }) => tools.get_sales({})"}


def scripts_section(values, count=1):
    return "]]>openui:scripts " + json_stringify({"count": count}) + "\n" + json_stringify(values) + "\n"


def check(bundle, **expected):
    for key, want in expected.items():
        got = bundle.get(key)
        if key == "error" and want is None:
            assert got is None, f"error: {got!r}"
        else:
            assert got == want, f"{key}: {got!r} != {want!r}"


@pytest.mark.parametrize("response", [None, "", "  \n", 'root = Text("Hello")', program])
def test_preserves_unframed_response(response):
    for streaming in (False, True):
        check(
            parse_response_bundle(response, streaming),
            program=response or "",
            scripts=set(),
            complete=True,
            isBundle=False,
            error=None,
        )


def test_separates_program_from_envelope():
    response = f" \n]]>openui:content?v=2&name=Sales+%26+Growth+%E2%82%AC\n{program}]]>openui:end\n"
    check(
        parse_response_bundle(response, False),
        program=body,
        scripts=set(),
        complete=True,
        isBundle=True,
        error=None,
    )


def test_accepts_bundle_without_scripts():
    response = "]]>openui:content\n" + program + "]]>openui:end"
    check(parse_response_bundle(response, False), program=body, complete=True, error=None)


def test_handles_windows_line_endings():
    crlf = "\r\n"
    response = (
        "]]>openui:content?name=Sales\r\n"
        + program.replace("\n", crlf)
        + scripts_section([script]).replace("\n", crlf)
        + "]]>openui:end\r\n"
    )
    check(
        parse_response_bundle(response, False),
        program=body.replace("\n", crlf),
        scripts={"sales_total"},
        complete=True,
        error=None,
    )


def test_uses_latest_content_without_old_scripts():
    previous = "]]>openui:content?name=Previous\n" + program + scripts_section([script]) + "]]>openui:end\n"
    replacement = 'root = Text("Updated")\n'
    response = previous + "]]>openui:content\n" + replacement + "]]>openui:end"
    check(
        parse_response_bundle(response, False),
        program=replacement.rstrip(),
        scripts=set(),
        complete=True,
        isBundle=True,
        error=None,
    )


def test_extracts_script_names():
    values = [script, {"name": "save_sales", "code": "async () => null"}]
    response = "]]>openui:content\n" + program + scripts_section(values, 2) + "]]>openui:end"
    check(
        parse_response_bundle(response, False),
        program=body,
        scripts={"sales_total", "save_sales"},
        complete=True,
        error=None,
    )


def test_accepts_empty_scripts_section():
    response = "]]>openui:content\n" + program + scripts_section([], 0) + "]]>openui:end"
    check(parse_response_bundle(response, False), scripts=set(), complete=True, error=None)


@pytest.mark.parametrize("end", ["", "]]>openui:end"])
def test_accepts_legacy_script_bundle(end):
    response = program + scripts_section([script]) + end
    check(
        parse_response_bundle(response, False),
        program=body,
        isBundle=True,
        scripts={"sales_total"},
        complete=True,
        error=None,
    )


@pytest.mark.parametrize(
    "label,values,count",
    [
        ("non-array payload", {}, 1),
        ("null payload", None, 1),
        ("mismatched count", [script], 2),
        ("string count", [script], "1"),
        ("fractional count", [script], 1.5),
        ("negative count", [], -1),
        ("null entry", [None], 1),
        ("missing name", [{"code": "async () => null"}], 1),
        ("empty name", [{**script, "name": ""}], 1),
        ("non-string name", [{**script, "name": 42}], 1),
        ("missing code", [{"name": "sales_total"}], 1),
        ("non-string code", [{**script, "code": 42}], 1),
        ("duplicate names", [script, script], 2),
    ],
)
def test_rejects_bad_scripts(label, values, count):
    response = "]]>openui:content\n" + program + scripts_section(values, count) + "]]>openui:end"
    check(
        parse_response_bundle(response, False), program=body, complete=False, error="Invalid scripts bundle"
    )
    check(parse_response_bundle(response, True), program=body, complete=False, error=None)


@pytest.mark.parametrize(
    "section",
    ["]]>openui:scripts {invalid}\n[]\n", ']]>openui:scripts {"count":1}\n[{"name":\n'],
)
def test_rejects_malformed_script_json(section):
    response = "]]>openui:content\n" + program + section + "]]>openui:end"
    check(
        parse_response_bundle(response, False), program=body, complete=False, error="Invalid scripts bundle"
    )


def test_partial_chunks_error_free_and_progressive():
    header = "]]>openui:content?name=Sales\n"
    response = header + program + scripts_section([script]) + "]]>openui:end"
    for length in range(1, len(response) + 1):
        parsed = parse_response_bundle(response[:length], True)
        assert parsed.get("error") is None, f"prefix length {length}"
        assert parsed["isBundle"] == (length >= len(header)), f"prefix length {length}"
        if parsed["isBundle"]:
            assert parsed["complete"] is False, f"prefix length {length}"
        visible = max(0, min(len(program), length - len(header)))
        assert parsed["program"].rstrip() == program[:visible].rstrip()
    check(parse_response_bundle(response, False), complete=True, error=None)


@pytest.mark.parametrize("response", ["]]", "]]>openui:content?name=Sales"])
def test_holds_back_unfinished_header(response):
    check(parse_response_bundle(response, True), program="", error=None)


def test_header_without_body_empty_program():
    check(parse_response_bundle("]]>openui:content?name=Sales", False), program="", complete=True, error=None)


@pytest.mark.parametrize("tail", ["", scripts_section([script]), "]]>openui:unknown"])
def test_stored_message_without_end_line(tail):
    response = "]]>openui:content\n" + program + tail
    check(
        parse_response_bundle(response, False), program=body if tail else program, complete=True, error=None
    )
    check(parse_response_bundle(response, True), complete=False)


def test_rejects_scripts_line_without_json():
    response = "]]>openui:content\n" + program + "]]>openui:scripts"
    check(
        parse_response_bundle(response, False), program=body, complete=False, error="Invalid scripts bundle"
    )


@pytest.mark.parametrize(
    "content",
    [
        'root = Text("]]>openui:scripts")\n',
        "root = Text(']]>openui:end')\n",
        'root = Text("An escaped quote: \\" and marker: ]]>openui:end")\n',
        'root = Text("A trailing backslash: \\\\")\n',
        '// Ignore "]]>openui:scripts\nroot = Text("Hello")\n',
        '# Ignore \' ]]>openui:end\nroot = Text("Hello")\n',
    ],
)
def test_preserves_literal_markers_and_comments(content):
    check(parse_response_bundle(content, False), program=content, isBundle=False, error=None)
    check(
        parse_response_bundle("]]>openui:content\n" + content + "]]>openui:end", False),
        program=content.rstrip(),
        complete=True,
        error=None,
    )


def test_marker_text_inside_script_code_not_end_of_payload():
    code = 'async () => "Escaped quote: \\"; ]]>openui:end; ]]>openui:scripts"'
    response = "]]>openui:content\n" + program + scripts_section([{**script, "code": code}]) + "]]>openui:end"
    check(
        parse_response_bundle(response, False),
        program=body,
        scripts={"sales_total"},
        complete=True,
        error=None,
    )


def test_content_line_mid_line_after_cut_off():
    header = "]]>openui:content?v=2"
    response = (
        header
        + '\nroot = Text("Broken'
        + header
        + "\n"
        + program
        + scripts_section([script])
        + "]]>openui:end"
    )
    check(parse_response_bundle(response, False), program=body, scripts={"sales_total"}, complete=True)
