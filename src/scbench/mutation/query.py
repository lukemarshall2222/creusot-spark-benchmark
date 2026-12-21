"""Parsed, deterministic solver-query mutations.

All rewrites operate on the SMT-LIB S-expression tree.  This module never uses
textual search/replace for symbols or assertions.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Iterable

from pydantic import Field, model_validator

from scbench.collect.smtlib import Atom, SExpression, SmtLibParseError, head, parse_smtlib2
from scbench.core import Hash, MutationDisposition, MutationKind, StrictModel


class QueryMutationResult(StrictModel):
    kind: MutationKind
    disposition: MutationDisposition
    reason: str | None = None
    content: bytes | None = None
    content_hash: Hash | None = None
    seed_values: dict[str, int] = Field(default_factory=dict)
    alternative_solver: str | None = None
    alternative_solver_version: str | None = None
    alternative_solver_hash: Hash | None = None
    invocation_template: tuple[str, ...] = ()
    generator_version: str

    @model_validator(mode="after")
    def disposition_fields(self) -> "QueryMutationResult":
        if self.disposition == MutationDisposition.VALID:
            if self.reason is not None:
                raise ValueError("valid mutation cannot have an invalidity reason")
            if self.kind not in {
                MutationKind.SOLVER_SEED_CHANGE,
                MutationKind.SOLVER_VERSION_CHANGE,
            } and (self.content is None or self.content_hash is None):
                raise ValueError("valid query rewrite requires content and hash")
        elif not self.reason:
            raise ValueError("invalid/not-applicable mutation requires a reason")
        return self


# SMT-LIB commands, theory operators and lexical constants are never renamed.
_RESERVED = frozenset(
    {
        "assert", "check-sat", "check-sat-assuming", "declare-const", "declare-fun",
        "declare-sort", "define-fun", "define-fun-rec", "define-funs-rec", "define-sort",
        "echo", "exit", "get-assertions", "get-assignment", "get-info", "get-model",
        "get-option", "get-proof", "get-unsat-assumptions", "get-unsat-core", "get-value",
        "pop", "push", "reset", "reset-assertions", "set-info", "set-logic", "set-option",
        "forall", "exists", "let", "match", "par", "as", "!", "_", "true", "false",
        "and", "or", "not", "xor", "=>", "ite", "=", "distinct", "+", "-", "*", "/",
        "div", "mod", "abs", "<", "<=", ">", ">=", "to_real", "to_int", "is_int",
        "select", "store", "const", "Array", "Bool", "Int", "Real", "String", "Float16",
        "Float32", "Float64", "Float128", "RNE", "RNA", "RTP", "RTN", "RTZ",
    }
)
_DECLARATIONS = frozenset(
    {"declare-const", "declare-fun", "declare-sort", "define-fun", "define-fun-rec", "define-sort"}
)
_BINDERS = frozenset({"forall", "exists", "let", "par"})


def deterministic_seed(
    base_run_id: str,
    kind: MutationKind,
    seed: int,
    generator_version: str,
) -> int:
    """Derive the PRNG seed from the complete required deterministic tuple."""

    payload = f"{base_run_id}\0{kind.value}\0{seed}\0{generator_version}".encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:16], "big")


def _digest(content: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(content).hexdigest())


def _serialize(expression: SExpression) -> str:
    if isinstance(expression, Atom):
        return expression.text
    return "(" + " ".join(_serialize(item) for item in expression) + ")"


def serialize_smtlib2(expressions: Iterable[SExpression]) -> bytes:
    return ("\n".join(_serialize(item) for item in expressions) + "\n").encode("utf-8")


def _symbol_declarations(expressions: tuple[SExpression, ...]) -> tuple[str, ...]:
    values: list[str] = []
    for expression in expressions:
        command = head(expression)
        if command not in _DECLARATIONS or not isinstance(expression, tuple) or len(expression) < 2:
            continue
        symbol = expression[1]
        if (
            isinstance(symbol, Atom)
            and symbol.kind == "symbol"
            and symbol.text not in _RESERVED
            and not symbol.text.startswith(":")
            and not symbol.text.startswith("#")
            and not symbol.text[0].isdigit()
        ):
            values.append(symbol.text)
    return tuple(dict.fromkeys(values))


def _binder_names(expression: SExpression) -> frozenset[str]:
    if not isinstance(expression, tuple):
        return frozenset()
    names: set[str] = set()
    for binding in expression:
        if (
            isinstance(binding, tuple)
            and binding
            and isinstance(binding[0], Atom)
            and binding[0].kind == "symbol"
        ):
            names.add(binding[0].text)
    return frozenset(names)


def _rename_expression(
    expression: SExpression,
    mapping: dict[str, str],
    bound: frozenset[str] = frozenset(),
) -> SExpression:
    if isinstance(expression, Atom):
        if expression.kind == "symbol" and expression.text not in bound and expression.text in mapping:
            return Atom(mapping[expression.text], expression.kind)
        return expression
    command = head(expression)
    if command in {"forall", "exists", "par"} and len(expression) >= 3:
        bindings = expression[1]
        local = _binder_names(bindings)
        # Binder declarations are local names and must not be rewritten as globals.
        rewritten_bindings = bindings
        body = tuple(_rename_expression(item, mapping, bound | local) for item in expression[2:])
        return (expression[0], rewritten_bindings, *body)
    if command == "let" and len(expression) >= 3:
        bindings = expression[1]
        local = _binder_names(bindings)
        rewritten_bindings: SExpression = bindings
        if isinstance(bindings, tuple):
            rewritten_bindings = tuple(
                (binding[0], _rename_expression(binding[1], mapping, bound))
                if isinstance(binding, tuple) and len(binding) == 2
                else binding
                for binding in bindings
            )
        body = tuple(_rename_expression(item, mapping, bound | local) for item in expression[2:])
        return (expression[0], rewritten_bindings, *body)
    if command in {"define-fun", "define-fun-rec"} and len(expression) >= 5:
        name = expression[1]
        renamed_name = _rename_expression(name, mapping, bound)
        parameters = expression[2]
        local = _binder_names(parameters)
        return (
            expression[0],
            renamed_name,
            parameters,
            _rename_expression(expression[3], mapping, bound),
            *(_rename_expression(item, mapping, bound | local) for item in expression[4:]),
        )
    return tuple(_rename_expression(item, mapping, bound) for item in expression)


def rename_symbols(
    source: bytes,
    *,
    base_run_id: str,
    seed: int,
    generator_version: str,
    protected_symbols: frozenset[str] = frozenset(),
) -> QueryMutationResult:
    try:
        expressions = parse_smtlib2(source.decode("utf-8"))
    except (UnicodeDecodeError, SmtLibParseError) as error:
        return QueryMutationResult(
            kind=MutationKind.SOLVER_SYMBOL_RENAMING,
            disposition=MutationDisposition.NOT_APPLICABLE,
            reason=f"unsupported-or-unparseable-smtlib:{error}",
            generator_version=generator_version,
        )
    eligible = [
        name for name in _symbol_declarations(expressions)
        if name not in protected_symbols and name not in _RESERVED
    ]
    generator = random.Random(
        deterministic_seed(base_run_id, MutationKind.SOLVER_SYMBOL_RENAMING, seed, generator_version)
    )
    generator.shuffle(eligible)
    occupied = {atom.text for expression in expressions for atom in _atoms(expression)}
    mapping: dict[str, str] = {}
    for index, name in enumerate(eligible):
        nonce = generator.getrandbits(64)
        replacement = f"scbench_mut_{index}_{nonce:016x}"
        while replacement in occupied or replacement in protected_symbols:
            nonce = generator.getrandbits(64)
            replacement = f"scbench_mut_{index}_{nonce:016x}"
        mapping[name] = replacement
        occupied.add(replacement)
    rewritten = tuple(_rename_expression(item, mapping) for item in expressions)
    content = serialize_smtlib2(rewritten)
    try:
        parse_smtlib2(content.decode("utf-8"))
    except SmtLibParseError as error:  # defensive: serializer output must parse
        raise AssertionError("SMT-LIB serializer emitted invalid syntax") from error
    if not mapping or content == source:
        return QueryMutationResult(
            kind=MutationKind.SOLVER_SYMBOL_RENAMING,
            disposition=MutationDisposition.INVALID,
            reason="no-op",
            content=content,
            content_hash=_digest(content),
            generator_version=generator_version,
        )
    return QueryMutationResult(
        kind=MutationKind.SOLVER_SYMBOL_RENAMING,
        disposition=MutationDisposition.VALID,
        content=content,
        content_hash=_digest(content),
        generator_version=generator_version,
    )


def _atoms(expression: SExpression) -> tuple[Atom, ...]:
    if isinstance(expression, Atom):
        return (expression,)
    return tuple(atom for child in expression for atom in _atoms(child))


def shuffle_assertions(
    source: bytes,
    *,
    base_run_id: str,
    seed: int,
    generator_version: str,
) -> QueryMutationResult:
    """Shuffle only contiguous assertion blocks, preserving every stateful command."""

    try:
        expressions = list(parse_smtlib2(source.decode("utf-8")))
    except (UnicodeDecodeError, SmtLibParseError) as error:
        return QueryMutationResult(
            kind=MutationKind.SOLVER_ASSERTION_SHUFFLING,
            disposition=MutationDisposition.NOT_APPLICABLE,
            reason=f"unsupported-or-unparseable-smtlib:{error}",
            generator_version=generator_version,
        )
    generator = random.Random(
        deterministic_seed(base_run_id, MutationKind.SOLVER_ASSERTION_SHUFFLING, seed, generator_version)
    )
    changed = False
    index = 0
    while index < len(expressions):
        if head(expressions[index]) != "assert":
            index += 1
            continue
        end = index + 1
        while end < len(expressions) and head(expressions[end]) == "assert":
            end += 1
        original = expressions[index:end]
        shuffled = list(original)
        generator.shuffle(shuffled)
        if shuffled == original and len(shuffled) > 1:
            # A deterministic rotation avoids classifying an unlucky identity
            # permutation as no-op while retaining a seed-derived first shuffle.
            shuffled = shuffled[1:] + shuffled[:1]
        changed = changed or shuffled != original
        expressions[index:end] = shuffled
        index = end
    content = serialize_smtlib2(expressions)
    parse_smtlib2(content.decode("utf-8"))
    if not changed or content == source:
        return QueryMutationResult(
            kind=MutationKind.SOLVER_ASSERTION_SHUFFLING,
            disposition=MutationDisposition.INVALID,
            reason="no-op",
            content=content,
            content_hash=_digest(content),
            generator_version=generator_version,
        )
    return QueryMutationResult(
        kind=MutationKind.SOLVER_ASSERTION_SHUFFLING,
        disposition=MutationDisposition.VALID,
        content=content,
        content_hash=_digest(content),
        generator_version=generator_version,
    )


def solver_reseed(
    *,
    solver: str,
    accepts_seed: bool,
    base_run_id: str,
    seed: int,
    generator_version: str,
    seed_option_template: tuple[str, ...],
) -> QueryMutationResult:
    if not accepts_seed:
        return QueryMutationResult(
            kind=MutationKind.SOLVER_SEED_CHANGE,
            disposition=MutationDisposition.NOT_APPLICABLE,
            reason="solver-does-not-accept-random-seed",
            generator_version=generator_version,
        )
    value = deterministic_seed(
        base_run_id, MutationKind.SOLVER_SEED_CHANGE, seed, generator_version
    ) % (2**31 - 1)
    if value == 0:
        value = 1
    return QueryMutationResult(
        kind=MutationKind.SOLVER_SEED_CHANGE,
        disposition=MutationDisposition.VALID,
        seed_values={solver: value},
        invocation_template=tuple(argument.replace("{seed}", str(value)) for argument in seed_option_template),
        generator_version=generator_version,
    )


def solver_version_change(
    *,
    solver: str,
    version: str,
    binary_hash: Hash,
    invocation_template: tuple[str, ...],
    generator_version: str,
) -> QueryMutationResult:
    return QueryMutationResult(
        kind=MutationKind.SOLVER_VERSION_CHANGE,
        disposition=MutationDisposition.VALID,
        alternative_solver=solver,
        alternative_solver_version=version,
        alternative_solver_hash=binary_hash,
        invocation_template=invocation_template,
        generator_version=generator_version,
    )
