"""Lexer for OpenUI Lang. Port of lang-core src/parser/lexer.ts."""

from __future__ import annotations

import json

from .._js import js_num, string_to_number
from .tokens import T, Token

_PUNCT = {
    "(": T.LParen,
    ")": T.RParen,
    "[": T.LBrack,
    "]": T.RBrack,
    "{": T.LBrace,
    "}": T.RBrace,
    ",": T.Comma,
    ":": T.Colon,
    ".": T.Dot,
    "?": T.Question,
    "+": T.Plus,
    "*": T.Star,
    "%": T.Percent,
}

# Tokens after which a `-` is subtraction, not the sign of a number literal.
_AFTER_VALUE = frozenset(
    [T.Num, T.Str, T.Ident, T.Type, T.RParen, T.RBrack, T.True_, T.False_, T.Null, T.StateVar, T.BuiltinCall]
)


def _is_digit(c: str) -> bool:
    return "0" <= c <= "9"


def _is_alpha(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or c == "_"


def _is_word(c: str) -> bool:
    return _is_alpha(c) or _is_digit(c)


def _double_quoted(raw: str, closed: bool) -> str:
    """Unescape with JSON.parse; on failure keep the raw text without its quotes (streaming parity)."""
    text = raw if closed else raw + '"'
    try:
        value = json.loads(text)
        if isinstance(value, str):
            return value
    except ValueError:
        pass
    return raw.strip('"')


def tokenize(src: str) -> list[Token]:
    """Tokenize source text into a flat token array. Lexing never fails."""
    tokens: list[Token] = []
    i, n = 0, len(src)

    while i < n:
        # Horizontal whitespace is skipped; newlines are significant.
        while i < n and src[i] in " \t\r":
            i += 1
        if i >= n:
            break
        c = src[i]

        if c == "\n":
            tokens.append(Token(T.Newline, start=i))
            i += 1
            continue

        punct = _PUNCT.get(c)
        if punct is not None:
            tokens.append(Token(punct))
            i += 1
            continue

        if c in "=!><":
            two = c + "="
            if src.startswith(two, i):
                kind = {"=": T.EqEq, "!": T.NotEq, ">": T.GreaterEq, "<": T.LessEq}[c]
                tokens.append(Token(kind))
                i += 2
            else:
                kind = {"=": T.Equals, "!": T.Not, ">": T.Greater, "<": T.Less}[c]
                tokens.append(Token(kind))
                i += 1
            continue

        # A single & or | means && or ||.
        if c == "&":
            tokens.append(Token(T.And))
            i += 2 if src.startswith("&&", i) else 1
            continue
        if c == "|":
            tokens.append(Token(T.Or))
            i += 2 if src.startswith("||", i) else 1
            continue

        # Line comment: // or # to the end of the line.
        if c == "#" or src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/":
            tokens.append(Token(T.Slash))
            i += 1
            continue

        if c == '"':
            start = i
            i += 1
            closed = False
            while i < n:
                if src[i] == "\\":
                    i += 2
                elif src[i] == '"':
                    i += 1
                    closed = True
                    break
                else:
                    i += 1
            tokens.append(Token(T.Str, _double_quoted(src[start:i], closed)))
            continue

        if c == "'":
            i += 1
            parts: list[str] = []
            while i < n:
                if src[i] == "\\":
                    i += 1
                    if i < n:
                        esc = src[i]
                        parts.append({"'": "'", "\\": "\\", "n": "\n", "t": "\t"}.get(esc, esc))
                        i += 1
                elif src[i] == "'":
                    i += 1
                    break
                else:
                    parts.append(src[i])
                    i += 1
            tokens.append(Token(T.Str, "".join(parts)))
            continue

        if c == "-":
            prev = tokens[-1].t if tokens else None
            after_value = prev in _AFTER_VALUE
            if after_value or not (i + 1 < n and _is_digit(src[i + 1])):
                tokens.append(Token(T.Minus))
                i += 1
                continue
            # A negative number literal falls through to number parsing.

        if _is_digit(c) or (c == "-" and i + 1 < n and _is_digit(src[i + 1])):
            start = i
            if src[i] == "-":
                i += 1
            while i < n and _is_digit(src[i]):
                i += 1
            if i + 1 < n and src[i] == "." and _is_digit(src[i + 1]):
                i += 1
                while i < n and _is_digit(src[i]):
                    i += 1
            if i < n and src[i] in "eE":
                i += 1
                if i < n and src[i] in "+-":
                    i += 1
                while i < n and _is_digit(src[i]):
                    i += 1
            # JS `+text`: a dangling exponent gives NaN, which stays a float.
            tokens.append(Token(T.Num, js_num(string_to_number(src[start:i]))))
            continue

        if c == "$" and i + 1 < n and _is_alpha(src[i + 1]):
            start = i
            i += 1
            while i < n and _is_word(src[i]):
                i += 1
            tokens.append(Token(T.StateVar, src[start:i], start))
            continue

        if _is_alpha(c):
            start = i
            while i < n and _is_word(src[i]):
                i += 1
            word = src[start:i]
            if word == "true":
                tokens.append(Token(T.True_))
            elif word == "false":
                tokens.append(Token(T.False_))
            elif word == "null":
                tokens.append(Token(T.Null))
            else:
                tokens.append(Token(T.Type if "A" <= c <= "Z" else T.Ident, word, start))
            continue

        if c == "@" and i + 1 < n and _is_alpha(src[i + 1]):
            i += 1
            start = i
            while i < n and _is_word(src[i]):
                i += 1
            tokens.append(Token(T.BuiltinCall, src[start:i]))
            continue

        i += 1  # any other character is skipped

    tokens.append(Token(T.EOF, start=n))
    return tokens
