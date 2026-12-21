"""A small, non-regex SMT-LIB 2 S-expression parser and structural counter."""

from __future__ import annotations

from dataclasses import dataclass


class SmtLibParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Atom:
    text: str
    kind: str = "symbol"


SExpression = Atom | tuple["SExpression", ...]


def _tokens(source: str) -> list[Atom]:
    tokens: list[Atom] = []
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        if char.isspace():
            index += 1
            continue
        if char == ";":
            newline = source.find("\n", index + 1)
            index = length if newline < 0 else newline + 1
            continue
        if char in "()":
            tokens.append(Atom(char, "paren"))
            index += 1
            continue
        if char == '"':
            start = index
            index += 1
            while index < length:
                if source[index] == '"':
                    if index + 1 < length and source[index + 1] == '"':
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            else:
                raise SmtLibParseError(f"unterminated string at byte/character {start}")
            tokens.append(Atom(source[start:index], "string"))
            continue
        if char == "|":
            start = index
            index += 1
            escaped = False
            while index < length:
                current = source[index]
                if current == "|" and not escaped:
                    index += 1
                    break
                escaped = current == "\\" and not escaped
                if current != "\\":
                    escaped = False
                index += 1
            else:
                raise SmtLibParseError(f"unterminated quoted symbol at byte/character {start}")
            tokens.append(Atom(source[start:index], "quoted-symbol"))
            continue
        start = index
        while index < length and not source[index].isspace() and source[index] not in "();":
            index += 1
        if start == index:
            raise SmtLibParseError(f"invalid token at byte/character {index}")
        tokens.append(Atom(source[start:index]))
    return tokens


def parse_smtlib2(source: str) -> tuple[SExpression, ...]:
    """Parse a complete SMT-LIB script into top-level S-expressions."""

    tokens = _tokens(source)
    cursor = 0

    def expression() -> SExpression:
        nonlocal cursor
        if cursor >= len(tokens):
            raise SmtLibParseError("unexpected end of input")
        token = tokens[cursor]
        cursor += 1
        if token.kind != "paren":
            return token
        if token.text == ")":
            raise SmtLibParseError("unexpected closing parenthesis")
        children: list[SExpression] = []
        while cursor < len(tokens) and not (
            tokens[cursor].kind == "paren" and tokens[cursor].text == ")"
        ):
            children.append(expression())
        if cursor >= len(tokens):
            raise SmtLibParseError("unterminated list")
        cursor += 1
        return tuple(children)

    values: list[SExpression] = []
    while cursor < len(tokens):
        values.append(expression())
    return tuple(values)


def head(expression: SExpression) -> str | None:
    if not isinstance(expression, tuple) or not expression or not isinstance(expression[0], Atom):
        return None
    return expression[0].text


def count_heads(expressions: tuple[SExpression, ...], names: frozenset[str]) -> int:
    count = 0

    def visit(expression: SExpression) -> None:
        nonlocal count
        if not isinstance(expression, tuple):
            return
        if head(expression) in names:
            count += 1
        for child in expression:
            visit(child)

    for item in expressions:
        visit(item)
    return count
