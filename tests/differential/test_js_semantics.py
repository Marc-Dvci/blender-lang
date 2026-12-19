"""Differential test: the JavaScript rules OpenUI Lang takes as given, in openui_lang and in Node itself.

Section 3.1 of the language spec takes string-to-number parsing, loose equality and number-to-string
formatting from ECMA-262, and clients in other languages MUST reproduce them. ``@Sort`` compares strings
with ``localeCompare`` (section 3.4). The ``url`` validation rule of lang-core is ``new URL()`` and
``pattern`` is a RegExp with no flags (section 5.4). openui_lang writes each of these in Python
(``_js.py``); this test generates values from a fixed seed, asks Node through
``tools/reference/js_semantics.mjs`` and asks the port, and expects the same answer every time.

Collation is compared on strings of the characters whose weights ``tools/reference/collation.mjs`` took
from ICU. Host names with right-to-left letters follow RFC 5893 (``test_right_to_left_hosts_follow_rfc_5893``).
"""

from __future__ import annotations

import json
import math
import random
import re
import shutil
import struct
import subprocess
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from openui_lang import _js
from openui_lang._collation_table import EXPANSIONS, IGNORABLE, MARKS, WEIGHTS

pytestmark = pytest.mark.differential

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "reference" / "js_semantics.mjs"
TABLE = ROOT / "src" / "openui_lang" / "_collation_table.py"
REPORT = ROOT / "tests" / "differential" / "report-js-semantics.json"

Case = tuple[str, list[Any], Callable[[], Any]]


# ─── values ──────────────────────────────────────────────────────────────────


