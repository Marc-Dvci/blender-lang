"""The JavaScript rules openui_lang reproduces, on cases where the port once answered otherwise than Node.

``tests/differential/test_js_semantics.py`` compares the same functions with Node on generated values;
these cases need no Node and fail if one of the fixes is undone.
"""

from __future__ import annotations

import functools

import pytest

from openui_lang._js import js_regex_test, locale_compare, to_fixed, url_valid


def sort(values: list[str]) -> list[str]:
    return sorted(values, key=functools.cmp_to_key(locale_compare))


def test_object_names_sort_as_a_browser_sorts_them() -> None:
    # ICU's order, as Node gives it: letters before accents before case, then space, `_`, `-`, `.`, `(`.
    names = ["Cube.001", "Cube_low", "Cube-high", "Cube 2", "Cube", "cube", "Cube(1)", "Cubé", "Cubes"]
    assert sort(names) == [
        "cube",
        "Cube",
        "Cubé",
        "Cube 2",
        "Cube_low",
        "Cube-high",
        "Cube.001",
        "Cube(1)",
        "Cubes",
    ]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("ae", "æ"),  # æ is two letters with an accent after the first
        ("äe", "æ"),  # and that accent outranks the umlaut
        ("ss", "ß"),
        ("śs", "ß"),
        ("Æ", "ǽ"),  # ǽ is æ with an acute
        ("l", "l·"),  # l· is an accented l, not an l and a dot
        ("l·", "lz"),
        ("tɕ", "ʨ"),  # ʨ is t and ɕ
        ("και", "ϗ"),  # ϗ is three letters
        ("o", "ø"),  # ø is o with an accent of its own
        ("ő", "ø"),
        ("и", "й"),  # й is a letter of its own, after и
        ("йа", "к"),
        ("Ó\u0358", "Ó\u0348"),  # marks compare in canonical order: U+0348 goes below, before the acute
    ],
)
def test_collation_follows_icu(first: str, second: str) -> None:
    assert locale_compare(first, second) == -1
    assert locale_compare(second, first) == 1


def test_canonically_equal_strings_compare_equal() -> None:
    assert locale_compare("é", "e\u0301") == 0
    assert locale_compare("ŀ", "l·") == 0
    assert locale_compare("a\u00adb", "ab") == 0  # a soft hyphen is ignored


@pytest.mark.parametrize(
    ("pattern", "value", "matches"),
    [
        (r"^\p{L}+$", "p{L}", True),  # with no u flag, \p is the letter p and {L} is text
        (r"^\p{L}+$", "abc", False),
        (r"^a{,2}$", "a{,2}", True),  # {,2} starts no quantifier, so it is text
        (r"^a{,2}$", "", False),
        (r"^\k<x>$", "k<x>", True),  # \k is the letter k when no group has a name
        (r"^(?<x>a)\k<x>$", "aa", True),
        (r"^\u{41}$", "u" * 41, True),  # \u with no four hex digits is the letter u
        (r"^\xg$", "xg", True),
        (r"^[\B]$", "B", True),
        (r"^a{2}$", "aa", True),
    ],
)
def test_patterns_follow_javascript_without_flags(pattern: str, value: str, matches: bool) -> None:
    assert js_regex_test(pattern, value) is matches


@pytest.mark.parametrize(
    ("url", "valid"),
    [
        ("https://example.com", True),
        ("HTTP:/a/", True),  # a special scheme skips any slashes
        ("http:example.com", True),
        ("http:///a/a b", True),
        ("mailto:someone", True),  # an opaque path needs no host
        ("foo://", True),
        ("file:///C:/x", True),
        ("http://", False),
        ("http://u@", False),  # credentials and no host
        ("http://h:65536", False),
        ("http://h:8a", False),
        ("http://999.1.1.1", False),  # ends in a number, so it must be an IPv4 address
        ("http://1.2.3", True),
        ("http://0x7f.1", True),
        ("http://[::1]", True),
        ("http://[1::2::3]", False),
        ("http://[::1.2.3.256]", False),
        ("http://exa mple.com", False),
        ("http://%zz", False),
        ("http://ex%41mple.com", True),
        ("http://bücher.de", True),
        ("http://xn--zca.de", True),  # ß stays ß
        ("http://xn--a", False),  # decodes to a control character
        ("foo://a b", False),  # an opaque host may not hold a space
        ("example.com", False),  # no scheme
    ],
)
def test_url_follows_the_whatwg_parser(url: str, valid: bool) -> None:
    assert url_valid(url) is valid


def test_to_fixed_prints_negative_zero_without_a_sign() -> None:
    assert to_fixed(-0.0, 2) == "0.00"
    assert to_fixed(-0.001, 2) == "-0.00"  # below zero, so the sign stays, as in JavaScript
