"""Statement splitter for OpenUI Lang. Port of lang-core src/parser/statements.ts."""

from __future__ import annotations

from dataclasses import dataclass

from .tokens import T, Token


@dataclass(slots=True)
class RawStmt:
    id: str
    # Token type of the LHS identifier — used to classify statement kind.
    id_token_type: T
    tokens: list[Token]
    # Source offsets: start at the identifier, end at the newline (or input end) closing it.
    start: int | None = None
    end: int | None = None


def auto_close(input_text: str) -> tuple[str, bool]:
    """Close unclosed strings and brackets so partial/streaming input parses. Returns (text, was_incomplete)."""
    stack: list[str] = []
    in_str: str | None = None
    esc = False

    for c in input_text:
        if esc:
            esc = False
            continue
        if c == "\\" and in_str:
            esc = True
            continue
        if in_str:
            if c == in_str:
                in_str = None
            continue
        if c in "\"'":
            in_str = c
            continue
        if c in "([{":
            stack.append(c)
        elif c == ")" and stack and stack[-1] == "(":
            stack.pop()
        elif c == "]" and stack and stack[-1] == "[":
            stack.pop()
        elif c == "}" and stack and stack[-1] == "{":
            stack.pop()

    was_incomplete = in_str is not None or bool(stack)
    if not was_incomplete:
        return input_text, False

    out = input_text
    if in_str:
        if esc:
            out += "\\"
        out += in_str
    for opener in reversed(stack):
        out += {"(": ")", "[": "]", "{": "}"}[opener]
    return out, True


def split(tokens: list[Token]) -> list[RawStmt]:
    """Split the token stream into `identifier = expression` statements at depth-0 newlines.

    Accepts Ident, Type and StateVar as identifiers; invalid lines are silently skipped.
    """
    stmts: list[RawStmt] = []
    pos = 0
    n = len(tokens)

    while pos < n:
        while pos < n and tokens[pos].t == T.Newline:
            pos += 1
        if pos >= n or tokens[pos].t == T.EOF:
            break

        tok = tokens[pos]
        if tok.t not in (T.Ident, T.Type, T.StateVar):
            while pos < n and tokens[pos].t not in (T.Newline, T.EOF):
                pos += 1
            continue
        stmt_id = tok.v
        assert isinstance(stmt_id, str)
        id_token_type = tok.t
        pos += 1

        if pos >= n or tokens[pos].t != T.Equals:
            while pos < n and tokens[pos].t not in (T.Newline, T.EOF):
                pos += 1
            continue
        pos += 1

        # Collect expression tokens until a depth-0 newline or EOF. Ternary depth keeps a
        # multiline ternary (condition on one line, ? ... : on the next) in one statement.
        expr: list[Token] = []
        depth = 0
        ternary_depth = 0
        while pos < n and tokens[pos].t != T.EOF:
            tt = tokens[pos].t
            if tt == T.Newline and depth <= 0 and ternary_depth <= 0:
                peek = pos + 1
                while peek < n and tokens[peek].t == T.Newline:
                    peek += 1
                next_t = tokens[peek].t if peek < n else T.EOF
                if next_t == T.Question or (next_t == T.Colon and ternary_depth > 0):
                    pos += 1
                    continue
                break
            if tt == T.Newline:
                pos += 1
                continue
            if tt in (T.LParen, T.LBrack, T.LBrace):
                depth += 1
            elif tt in (T.RParen, T.RBrack, T.RBrace) and depth > 0:
                depth -= 1
            elif tt == T.Question and depth == 0:
                ternary_depth += 1
            elif tt == T.Colon and depth == 0 and ternary_depth > 0:
                ternary_depth -= 1
            expr.append(tokens[pos])
            pos += 1

        if expr:
            stmts.append(
                RawStmt(
                    id=stmt_id,
                    id_token_type=id_token_type,
                    tokens=expr,
                    start=tok.start,
                    end=tokens[pos].start if pos < n else None,
                )
            )

    return stmts
