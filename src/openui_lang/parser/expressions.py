"""Pratt precedence expression parser for OpenUI Lang. Port of lang-core src/parser/expressions.ts."""

from __future__ import annotations

from .._js import number_to_string
from .ast import ASTNode
from .builtins import is_builtin
from .tokens import T, Token

# Precedence levels (spec section 1.5).
PREC_TERNARY = 1
PREC_OR = 2
PREC_AND = 3
PREC_EQ = 4
PREC_CMP = 5
PREC_ADD = 6
PREC_MUL = 7
PREC_UNARY = 8
PREC_MEMBER = 9

_INFIX_PREC = {
    T.Question: PREC_TERNARY,
    T.Or: PREC_OR,
    T.And: PREC_AND,
    T.EqEq: PREC_EQ,
    T.NotEq: PREC_EQ,
    T.Greater: PREC_CMP,
    T.Less: PREC_CMP,
    T.GreaterEq: PREC_CMP,
    T.LessEq: PREC_CMP,
    T.Plus: PREC_ADD,
    T.Minus: PREC_ADD,
    T.Star: PREC_MUL,
    T.Slash: PREC_MUL,
    T.Percent: PREC_MUL,
    T.Dot: PREC_MEMBER,
    T.LBrack: PREC_MEMBER,
}

_BIN_OPS = {
    T.Plus: "+",
    T.Minus: "-",
    T.Star: "*",
    T.Slash: "/",
    T.Percent: "%",
    T.EqEq: "==",
    T.NotEq: "!=",
    T.Greater: ">",
    T.Less: "<",
    T.GreaterEq: ">=",
    T.LessEq: "<=",
    T.And: "&&",
    T.Or: "||",
}

_BIN_PREC = {
    "+": PREC_ADD,
    "-": PREC_ADD,
    "*": PREC_MUL,
    "/": PREC_MUL,
    "%": PREC_MUL,
    "==": PREC_EQ,
    "!=": PREC_EQ,
    ">": PREC_CMP,
    "<": PREC_CMP,
    ">=": PREC_CMP,
    "<=": PREC_CMP,
    "&&": PREC_AND,
    "||": PREC_OR,
}


def _key_text(tok: Token) -> str:
    """Object keys and member fields: names, strings and numbers read as string keys."""
    if tok.t in (T.Ident, T.Type, T.Str):
        return str(tok.v)
    if tok.t == T.Num:
        assert isinstance(tok.v, (int, float))
        return number_to_string(tok.v)
    if tok.t == T.StateVar:
        return str(tok.v)[1:]
    return "?"


def parse_expression(tokens: list[Token]) -> ASTNode:
    """Parse a token array into an AST node (Pratt / top-down operator precedence)."""
    pos = 0
    n = len(tokens)

    def cur() -> Token:
        return tokens[pos] if pos < n else Token(T.EOF)

    def adv() -> Token:
        nonlocal pos
        tok = cur()
        pos += 1
        return tok

    def eat(kind: T) -> None:
        nonlocal pos
        if cur().t == kind:
            pos += 1

    def peek_next() -> T:
        return tokens[pos + 1].t if pos + 1 < n else T.EOF

    def parse_expr(min_prec: int = 0) -> ASTNode:
        left = parse_prefix()
        while _INFIX_PREC.get(cur().t, 0) > min_prec:
            left = parse_infix(left)
        return left

    def parse_prefix() -> ASTNode:
        nonlocal pos
        tok = cur()

        if tok.t == T.Str:
            adv()
            return {"k": "Str", "v": tok.v}
        if tok.t == T.Num:
            adv()
            return {"k": "Num", "v": tok.v}
        if tok.t == T.True_:
            adv()
            return {"k": "Bool", "v": True}
        if tok.t == T.False_:
            adv()
            return {"k": "Bool", "v": False}
        if tok.t == T.Null:
            adv()
            return {"k": "Null"}
        if tok.t == T.LBrack:
            return parse_arr()
        if tok.t == T.LBrace:
            return parse_obj()

        if tok.t == T.StateVar:
            name = str(tok.v)
            adv()
            if cur().t == T.Equals:
                adv()
                return {"k": "Assign", "target": name, "value": parse_expr(0)}
            return {"k": "StateRef", "n": name}

        if tok.t == T.Type:
            name = str(tok.v)
            # Builtins need the @ prefix — only Action is exempt.
            if peek_next() == T.LParen and (not is_builtin(name) or name == "Action"):
                return parse_comp()
            adv()
            return {"k": "Ref", "n": name}

        if tok.t == T.BuiltinCall:
            if peek_next() == T.LParen:
                call = parse_comp()
                if not is_builtin(str(call["name"])):
                    call["fn"] = True
                return call
            adv()
            return {"k": "Ref", "n": str(tok.v)}

        if tok.t == T.Ident:
            adv()
            return {"k": "Ref", "n": str(tok.v)}

        if tok.t == T.Not:
            adv()
            return {"k": "UnaryOp", "op": "!", "operand": parse_expr(PREC_UNARY)}
        if tok.t == T.Minus:
            adv()
            return {"k": "UnaryOp", "op": "-", "operand": parse_expr(PREC_UNARY)}

        if tok.t == T.LParen:
            adv()
            inner = parse_expr(0)
            eat(T.RParen)
            return inner

        adv()
        return {"k": "Null"}

    def parse_infix(left: ASTNode) -> ASTNode:
        tok = cur()
        op = _BIN_OPS.get(tok.t)
        if op is not None:
            adv()
            return {"k": "BinOp", "op": op, "left": left, "right": parse_expr(_BIN_PREC[op])}

        if tok.t == T.Question:
            adv()
            then = parse_expr(0)
            eat(T.Colon)
            return {"k": "Ternary", "cond": left, "then": then, "else": parse_expr(0)}

        if tok.t == T.Dot:
            adv()
            field_tok = cur()
            field = _key_text(field_tok)
            adv()
            return {"k": "Member", "obj": left, "field": field}

        if tok.t == T.LBrack:
            adv()
            index = parse_expr(0)
            eat(T.RBrack)
            return {"k": "Index", "obj": left, "index": index}

        return left

    def parse_comp() -> ASTNode:
        name = str(cur().v)
        adv()
        eat(T.LParen)
        args: list[ASTNode] = []
        while cur().t not in (T.RParen, T.EOF):
            args.append(parse_expr(0))
            if cur().t == T.Comma:
                adv()
        eat(T.RParen)
        return {"k": "Comp", "name": name, "args": args}

    def parse_arr() -> ASTNode:
        adv()
        els: list[ASTNode] = []
        while cur().t not in (T.RBrack, T.EOF):
            els.append(parse_expr(0))
            if cur().t == T.Comma:
                adv()
        eat(T.RBrack)
        return {"k": "Arr", "els": els}

    def parse_obj() -> ASTNode:
        adv()
        entries: list[list[object]] = []
        while cur().t not in (T.RBrace, T.EOF):
            key = _key_text(cur())
            adv()
            eat(T.Colon)
            entries.append([key, parse_expr(0)])
            if cur().t == T.Comma:
                adv()
        eat(T.RBrace)
        return {"k": "Obj", "entries": entries}

    return parse_expr(0)
