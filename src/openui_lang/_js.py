"""JavaScript semantics shared by every module. Port of the coercion rules in lang-core (builtins.ts,
evaluator.ts) and the Kotlin port's JsCoercion.kt / RegExp.kt."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ._collation_table import CONTRACTIONS, EXPANSIONS, IGNORABLE, MARKS, WEIGHTS

__all__ = [
    "UNDEFINED",
    "Undefined",
    "js_typeof",
    "js_type",
    "truthy",
    "to_number",
    "string_to_number",
    "parse_float",
    "number_to_string",
    "js_num",
    "js_string",
    "js_get",
    "loose_equals",
    "strict_equals",
    "object_is",
    "json_stringify",
    "json_parse",
    "js_round",
    "to_fixed",
    "js_trim",
    "js_trim_end",
    "locale_compare",
    "js_regex_test",
    "url_valid",
]


class Undefined:
    """The JS `undefined` value, distinct from `null` (None). Only where TS tells them apart."""

    __slots__ = ()
    _instance: Undefined | None = None

    def __new__(cls) -> Undefined:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "undefined"

    def __bool__(self) -> bool:
        return False


UNDEFINED = Undefined()

_NULLISH = (UNDEFINED, None)


def is_nullish(v: Any) -> bool:
    return v is UNDEFINED or v is None


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ─── Types and truthiness ────────────────────────────────────────────────────


def js_typeof(v: Any) -> str:
    if v is UNDEFINED:
        return "undefined"
    if v is None:
        return "object"
    if isinstance(v, bool):
        return "boolean"
    if _is_number(v):
        return "number"
    if isinstance(v, str):
        return "string"
    if callable(v):
        return "function"
    return "object"


def js_type(v: Any) -> str:
    """`Array.isArray(v) ? "array" : typeof v`."""
    return "array" if isinstance(v, list) else js_typeof(v)


def truthy(v: Any) -> bool:
    """JS ToBoolean."""
    if v is UNDEFINED or v is None:
        return False
    if isinstance(v, bool):
        return v
    if _is_number(v):
        return not (v == 0 or math.isnan(v))
    if isinstance(v, str):
        return len(v) > 0
    return True


# ─── Numbers ─────────────────────────────────────────────────────────────────

_JS_WS = frozenset(
    [
        0x20,
        0x09,
        0x0A,
        0x0B,
        0x0C,
        0x0D,
        0xA0,
        0x1680,
        *range(0x2000, 0x200B),
        0x2028,
        0x2029,
        0x202F,
        0x205F,
        0x3000,
        0xFEFF,
    ]
)


def _is_js_ws(c: str) -> bool:
    return ord(c) in _JS_WS


def js_trim(s: str) -> str:
    """JS String.prototype.trim (its whitespace set differs from Python's)."""
    a, b = 0, len(s)
    while a < b and _is_js_ws(s[a]):
        a += 1
    while b > a and _is_js_ws(s[b - 1]):
        b -= 1
    return s[a:b]


def js_trim_end(s: str) -> str:
    b = len(s)
    while b > 0 and _is_js_ws(s[b - 1]):
        b -= 1
    return s[:b]


_DECIMAL_LITERAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")


def string_to_number(s: str) -> float:
    """ECMA-262 StringToNumber (`Number(s)`); NaN when the string is not a number."""
    t = js_trim(s)
    if t == "":
        return 0.0
    if len(t) > 2 and t[0] == "0" and t[1] in "xXoObB":
        radix = {"x": 16, "X": 16, "o": 8, "O": 8, "b": 2, "B": 2}[t[1]]
        digits = t[2:]
        allowed = "0123456789abcdefghijklmnopqrstuvwxyz"[:radix]
        if all(c.lower() in allowed for c in digits):
            try:
                return float(int(digits, radix))
            except ValueError:
                return math.nan
        return math.nan
    if t in ("Infinity", "+Infinity"):
        return math.inf
    if t == "-Infinity":
        return -math.inf
    if not _DECIMAL_LITERAL.match(t):
        return math.nan
    try:
        return float(t)
    except ValueError:
        return math.nan


def parse_float(s: str) -> float:
    """JS global parseFloat: a numeric prefix, else NaN."""
    a = 0
    while a < len(s) and _is_js_ws(s[a]):
        a += 1
    t = s[a:]
    j = 0
    if j < len(t) and t[j] in "+-":
        j += 1
    if t.startswith("Infinity", j):
        return -math.inf if t.startswith("-") else math.inf
    digits = 0
    while j < len(t) and t[j].isdigit() and t[j] in "0123456789":
        j += 1
        digits += 1
    if j < len(t) and t[j] == ".":
        j += 1
        while j < len(t) and t[j] in "0123456789":
            j += 1
            digits += 1
    if digits == 0:
        return math.nan
    end = j
    if j < len(t) and t[j] in "eE":
        k = j + 1
        if k < len(t) and t[k] in "+-":
            k += 1
        ds = k
        while k < len(t) and t[k] in "0123456789":
            k += 1
        if k > ds:
            end = k
    try:
        return float(t[:end])
    except ValueError:
        return math.nan


def to_number(v: Any) -> float:
    """lang-core builtins.ts toNumber: numeric strings parse (NaN as 0), booleans as 1/0, else 0."""
    if _is_number(v):
        return float(v)
    if isinstance(v, str):
        n = string_to_number(v)
        return 0.0 if math.isnan(n) else n
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    return 0.0


def number_to_string(x: float | int) -> str:
    """ECMA-262 Number::toString(10): `3.0` prints `3`, `1e21` exponential, `-0` prints `0`."""
    if isinstance(x, int):
        return str(x)
    if math.isnan(x):
        return "NaN"
    if x == 0:
        return "0"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x < 0:
        return "-" + number_to_string(-x)
    # repr gives the shortest round-tripping digits, as JS does; reformat them per the spec.
    d = Decimal(repr(x))
    digits = "".join(str(i) for i in d.as_tuple().digits)
    exp = int(d.as_tuple().exponent)
    while digits.endswith("0"):
        digits = digits[:-1]
        exp += 1
    k = len(digits)
    n = k + exp
    if k <= n <= 21:
        return digits + "0" * (n - k)
    if 0 < n <= 21:
        return digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return "0." + "0" * (-n) + digits
    e = n - 1
    mantissa = digits[0] + ("." + digits[1:] if k > 1 else "")
    return f"{mantissa}e{'+' if e >= 0 else '-'}{abs(e)}"


def js_num(x: float) -> int | float:
    """Keep integral results as int so JSON matches JS; -0, NaN and infinities stay float."""
    if math.isnan(x) or math.isinf(x):
        return x
    if x == int(x) and abs(x) < 1e21:
        if x == 0 and math.copysign(1.0, x) < 0:
            return x  # -0 keeps its sign for Object.is
        return int(x)
    return x


def to_fixed(x: float, digits: int) -> str:
    """JS Number.prototype.toFixed: round half away from zero on the exact binary value."""
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        x = 0.0  # -0 is not below zero, so it prints without a sign
    d = Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f"{d:.{digits}f}"


def js_round(x: float) -> float:
    """JS Math.round: a half rounds up (toward +Infinity), keeping -0."""
    if math.isnan(x) or math.isinf(x):
        return x
    f = math.floor(x)
    if x == f:
        return float(x)
    r = float(f)
    if x - f >= 0.5:
        r += 1.0
    if r == 0 and x < 0:
        return -0.0
    return r


# ─── Strings ─────────────────────────────────────────────────────────────────


def js_string(v: Any) -> str:
    """JS String(v): arrays join with ',', null/undefined items as '', other objects '[object Object]'."""
    if v is UNDEFINED:
        return "undefined"
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if _is_number(v):
        return number_to_string(v)
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return ",".join("" if is_nullish(item) else js_string(item) for item in v)
    return "[object Object]"


def js_get(obj: Any, key: str) -> Any:
    """JS obj[key] for plain values: missing reads are undefined; arrays/strings index by number."""
    if isinstance(obj, dict):
        return obj.get(key, UNDEFINED)
    if isinstance(obj, (list, str)):
        if key == "length":
            return len(obj)
        if key.lstrip("-").isdigit() and str(int(key)) == key:
            idx = int(key)
            if 0 <= idx < len(obj):
                return obj[idx]
        return UNDEFINED
    return UNDEFINED


# ─── Equality ────────────────────────────────────────────────────────────────


def _is_primitive(v: Any) -> bool:
    return v is UNDEFINED or v is None or isinstance(v, (bool, int, float, str))


def strict_equals(a: Any, b: Any) -> bool:
    """JS ===: primitives by value (NaN unequal), objects by identity."""
    if _is_number(a) and _is_number(b):
        return bool(a == b)
    if isinstance(a, bool) and isinstance(b, bool):
        return a is b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if is_nullish(a) and is_nullish(b):
        return a is b
    return a is b


def object_is(a: Any, b: Any) -> bool:
    """JS Object.is: like === but NaN equals NaN and -0 differs from 0."""
    if _is_number(a) and _is_number(b):
        if math.isnan(a) and math.isnan(b):
            return True
        if a == 0 and b == 0:
            return math.copysign(1.0, a) == math.copysign(1.0, b)
        return bool(a == b)
    return strict_equals(a, b)


def loose_equals(a: Any, b: Any) -> bool:
    """ECMA-262 IsLooselyEqual (`==`)."""
    ap, bp = _is_primitive(a), _is_primitive(b)
    if not ap and not bp:
        return a is b
    if is_nullish(a) or is_nullish(b):
        return is_nullish(a) and is_nullish(b)
    if ap and bp:
        if js_typeof(a) == js_typeof(b):
            return strict_equals(a, b)
        if _is_number(a) and isinstance(b, str):
            return bool(a == string_to_number(b))
        if isinstance(a, str) and _is_number(b):
            return bool(string_to_number(a) == b)
        if isinstance(a, bool):
            return loose_equals(1.0 if a else 0.0, b)
        if isinstance(b, bool):
            return loose_equals(a, 1.0 if b else 0.0)
        return False
    # One object, one primitive (not nullish): ToPrimitive of the object first.
    if isinstance(a, bool):
        return loose_equals(1.0 if a else 0.0, b)
    if isinstance(b, bool):
        return loose_equals(a, 1.0 if b else 0.0)
    prim = js_string(b) if ap else js_string(a)
    return loose_equals(a, prim) if ap else loose_equals(prim, b)


# ─── JSON ────────────────────────────────────────────────────────────────────

_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _quote(s: str) -> str:
    out = ['"']
    for c in s:
        esc = _ESCAPES.get(c)
        if esc is not None:
            out.append(esc)
        elif ord(c) < 0x20 or 0xD800 <= ord(c) <= 0xDFFF:
            # Control chars and lone surrogates (well-formed JSON.stringify)
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    out.append('"')
    return "".join(out)


def json_stringify(v: Any) -> str | None:
    """JSON.stringify: compact separators, key order kept, undefined dropped, NaN/Infinity as null.
    None stands for the undefined result of stringifying undefined itself. Raises ValueError on cycles."""
    active: set[int] = set()

    def ser(x: Any) -> str | None:
        if x is UNDEFINED or callable(x):
            return None
        if x is None:
            return "null"
        if isinstance(x, bool):
            return "true" if x else "false"
        if _is_number(x):
            if math.isnan(x) or math.isinf(x):
                return "null"
            return number_to_string(x)
        if isinstance(x, str):
            return _quote(x)
        if isinstance(x, list):
            if id(x) in active:
                raise ValueError("Converting circular structure to JSON")
            active.add(id(x))
            try:
                return "[" + ",".join(ser(item) or "null" for item in x) + "]"
            finally:
                active.discard(id(x))
        if isinstance(x, dict):
            if id(x) in active:
                raise ValueError("Converting circular structure to JSON")
            active.add(id(x))
            try:
                parts = []
                for k, val in x.items():
                    s = ser(val)
                    if s is not None:
                        parts.append(f"{_quote(str(k))}:{s}")
                return "{" + ",".join(parts) + "}"
            finally:
                active.discard(id(x))
        return None

    return ser(v)


def _reject_constant(s: str) -> Any:
    raise ValueError(f"Unexpected token {s} in JSON")


def json_parse(s: str) -> Any:
    """JSON.parse (rejects NaN/Infinity literals as JS does)."""
    return json.loads(s, parse_constant=_reject_constant)


# ─── Collation ───────────────────────────────────────────────────────────────


# Unknown characters sort after the table, by code point; unknown marks count as accents after the known ones.
_UNKNOWN_PRIMARY = 1_000_000
_UNKNOWN_MARK = 10_000


def _collation_elements(s: str) -> list[tuple[float, float, float]]:
    """ICU's collation elements for ``s``: (letter, accent, case) weights, 0 where an element does not
    count at that level. An accented character is its letter followed by its marks, in canonical order."""
    out: list[tuple[float, float, float]] = []
    marks: list[str] = []  # the marks of the letter being read

    def flush() -> None:
        if marks:
            for mark in unicodedata.normalize("NFD", "a" + "".join(marks))[1:]:  # canonical order
                weight = MARKS.get(mark)
                if weight is None:
                    out.append((0, _UNKNOWN_MARK + ord(mark), 0))
                elif weight:
                    out.append((0, weight, 0))
            marks.clear()

    text = unicodedata.normalize("NFC", s)
    for pair, single in CONTRACTIONS.items():
        text = text.replace(pair, single)
    for c in text:
        if c in IGNORABLE:
            continue
        if c not in WEIGHTS and unicodedata.category(c).startswith("M"):
            marks.append(c)
            continue
        flush()
        decomposed = unicodedata.normalize("NFD", c)
        if c in WEIGHTS or c in EXPANSIONS or decomposed == c:
            out.extend(_char_elements(c))
        else:
            out.extend(_char_elements(decomposed[0]))
            marks.extend(decomposed[1:])
    flush()
    return out


def _char_elements(c: str) -> list[tuple[float, float, float]]:
    """The elements of one base character: a letter of the table, several letters, or an unknown one."""
    weights = WEIGHTS.get(c)
    if weights is not None:
        letter, own_accent, case = weights
        return [(letter, 1, case + 1)] + ([(0, own_accent, 0)] if own_accent else [])
    expansion = EXPANSIONS.get(c)
    if expansion is not None:
        letters, level, side, accent = expansion
        elements = [list(e) for e in _collation_elements(letters)]
        if level == 2:
            elements.insert(1, [0, accent, 0])  # the accent comes right after the first letter (`æ` > `äe`)
        else:
            last = max(i for i, e in enumerate(elements) if e[0])
            elements[last][2] += 0.5 * side
        return [(e[0], e[1], e[2]) for e in elements]
    unknown = unicodedata.normalize("NFD", c)[0].casefold()[0]
    return [(_UNKNOWN_PRIMARY + ord(unknown), 1, 2 if c.isupper() else 1)]


def locale_compare(a: str, b: str) -> int:
    """String.prototype.localeCompare with no arguments, as @Sort uses it, on ICU's weights: letters
    first, then accents, then case. So `a` sorts before `B`, `e` before `é`, `_` before `.`, and `æ` as `ae`."""
    ea, eb = _collation_elements(a), _collation_elements(b)
    for level in range(3):
        ka = [e[level] for e in ea if e[level]]
        kb = [e[level] for e in eb if e[level]]
        if ka != kb:
            return -1 if ka < kb else 1
    return 0


# ─── Regular expressions ─────────────────────────────────────────────────────

_KNOWN_ESCAPES = frozenset("dDwWsSbBfnrtvcpuxk0123456789")

# JS \s as literal characters, for inlining into translated character classes.
_JS_WS_CHARS = "".join(chr(c) for c in sorted(_JS_WS))


_JS_QUANTIFIER = re.compile(r"\{\d+(?:,\d*)?\}")


def _translate_js_pattern(pattern: str) -> str:
    """Translate a JavaScript RegExp source (no flags) to Python re syntax.

    With no flags, JavaScript keeps its legacy rules (ECMA-262 Annex B): an unknown escape is the letter
    itself (`\\p` is `p`, `\\u` without four hex digits is `u`, `\\k` is `k` when no group has a name), and a
    `{` that does not start a quantifier such as `{2}` or `{2,5}` is a brace (`a{,2}` is `a`, `{`, `,`, `2`, `}`).
    """
    out: list[str] = []
    i, n = 0, len(pattern)
    in_class = False
    named_groups = re.search(r"\(\?<(?![=!])", pattern) is not None
    while i < n:
        c = pattern[i]
        if c == "\\":
            if i + 1 >= n:
                raise re.error("trailing backslash")
            e = pattern[i + 1]
            if e == "s":
                # JS \s is Unicode whitespace; re.ASCII would narrow it.
                out.append(_JS_WS_CHARS if in_class else "[" + _JS_WS_CHARS + "]")
                i += 2
                continue
            if e == "S" and not in_class:
                out.append("[^" + _JS_WS_CHARS + "]")
                i += 2
                continue
            if e == "u" and re.match(r"[0-9a-fA-F]{4}", pattern[i + 2 : i + 6]):
                out.append(pattern[i : i + 6])
                i += 6
                continue
            if e == "x" and re.match(r"[0-9a-fA-F]{2}", pattern[i + 2 : i + 4]):
                out.append(pattern[i : i + 4])
                i += 4
                continue
            if e == "c" and i + 2 < n and pattern[i + 2].isascii() and pattern[i + 2].isalpha():
                out.append(chr(ord(pattern[i + 2]) % 32))
                i += 3
                continue
            if e in "ux":
                out.append(e)  # Annex B identity escape: no hex digits follow
                i += 2
                continue
            if e in "pP" or (e == "k" and not named_groups):
                out.append(e)  # Annex B identity escape (\p{L} needs the u flag)
                i += 2
                continue
            if e == "B" and in_class:
                out.append(e)  # [\B] is a B in a class
                i += 2
                continue
            if e == "k" and i + 2 < n and pattern[i + 2] == "<":
                end = pattern.find(">", i + 3)
                if end < 0:
                    raise re.error("unterminated group name")
                out.append(f"(?P={pattern[i + 3 : end]})")
                i = end + 1
                continue
            if e in "89":
                out.append(e)  # Annex B identity escape
                i += 2
                continue
            if e not in _KNOWN_ESCAPES and e.isascii() and e.isalpha():
                out.append(e)  # Annex B identity escape (\q is q)
                i += 2
                continue
            out.append(pattern[i : i + 2])
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
            out.append(c)
            i += 1
            continue
        if c == "[":
            in_class = True
            if pattern.startswith("[^]", i):
                out.append("[\\s\\S]")
                i += 3
                in_class = False
                continue
            if pattern.startswith("[]", i):
                out.append("(?!)")  # the empty class matches nothing
                i += 2
                in_class = False
                continue
            out.append(c)
            i += 1
            continue
        if c == "(":
            if pattern.startswith("(?<", i) and not pattern.startswith(("(?<=", "(?<!"), i):
                out.append("(?P<")
                i += 3
                continue
            out.append(c)
            i += 1
            continue
        if c == "{":
            quantifier = _JS_QUANTIFIER.match(pattern, i)
            if quantifier:
                out.append(quantifier.group())
                i = quantifier.end()
            else:
                out.append("\\{")  # Annex B: a brace that starts no quantifier is a brace
                i += 1
            continue
        if c == "$":
            out.append("\\Z")  # JS $ anchors the very end, not before a final newline
            i += 1
            continue
        if c == ".":
            out.append("[^\\n\\r\\u2028\\u2029]")
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def js_regex_test(pattern: str, value: str) -> bool | None:
    """JS new RegExp(pattern).test(value); None when JS would throw (the rule then passes)."""
    try:
        compiled = re.compile(_translate_js_pattern(pattern), re.ASCII)
    except (re.error, ValueError, OverflowError):
        return None
    return compiled.search(value) is not None


# ─── URLs ────────────────────────────────────────────────────────────────────

_SPECIAL_SCHEMES = frozenset(["http", "https", "ws", "wss", "ftp", "file"])
_SCHEME = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:")
_C0_OR_SPACE = "".join(chr(c) for c in range(0x21))
_FORBIDDEN_HOST = frozenset("\x00\t\n\r #/:<>?@[\\]^|")
_FORBIDDEN_DOMAIN = _FORBIDDEN_HOST | frozenset(chr(c) for c in range(0x20)) | {"%", "\x7f"}
_HEX = frozenset("0123456789abcdefABCDEF")
_DIGITS = frozenset("0123456789")
_IGNORED_IN_DOMAINS = frozenset("\u00ad\u034f\u180b\u180c\u180d\u200b\u2060\ufeff") | frozenset(
    chr(c) for c in range(0xFE00, 0xFE10)
)


def url_valid(value: str) -> bool:
    """`new URL(value)` succeeds, as the url rule of lang-core checks it: the WHATWG URL parser, with no
    base URL, accepts the value.

    Only the steps that can fail are followed: the scheme, the slashes of special schemes, credentials,
    the host (a domain, an IPv4 or IPv6 address, or an opaque host) and the port. A path, a query or a
    fragment never makes a URL fail.
    """
    t = re.sub("[\t\n\r]", "", value.strip(_C0_OR_SPACE))
    match = _SCHEME.match(t)
    if not match:
        return False  # with no base URL, a URL without a scheme fails
    scheme = match.group()[:-1].lower()
    rest = t[match.end() :]
    if scheme == "file":
        if len(rest) < 2 or rest[0] not in "/\\" or rest[1] not in "/\\":
            return True  # a path
        host = re.split(r"[/\\?#]", rest[2:], maxsplit=1)[0]
        if host == "" or re.fullmatch(r"[a-zA-Z][:|]", host):
            return True  # no host, or a Windows drive letter
        return _host_valid(host, special=True)
    if scheme in _SPECIAL_SCHEMES:
        return _authority_valid(rest.lstrip("/\\"), special=True)
    if rest.startswith("//"):
        return _authority_valid(rest[2:], special=False)
    return True  # an opaque path, such as mailto:someone


def _authority_valid(rest: str, special: bool) -> bool:
    authority = re.split(r"[/\\?#]" if special else r"[/?#]", rest, maxsplit=1)[0]
    if "@" in authority:
        authority = authority.rsplit("@", 1)[1]
        if authority == "":
            return False  # credentials and no host
    inside_brackets = False
    for i, c in enumerate(authority):
        if c == "[":
            inside_brackets = True
        elif c == "]":
            inside_brackets = False
        elif c == ":" and not inside_brackets:
            host, port = authority[:i], authority[i + 1 :]
            if host == "" or not all(d in _DIGITS for d in port):
                return False
            if port and int(port) > 65535:
                return False
            return _host_valid(host, special)
    if authority == "":
        return not special
    return _host_valid(authority, special)


def _host_valid(host: str, special: bool) -> bool:
    if host.startswith("["):
        return host.endswith("]") and _ipv6_valid(host[1:-1])
    if not special:
        return not any(c in _FORBIDDEN_HOST for c in host)  # an opaque host
    domain = _percent_decode(host)
    ascii_domain = _domain_to_ascii(domain)
    if ascii_domain is None:
        return False
    if _ends_in_a_number(ascii_domain):
        return _ipv4_valid(ascii_domain)
    return True


def _percent_decode(text: str) -> str:
    """Percent-decode, then read the bytes as UTF-8 (invalid bytes become U+FFFD)."""
    data = bytearray()
    raw = text.encode("utf-8")
    i = 0
    while i < len(raw):
        if raw[i] == 0x25 and i + 2 < len(raw) and chr(raw[i + 1]) in _HEX and chr(raw[i + 2]) in _HEX:
            data.append(int(raw[i + 1 : i + 3], 16))
            i += 3
        else:
            data.append(raw[i])
            i += 1
    return data.decode("utf-8", errors="replace")


def _domain_to_ascii(domain: str) -> str | None:
    labels = domain.split(".")
    if domain.isascii() and not any(label.lower().startswith("xn--") for label in labels):
        result: str | None = domain.lower()
    else:
        result = _uts46_to_ascii(domain)
    if not result or any(c in _FORBIDDEN_DOMAIN for c in result):
        return None
    return result


def _uts46_to_ascii(domain: str) -> str | None:
    """UTS #46 ToASCII as URLs use it: nontransitional, no hyphen, DNS length or STD3 checks; joiners and
    bidirectional labels checked. The mapping is NFKC with case folding."""
    if not _code_points_allowed(domain):
        return None
    mapped = "".join(c for c in domain if c not in _IGNORED_IN_DOMAINS)
    for c in ("\u3002", "\uff0e", "\uff61"):
        mapped = mapped.replace(c, ".")
    mapped = unicodedata.normalize("NFC", _nfkc_casefold(mapped))
    labels = []
    for label in mapped.split("."):
        if label.lower().startswith("xn--"):
            try:
                decoded = label[4:].encode("ascii").decode("punycode")
            except (UnicodeError, ValueError):
                return None
            if decoded == "" or decoded.isascii() or not _code_points_allowed(decoded):
                return None
            if _nfkc_casefold(decoded) != decoded:
                return None  # a decoded label holds only characters the mapping keeps
            if not _label_valid(decoded):
                return None
            labels.append((decoded, label.lower()))
        else:
            if not _label_valid(label):
                return None
            ascii_label = label if label.isascii() else "xn--" + label.encode("punycode").decode("ascii")
            labels.append((label, ascii_label))
    if any(unicodedata.bidirectional(c) in ("R", "AL", "AN") for label, _ in labels for c in label):
        if not all(_bidi_label_valid(label) for label, _ in labels):
            return None
    return ".".join(ascii_label for _, ascii_label in labels)


def _code_points_allowed(text: str) -> bool:
    """No unassigned, private-use, surrogate or non-ASCII control code point, and no U+FFFD."""
    for c in text:
        category = unicodedata.category(c)
        if category in ("Cn", "Co", "Cs") or c == "\ufffd" or (category == "Cc" and not c.isascii()):
            return False
    return True


# Nontransitional processing keeps these as they are; capital sharp s becomes ß rather than ss.
_DEVIATIONS = {"\u00df": "\u00df", "\u03c2": "\u03c2", "\u1e9e": "\u00df"}


def _nfkc_casefold(text: str) -> str:
    folded = "".join(_DEVIATIONS.get(c) or c.casefold() for c in unicodedata.normalize("NFKC", text))
    return unicodedata.normalize("NFKC", folded)


def _label_valid(label: str) -> bool:
    if label.startswith("xn--") or (label and unicodedata.category(label[0]).startswith("M")):
        return False
    for i, c in enumerate(label):
        # ZWNJ and ZWJ only after a virama (the ContextJ rule both share).
        if c in "\u200c\u200d" and (i == 0 or unicodedata.combining(label[i - 1]) != 9):
            return False
    return True


def _bidi_label_valid(label: str) -> bool:
    """RFC 5893 section 2, for a label of a domain with right-to-left text."""
    if not label:
        return True
    kinds = [unicodedata.bidirectional(c) for c in label]
    end = [k for k in kinds if k != "NSM"] or kinds
    if kinds[0] in ("R", "AL"):
        allowed = {"R", "AL", "AN", "EN", "ES", "CS", "ET", "ON", "BN", "NSM"}
        if not set(kinds) <= allowed or end[-1] not in ("R", "AL", "EN", "AN"):
            return False
        return not ("EN" in kinds and "AN" in kinds)
    if kinds[0] == "L":
        allowed = {"L", "EN", "ES", "CS", "ET", "ON", "BN", "NSM"}
        return set(kinds) <= allowed and end[-1] in ("L", "EN")
    return False


def _ipv4_number(part: str) -> int | None:
    if part == "":
        return None
    radix = 10
    if len(part) >= 2 and part[:2] in ("0x", "0X"):
        part, radix = part[2:], 16
    elif len(part) >= 2 and part[0] == "0":
        part, radix = part[1:], 8
    if part == "":
        return 0
    digits = {10: _DIGITS, 8: frozenset("01234567"), 16: _HEX}[radix]
    if not all(c in digits for c in part):
        return None
    return int(part, radix)


def _ends_in_a_number(host: str) -> bool:
    parts = host.split(".")
    if parts[-1] == "":
        if len(parts) == 1:
            return False
        parts.pop()
    last = parts[-1]
    if last and all(c in _DIGITS for c in last):
        return True
    return _ipv4_number(last) is not None


def _ipv4_valid(host: str) -> bool:
    parts = host.split(".")
    if parts[-1] == "" and len(parts) > 1:
        parts.pop()
    if len(parts) > 4:
        return False
    numbers = [_ipv4_number(part) for part in parts]
    if any(n is None for n in numbers):
        return False
    values = [n for n in numbers if n is not None]
    if any(n > 255 for n in values[:-1]):
        return False
    return values[-1] < 1 << (8 * (5 - len(values)))


def _ipv6_valid(text: str) -> bool:
    """The WHATWG IPv6 parser, for success or failure only."""
    n = len(text)
    i = 0
    piece = 0
    compress: int | None = None
    if text.startswith(":"):
        if not text.startswith("::"):
            return False
        i, piece = 2, 1
        compress = piece
    while i < n:
        if piece == 8:
            return False
        if text[i] == ":":
            if compress is not None:
                return False
            i += 1
            piece += 1
            compress = piece
            continue
        length = 0
        while length < 4 and i < n and text[i] in _HEX:
            i += 1
            length += 1
        if i < n and text[i] == ".":
            if length == 0 or piece > 6:
                return False
            i -= length
            numbers_seen = 0
            while i < n:
                if numbers_seen > 0:
                    if text[i] == "." and numbers_seen < 4:
                        i += 1
                    else:
                        return False
                if i >= n or text[i] not in _DIGITS:
                    return False
                value: int | None = None
                while i < n and text[i] in _DIGITS:
                    digit = int(text[i])
                    if value is None:
                        value = digit
                    elif value == 0:
                        return False
                    else:
                        value = value * 10 + digit
                    if value > 255:
                        return False
                    i += 1
                numbers_seen += 1
                if numbers_seen in (2, 4):
                    piece += 1
            if numbers_seen != 4:
                return False
            break
        if i < n and text[i] == ":":
            i += 1
            if i >= n:
                return False
        elif i < n:
            return False
        piece += 1
    return compress is not None or piece == 8