def encode(value: Any) -> Any:
    """Numbers travel as {"n": text} so that NaN, the infinities and -0 survive JSON."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int | float):
        x = float(value)
        if math.isnan(x):
            return {"n": "NaN"}
        if math.isinf(x):
            return {"n": "Infinity" if x > 0 else "-Infinity"}
        if x == 0 and math.copysign(1.0, x) < 0:
            return {"n": "-0"}
        return {"n": repr(x)}
    if isinstance(value, list):
        return [encode(v) for v in value]
    return {k: encode(v) for k, v in value.items()}


def decode(value: Any) -> Any:
    if isinstance(value, dict) and set(value) == {"n"}:
        text = value["n"]
        return -0.0 if text == "-0" else float(text.replace("Infinity", "inf"))
    return value


def same(ours: Any, theirs: Any) -> bool:
    theirs = decode(theirs)
    if isinstance(theirs, dict) and "error" in theirs:
        return ours is None  # the port answers None where JavaScript throws
    numbers = (int, float)
    if isinstance(ours, numbers) and not isinstance(ours, bool) and isinstance(theirs, float):
        a, b = float(ours), theirs
        return (math.isnan(a) and math.isnan(b)) or (a == b and math.copysign(1, a) == math.copysign(1, b))
    return bool(ours == theirs) and type(ours) is type(theirs) or (ours is None and theirs is None)


# ─── generated cases ─────────────────────────────────────────────────────────

SPECIAL_NUMBERS = [0.0, -0.0, 0.5, -0.5, 1.5, 2.5, -2.5, 0.1 + 0.2, 1e21, 1e-7, 1e-6, 1.2345678901234568e20]
SPECIAL_NUMBERS += [
    5e-324,
    1.7976931348623157e308,
    math.inf,
    -math.inf,
    math.nan,
    1.005,
    2.0**53,
    2.0**53 + 2,
]
NUMBER_TEXT = list("0123456789" * 3 + ".eE+-_ xXoObBaAfF\t\n")
NUMBER_TEXT += ["Infinity", "\u00a0", "\u2028", "\ufeff", "\u3000", "1e", "e5", "0x1F", ".5", "5.", "--1"]
WORD = list("aAbBeEéÉzZ09 _-,.;:!?'\"()[]{}@*/\\&#%`^+<=>|~$") + list("ßæÆøñçüœﬁǅıİ")

URL_SCHEMES = [
    "http",
    "https",
    "ws",
    "wss",
    "ftp",
    "file",
    "HTTPS",
    "foo",
    "a+b-c.d",
    "mailto",
    "data",
    "1x",
    "x y",
]
URL_SLASHES = ["//", "/", "", "///", "\\\\", "/\\", "\\", "////"]
URL_CREDENTIALS = ["", "u@", "u:p@", "@", ":@", "u@v@", "%40@", "u:p:q@", "é@"]
URL_HOSTS = [
    *[
        "[::1]",
        "[::]",
        "[1:2:3:4:5:6:7:8]",
        "[1:2:3:4:5:6:7:8:9]",
        "[1::2::3]",
        "[::ffff:1.2.3.4]",
        "[::1.2.3]",
    ],
    *["[1:2:3:4:5:6:1.2.3.4]", "[1:2:3:4:5:6:7:1.2.3.4]", "[::1.2.3.04]", "[::1.2.3.256]", "[:1]", "[1:]"],
    *["[1::]", "[g::1]", "[12345::]", "[::1", "::1]", "[]", "[::1%25eth0]", "[fe80::1]"],
    *["127.0.0.1", "0x7f.1", "0x7f.0.0.1", "017.0.0.1", "08.1", "1.2.3", "1.2", "4294967295", "4294967296"],
    *["1.2.3.4.", "1.2.3.4.5", "256.1.1.1", "1.256", "1.65536", "0x", "0x.1", "1..1", ".1.2", "09", "x.1"],
    *["example.com", "a", "EXAMPLE.org", "a-b.c", "a_b", "-a", "a.", ".a", "a..b", "localhost"],
    *["xn--bcher-kva.example", "xn--a", "xn--", "xn--zca.de", "XN--BCHER-KVA.de", "bücher.de", "BÜCHER.de"],
    *["faß.de", "ẞ.de", "ς.gr", "☃.net", "ⓐ.com", "ｅｘａｍｐｌｅ.com", "a\u3002b", "a\u00adb", "a\u200bb"],
    *["a\u200cb", "क\u094d\u200dष", "\u0301a.com", "мойсайт.рф", "παράδειγμα.δοκιμή", "例え.テスト"],
    *["ex%41mple.com", "%zz", "a%2fb", "%e2%98%83.net", "%ff.com", "a b", "a<b", "a^b", "a|b", "a*b", "a!b"],
    *[
        "a$b",
        "a'b",
        "a(b",
        "a{b",
        'a"b',
        "a`b",
        "a~b",
        "a&b",
        "a=b",
        "a;b",
        "a,b",
        "\ufffd.com",
        "\ue000.com",
    ],
]
URL_PORTS = ["", ":", ":80", ":0", ":65535", ":65536", ":99999999999", ":8a", ":-1", ":+1", ": 80"]
URL_TAILS = ["", "/", "/p", "/a b", "?q", "#f", "/%", "\\x", "?a#b", "/..", " "]
URL_EDITS = list(":/\\@[].%#? \t-0aZé") + [""]

PATTERNS = [
    *[
        r"^\d{5}$",
        r"^[A-Z]{2}\d+$",
        r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
        r"^\+?\d[\d -]{6,}$",
        r"\bcat\b",
        r"^\w+$",
    ],
    *[r"^.{3,8}$", r"colou?r", r"^(?=.*\d)(?=.*[a-z]).{6,}$", r"^[a-zA-Z0-9_-]+$", r"^\S+$", r"^[\w.]+$"],
    *[
        r"^\p{L}+$",
        r"^[^\d]+$",
        r"^(\d+)-\1$",
        r"a$",
        r"^a.b$",
        r"^[\s\S]*$",
        r"[",
        r"(?<y>\d{4})-(?<m>\d\d)",
    ],
    *[
        r"^\u00e9$",
        r"^\x41",
        r"^[\u0400-\u04ff]+$",
        r"\d+(?!px)",
        r"(?<=\$)\d+",
        r"^\cJ$",
        r"^[\b]$",
        r"^\0$",
    ],
    *[r"^\/path$", r"^a{,2}$", r"}", r"^\k<x>$", r"^a{2,1}$", r"\W", r"\D\S", r"^[a-z]{2}(_[A-Z]{2})?$"],
    *[r"^\d*\.?\d+$", r"^#?([a-f0-9]{6}|[a-f0-9]{3})$", r"^[^<>]*$", r"(a|b)*c", r"^\u{41}$", r"^\xg$"],
]
PATTERN_TEXT = list("aAbBcz019_-@.+$ é\u0430\n\t#<>/()px{},") + [
    "cat",
    "123",
    "abc",
    "colour",
    "a@b.co",
    "\u2028",
]


def generate(rng: random.Random) -> Iterator[Case]:
    def double() -> float:
        k = rng.random()
        if k < 0.3:
            return float(struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0])
        if k < 0.6:
            return rng.uniform(-1e6, 1e6)
        if k < 0.8:
            return round(rng.uniform(-1000, 1000), rng.randint(0, 6))
        return rng.choice(SPECIAL_NUMBERS)

    def text(alphabet: list[str], longest: int) -> str:
        return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, longest)))

    def primitive() -> Any:
        return rng.choice(
            [
                None,
                rng.random() < 0.5,
                double(),
                text(NUMBER_TEXT, 6),
                text(WORD, 4),
                rng.choice([0.0, "", "0"]),
            ]
        )

    for _ in range(3000):
        x = double()
        yield "numberToString", [x], lambda x=x: _js.number_to_string(x)
        s = text(NUMBER_TEXT, 6)
        yield "stringToNumber", [s], lambda s=s: _js.string_to_number(s)
        yield "parseFloat", [s], lambda s=s: _js.parse_float(s)
        yield "trim", [s], lambda s=s: _js.js_trim(s)
    for _ in range(2000):
        x, digits = double(), rng.randint(0, 6)
        if math.isnan(x) or abs(x) < 1e21:
            yield "toFixed", [x, digits], lambda x=x, d=digits: _js.to_fixed(x, d)
        yield "round", [x], lambda x=x: _js.js_round(x)
    for _ in range(4000):
        a, b = primitive(), primitive()
        yield "looseEquals", [a, b], lambda a=a, b=b: _js.loose_equals(a, b)
        yield "strictEquals", [a, b], lambda a=a, b=b: _js.strict_equals(a, b)
        yield "objectIs", [a, b], lambda a=a, b=b: _js.object_is(a, b)
        yield "truthy", [a], lambda a=a: _js.truthy(a)
        yield "string", [a], lambda a=a: _js.js_string(a)
    for _ in range(1000):
        value = {text(WORD, 4): [primitive() for _ in range(rng.randint(0, 3))], "k": primitive()}
        yield "stringify", [value], lambda v=value: _js.json_stringify(v)
    for pattern in PATTERNS:
        for _ in range(60):
            s = text(PATTERN_TEXT, 6)
            yield "regexTest", [pattern, s], lambda p=pattern, s=s: _js.js_regex_test(p, s)
    for _ in range(20000):
        url = (
            f"{rng.choice(URL_SCHEMES)}:{rng.choice(URL_SLASHES)}{rng.choice(URL_CREDENTIALS)}"
            f"{rng.choice(URL_HOSTS)}{rng.choice(URL_PORTS)}{rng.choice(URL_TAILS)}"
        )
        if rng.random() < 0.3:
            i = rng.randrange(len(url) + 1)
            url = url[:i] + rng.choice(URL_EDITS) + url[i + 1 :]
        if rng.random() < 0.05:
            url = f" \t{url}\n "
        yield "urlValid", [url], lambda u=url: _js.url_valid(u)


def generate_collation(rng: random.Random) -> Iterator[Case]:
    accented = [
        chr(c) for c in [*range(0xC0, 0x500), *range(0x1E00, 0x1F00)] if unicodedata.decomposition(chr(c))
    ]
    characters = [*WEIGHTS, *EXPANSIONS, *IGNORABLE, *MARKS, *accented]
    for _ in range(4000):
        a, b = (
            "".join(rng.choices(WORD, k=rng.randint(0, 4))),
            "".join(rng.choices(WORD, k=rng.randint(0, 4))),
        )
        yield "localeCompare", [a, b], lambda a=a, b=b: _js.locale_compare(a, b)
    for _ in range(20000):
        a = "".join(rng.choices(characters, k=rng.randint(1, 5)))
        if rng.random() < 0.5:  # a near miss: one character changed
            i = rng.randrange(len(a))
            b = a[:i] + rng.choice(characters) + a[i + 1 :]
        else:
            b = "".join(rng.choices(characters, k=rng.randint(0, 5)))
        yield "localeCompare", [a, b], lambda a=a, b=b: _js.locale_compare(a, b)
    # Names as Blender gives them, where `_` sorts before `.` and digits before letters.
    names = [
        "Cube",
        "Cube.001",
        "Cube.010",
        "Cube_low",
        "Cube-high",
        "cube",
        "Cube 2",
        "Cube(1)",
        "Cubé",
        "Cubes",
    ]
    for a in names:
        for b in names:
            yield "localeCompare", [a, b], lambda a=a, b=b: _js.locale_compare(a, b)


# ─── running both ────────────────────────────────────────────────────────────


def node_or_skip() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("needs Node")
    return node


def run_node(node: str, cases: list[Case], tmp_path: Path) -> list[Any]:
    cases_path = tmp_path / "cases.json"
    payload = [[op, *[encode(a) for a in args]] for op, args, _ in cases]
    cases_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    done = subprocess.run([node, str(SCRIPT), str(cases_path)], check=True, capture_output=True)
    return list(json.loads(done.stdout.decode("utf-8")))


def differences(cases: list[Case], answers: list[Any]) -> list[str]:
    out = []
    for (op, args, ours), theirs in zip(cases, answers, strict=True):
        try:
            mine = ours()
        except (ValueError, TypeError) as error:
            mine = {"error": type(error).__name__}
        if op == "localeCompare":
            if float(mine) != decode(theirs):
                out.append(f"{op}{ascii(args)}: port {mine}, Node {decode(theirs)}")
        elif not same(mine, theirs):
            out.append(f"{op}{ascii(args)[:120]}: port {mine!r}, Node {decode(theirs)!r}")
    return out


def write_report(key: str, cases: list[Case], mismatches: int) -> None:
    try:
        report = json.loads(REPORT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    counts = Counter(op for op, _, _ in cases)
    report[key] = {"cases": len(cases), "by_rule": dict(sorted(counts.items())), "mismatches": mismatches}
    REPORT.write_text(json.dumps(dict(sorted(report.items())), indent=1) + "\n", encoding="utf-8")


def test_numbers_equality_strings_json_patterns_and_urls_match_node(tmp_path: Path) -> None:
    node = node_or_skip()
    cases = list(generate(random.Random(20261219)))
    found = differences(cases, run_node(node, cases, tmp_path))
    write_report("ecma262", cases, len(found))
    assert not found, f"{len(found)} of {len(cases)} differ:\n" + "\n".join(found[:20])


def test_locale_compare_matches_node_on_the_table_characters(tmp_path: Path) -> None:
    node = node_or_skip()
    made_with = re.search(r"ICU (\d+)\.", TABLE.read_text(encoding="utf-8"))
    icu = subprocess.run(
        [node, "-p", "process.versions.icu"], check=True, capture_output=True, text=True
    ).stdout.strip()
    if made_with is None or icu.split(".")[0] != made_with.group(1):
        pytest.skip(
            f"the collation table comes from ICU {made_with and made_with.group(1)}; this Node has {icu}"
        )
    cases = list(generate_collation(random.Random(20261219)))
    found = differences(cases, run_node(node, cases, tmp_path))
    write_report("collation", cases, len(found))
    assert not found, f"{len(found)} of {len(cases)} differ:\n" + "\n".join(found[:20])


@pytest.mark.parametrize(
    ("url", "valid"),
    [
        ("https://مثال.إختبار/", True),  # right-to-left labels
        ("https://a.مثال/", True),  # a left-to-right label beside a right-to-left one
        ("https://مثال1.com/", True),  # a right-to-left label may end with a digit
        ("https://1مثال.com/", False),  # condition 1: a label starts with L, R or AL
        ("https://aمثال.com/", False),  # condition 2: no left-to-right letter in a right-to-left label
        ("https://א١۱.com/", False),  # condition 4: not both kinds of digits
        ("https://مثال-.com/", False),  # condition 3: a right-to-left label ends with R, AL, EN or AN
    ],
)
def test_right_to_left_hosts_follow_rfc_5893(url: str, valid: bool) -> None:
    assert _js.url_valid(url) is valid
