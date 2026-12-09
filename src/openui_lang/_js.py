"""JavaScript semantics shared by every module. Port of the coercion rules in lang-core (builtins.ts,
evaluator.ts) and the Kotlin port's JsCoercion.kt / RegExp.kt."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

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


def _collation_key(s: str) -> tuple[str, tuple[int, ...], tuple[int, ...]]:
    """An ICU-like three-level key: base letters casefolded, then accents, then case (lower first)."""
    primary: list[str] = []
    secondary: list[int] = []
    tertiary: list[int] = []
    for c in s:
        d = unicodedata.normalize("NFD", c)
        base = d[0]
        primary.append(base.casefold())
        secondary.append(1 if len(d) > 1 else 0)
        tertiary.append(0 if c.islower() else 1 if c.isupper() else 0)
    return "".join(primary), tuple(secondary), tuple(tertiary)


def locale_compare(a: str, b: str) -> int:
    """String.prototype.localeCompare with no arguments, as @Sort uses it: `a` before `B`, `e` before `é`."""
    ka, kb = _collation_key(a), _collation_key(b)
    return (ka > kb) - (ka < kb)


# ─── Regular expressions ─────────────────────────────────────────────────────

_KNOWN_ESCAPES = frozenset("dDwWsSbBfnrtvcpuxk0123456789")

# JS \s as literal characters, for inlining into translated character classes.
_JS_WS_CHARS = "".join(chr(c) for c in sorted(_JS_WS))


def _translate_js_pattern(pattern: str) -> str:
    """Translate a JavaScript RegExp source (no flags) to Python re syntax."""
    out: list[str] = []
    i, n = 0, len(pattern)
    in_class = False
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


def url_valid(value: str) -> bool:
    """new URL(value) succeeds: an absolute URL; special schemes need a host."""
    from urllib.parse import urlsplit

    t = js_trim(value)
    if not _SCHEME.match(t):
        return False
    try:
        parts = urlsplit(t)
    except ValueError:
        return False
    if not parts.scheme:
        return False
    if parts.scheme.lower() in _SPECIAL_SCHEMES:
        if parts.scheme.lower() == "file":
            return True
        return bool(parts.hostname)
    return True
