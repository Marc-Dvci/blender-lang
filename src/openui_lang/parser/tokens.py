"""Token types for OpenUI Lang. Port of lang-core src/parser/tokens.ts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class T(IntEnum):
    """Token type discriminant (values as the TS const enum)."""

    Newline = 0
    LParen = 1
    RParen = 2
    LBrack = 3
    RBrack = 4
    LBrace = 5
    RBrace = 6
    Comma = 7
    Colon = 8
    Equals = 9
    True_ = 10
    False_ = 11
    Null = 12
    EOF = 13
    Str = 14
    Num = 15
    Ident = 16
    Type = 17
    StateVar = 18
    Dot = 19
    Plus = 20
    Minus = 21
    Star = 22
    Slash = 23
    Percent = 24
    EqEq = 25
    NotEq = 26
    Greater = 27
    Less = 28
    GreaterEq = 29
    LessEq = 30
    And = 31
    Or = 32
    Not = 33
    Question = 34
    BuiltinCall = 35


@dataclass(slots=True)
class Token:
    t: T
    v: str | float | None = None
    # Source offset, set on tokens that can open or close a statement: identifiers, newlines, EOF.
    start: int | None = None
