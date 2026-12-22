from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.common import fake_hash
from scbench.core import MutationKind, Unavailable
from scbench.mutation import (
    MutationDisposition,
    SourceValidation,
    generate_source_mutation,
    rename_symbols,
    shuffle_assertions,
    solver_reseed,
)


# Feature: spark-creusot-controlled-benchmark, Property 36: Mutation regeneration is deterministic and nontrivial
@given(seed=st.integers(min_value=0, max_value=2**32 - 1))
def test_property_36_mutation_regeneration_is_deterministic_and_nontrivial(seed: int) -> None:
    """Property 36: Mutation regeneration is deterministic and nontrivial.

    **Validates: Requirements 39.2, 39.3, 39.4, 39.8, 39.10, 39.12, 48.8, 48.9**
    """

    query = b"""(declare-const x Int)
(assert (= x 0))
(assert (= x 1))
(assert (= x 2))
(check-sat)
"""
    for mutate in (rename_symbols, shuffle_assertions):
        first = mutate(
            query, base_run_id="base-run", seed=seed, generator_version="query-v1"
        )
        second = mutate(
            query, base_run_id="base-run", seed=seed, generator_version="query-v1"
        )
        assert first == second
        assert first.disposition == MutationDisposition.VALID
        assert first.content != query
        assert first.content_hash is not None

    reseed_a = solver_reseed(
        solver="z3", accepts_seed=True, base_run_id="base-run", seed=seed,
        generator_version="query-v1", seed_option_template=("seed={seed}",),
    )
    reseed_b = solver_reseed(
        solver="z3", accepts_seed=True, base_run_id="base-run", seed=seed,
        generator_version="query-v1", seed_option_template=("seed={seed}",),
    )
    assert reseed_a == reseed_b

    source = {"source.toy": "contract demo uses helper: true\nlemma helper: true\n"}
    source_kwargs = dict(
        adapter=FakeToolAdapter(), source_tree=source,
        kind=MutationKind.SOURCE_IDENTIFIER_RENAMING, seed=seed,
        base_commit="a" * 40,
        base_specification_hash=Unavailable.with_value(fake_hash("base-spec")),
        specification_hash=lambda files: Unavailable.with_value(fake_hash(files["source.toy"])),
        validate=lambda files: SourceValidation(compiled=True),
    )
    source_a = generate_source_mutation(**source_kwargs)
    source_b = generate_source_mutation(**source_kwargs)
    assert source_a == source_b
    assert source_a.disposition == MutationDisposition.VALID
    assert source_a.source_tree_hash != source_a.base_source_tree_hash
    assert source_a.source_map
