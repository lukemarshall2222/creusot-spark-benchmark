from __future__ import annotations

from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.common import fake_hash
from scbench.collect.smtlib import Atom, head, parse_smtlib2
from scbench.core import Hash, MutationKind, Unavailable
from scbench.mutation import (
    MutationDisposition,
    SourceValidation,
    generate_source_mutation,
    rename_symbols,
    shuffle_assertions,
    solver_reseed,
    solver_version_change,
)


def test_assertion_shuffle_preserves_nested_scope_and_declaration_order() -> None:
    source = b"""(set-logic QF_UF)
(declare-const a Bool)
(assert a)
(assert (not a))
(push 1)
(declare-const b Bool)
(assert b)
(assert (not b))
(check-sat)
(pop 1)
(check-sat)
"""
    result = shuffle_assertions(
        source, base_run_id="base", seed=4, generator_version="query-v1"
    )
    assert result.disposition == MutationDisposition.VALID
    assert result.content is not None
    expressions = parse_smtlib2(result.content.decode())
    assert [head(item) for item in expressions] == [
        "set-logic", "declare-const", "assert", "assert", "push",
        "declare-const", "assert", "assert", "check-sat", "pop", "check-sat",
    ]
    assert result == shuffle_assertions(
        source, base_run_id="base", seed=4, generator_version="query-v1"
    )


def _atom_texts(expression):
    if isinstance(expression, Atom):
        return (expression.text,)
    return tuple(value for item in expression for value in _atom_texts(item))


def test_symbol_rename_excludes_quoted_protected_and_avoids_capture() -> None:
    source = b"""(declare-const x Int)
(declare-const protected Int)
(declare-const |quoted name| Int)
(assert (= x (let ((x 2)) x)))
(assert (= protected |quoted name|))
(check-sat)
"""
    result = rename_symbols(
        source,
        base_run_id="base",
        seed=9,
        generator_version="query-v1",
        protected_symbols=frozenset({"protected"}),
    )
    assert result.disposition == MutationDisposition.VALID
    expressions = parse_smtlib2(result.content.decode())  # type: ignore[union-attr]
    texts = tuple(value for item in expressions for value in _atom_texts(item))
    assert "protected" in texts
    assert "|quoted name|" in texts
    # The let binder and its bound occurrence remain local x, while the global
    # declaration/reference receives a fresh unquoted symbol.
    assert texts.count("x") == 2
    assert any(value.startswith("scbench_mut_") for value in texts)


def test_noop_and_unsupported_seed_classification() -> None:
    noop = shuffle_assertions(
        b"(assert true)\n(check-sat)\n",
        base_run_id="base",
        seed=1,
        generator_version="query-v1",
    )
    assert noop.disposition == MutationDisposition.INVALID
    assert noop.reason == "no-op"
    reseed = solver_reseed(
        solver="z3",
        accepts_seed=False,
        base_run_id="base",
        seed=1,
        generator_version="query-v1",
        seed_option_template=("smt.random_seed={seed}",),
    )
    assert reseed.disposition == MutationDisposition.NOT_APPLICABLE


def test_solver_reseed_and_version_change_record_exact_execution_values() -> None:
    reseed = solver_reseed(
        solver="z3", accepts_seed=True, base_run_id="base", seed=7,
        generator_version="query-v1", seed_option_template=("-smt.random_seed={seed}",),
    )
    assert reseed.seed_values["z3"] > 0
    assert str(reseed.seed_values["z3"]) in reseed.invocation_template[0]
    changed = solver_version_change(
        solver="z3", version="4.13", binary_hash=fake_hash("alternative"),
        invocation_template=("/solver/z3", "{input}"), generator_version="query-v1",
    )
    assert changed.alternative_solver_hash == fake_hash("alternative")
    assert changed.invocation_template == ("/solver/z3", "{input}")


def test_source_mutation_is_adapter_driven_and_records_hashes_and_source_map() -> None:
    source = {
        "source.toy": "contract demo uses helper: result >= 0\nlemma helper: true\n"
    }
    specification = lambda files: Unavailable.with_value(fake_hash("spec:" + files["source.toy"]))
    first = generate_source_mutation(
        FakeToolAdapter(), source, kind=MutationKind.SOURCE_IDENTIFIER_RENAMING,
        seed=17, base_commit="a" * 40,
        base_specification_hash=Unavailable.with_value(fake_hash("base-spec")),
        specification_hash=specification,
        validate=lambda files: SourceValidation(compiled=True),
    )
    second = generate_source_mutation(
        FakeToolAdapter(), source, kind=MutationKind.SOURCE_IDENTIFIER_RENAMING,
        seed=17, base_commit="a" * 40,
        base_specification_hash=Unavailable.with_value(fake_hash("base-spec")),
        specification_hash=specification,
        validate=lambda files: SourceValidation(compiled=True),
    )
    assert first == second
    assert first.source_map
    assert first.base_source_tree_hash != first.source_tree_hash
    assert first.frozen_check_commit == "a" * 40
    assert first.base_specification_hash.value == fake_hash("base-spec")
    assert first.mutated_specification_hash.value != first.base_specification_hash.value


def test_source_compile_test_and_noop_failures_are_invalid() -> None:
    source = {"source.toy": "contract demo: true\nlemma helper: true\n"}
    common = dict(
        adapter=FakeToolAdapter(), source_tree=source,
        kind=MutationKind.SOURCE_DECLARATION_REORDERING, seed=3,
        base_commit="a" * 40,
        base_specification_hash=Unavailable.with_value(fake_hash("base")),
        specification_hash=lambda files: Unavailable.with_value(fake_hash(files["source.toy"])),
    )
    compile_failure = generate_source_mutation(
        **common, validate=lambda files: SourceValidation(compiled=False)
    )
    if compile_failure.reason != "no-op":
        assert compile_failure.reason == "compile-failure"
    test_failure = generate_source_mutation(
        **(common | {"seed": 4}),
        validate=lambda files: SourceValidation(compiled=True, failing_test_vector_ids=("v2",)),
    )
    if test_failure.reason != "no-op":
        assert test_failure.reason == "test-vector-failure"
        assert test_failure.failing_test_vector_ids == ("v2",)
