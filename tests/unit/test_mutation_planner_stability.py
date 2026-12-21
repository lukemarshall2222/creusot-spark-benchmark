from __future__ import annotations

from decimal import Decimal

import pytest

from scbench.core import (
    AttemptResult,
    ExperimentalCondition,
    GoalOutcome,
    MutationKind,
    ProofCacheState,
    PropertyLevel,
    TaskOutcome,
    Tool,
)
from scbench.metrics import (
    MutationGoalObservation,
    MutationRunObservation,
    SeedAttemptObservation,
    derive_seed_time_spreads,
    derive_stability_metrics,
)
from scbench.mutation import (
    BaseMutationSnapshot,
    MutationDisposition,
    MutationPlanningRefused,
    RequestedMutationIdentity,
    check_mutation_request,
    plan_mutations,
)
from tests.run_helpers import run_configuration


def identities():
    config = run_configuration()
    return {item.name: item for item in config.solvers.shared_solver_set.value}


def snapshots():
    config = run_configuration()
    settings = config.task_settings["task"].entries[1].settings  # Creusot controlled
    base = BaseMutationSnapshot(
        base_run_id="base-1", task_outcome=TaskOutcome.FULLY_VERIFIED,
        proof_cache_state=ProofCacheState.NOT_AVAILABLE,
        condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        tool=Tool.CREUSOT, tool_version="1.0", why3_version="why3-1",
        prover_settings=settings, solver_identities=identities(),
    )
    requested = RequestedMutationIdentity(
        condition=base.condition, property_level=base.property_level,
        tool=base.tool, tool_version=base.tool_version, why3_version=base.why3_version,
        prover_settings=base.prover_settings, solver_identities=base.solver_identities,
    )
    return base, requested


def test_planner_refuses_ineligible_non_cold_and_identity_differences() -> None:
    base, requested = snapshots()
    bad = base.model_copy(
        update={
            "task_outcome": TaskOutcome.PARTIALLY_VERIFIED,
            "exclusion_reason_codes": ("tests-failed",),
            "proof_cache_state": ProofCacheState.AVAILABLE,
        }
    )
    requested = requested.model_copy(update={"why3_version": "why3-2"})
    result = check_mutation_request(
        bad, requested, kind=MutationKind.SOLVER_SYMBOL_RENAMING
    )
    assert not result.accepted
    assert {failure.field for failure in result.failures} >= {
        "task_outcome", "headline_eligible", "proof_cache_state", "why3_version"
    }


def test_planner_creates_exact_configured_counts_including_later_invalid_slots() -> None:
    base, requested = snapshots()
    counts = {
        MutationKind.SOLVER_SYMBOL_RENAMING: 3,
        MutationKind.SOLVER_SEED_CHANGE: 2,
        MutationKind.SOURCE_DECLARATION_REORDERING: 1,
    }
    versions = {kind: "mutation-v1" for kind in counts}
    first = plan_mutations(
        base, requested, configured_counts=counts,
        generator_versions=versions, seed_namespace="study-seed",
    )
    second = plan_mutations(
        base, requested, configured_counts=counts,
        generator_versions=versions, seed_namespace="study-seed",
    )
    assert first == second
    assert len(first.entries) == 6
    assert sum(item.kind == MutationKind.SOLVER_SYMBOL_RENAMING for item in first.entries) == 3
    assert first.configured_counts[MutationKind.SOLVER_SEED_CHANGE] == 2
    assert MutationKind.CONTROL not in first.configured_counts


def run_observation(
    identifier: str,
    *,
    disposition=MutationDisposition.VALID,
    exclusions=(),
    query=False,
    comparable=True,
    outcome=GoalOutcome.PROVED,
):
    return MutationRunObservation(
        mutation_id=identifier,
        kind=MutationKind.SOLVER_SYMBOL_RENAMING,
        disposition=disposition,
        task_outcome=TaskOutcome.FULLY_VERIFIED if outcome == GoalOutcome.PROVED else TaskOutcome.PARTIALLY_VERIFIED,
        exclusion_reason_codes=exclusions,
        query_level=query,
        goals=(
            MutationGoalObservation(
                base_goal_id="g1", solver="z3", mutation_goal_id="m1",
                outcome=outcome, comparable=comparable, match_method="direct-reference",
            ),
        ),
    )


def test_stability_excludes_invalid_not_applicable_flagged_and_noncomparable() -> None:
    runs = (
        run_observation("proved", query=True),
        run_observation("failed", query=True, outcome=GoalOutcome.UNPROVED),
        run_observation("noncomp", query=True, comparable=False),
        run_observation("invalid", disposition=MutationDisposition.INVALID),
        run_observation("na", disposition=MutationDisposition.NOT_APPLICABLE),
        run_observation("flagged", exclusions=("collection-failed",)),
    )
    metrics = derive_stability_metrics(
        MutationKind.SOLVER_SYMBOL_RENAMING, runs, base_proved_goal_ids=("g1", "missing")
    )
    assert metrics.stability_rate.numerator == 1
    assert metrics.stability_rate.denominator == 2
    assert metrics.stability_rate.value.value == Decimal("0.5")
    assert metrics.counts.invalid == 1
    assert metrics.counts.not_applicable == 1
    assert metrics.counts.not_comparable == 1
    assert metrics.counts.excluded_by_reason == {"collection-failed": 1}
    assert metrics.per_goal[0].proved_fraction.denominator == 2
    assert metrics.per_goal[1].proved_fraction.value.state == "unavailable"
    assert metrics.per_goal[1].unmatched_base_count == 3


def test_seed_spread_boundaries_and_unproved_counts() -> None:
    attempts = (
        SeedAttemptObservation(mutation_id="1", root_goal_id="g", solver="z3", result=AttemptResult.PROVED, solver_time_ms=10),
        SeedAttemptObservation(mutation_id="2", root_goal_id="g", solver="z3", result=AttemptResult.PROVED, solver_time_ms=30),
        SeedAttemptObservation(mutation_id="3", root_goal_id="g", solver="z3", result=AttemptResult.TIMEOUT),
        SeedAttemptObservation(mutation_id="4", root_goal_id="single", solver="z3", result=AttemptResult.PROVED, solver_time_ms=5),
    )
    spreads = {item.root_goal_id: item for item in derive_seed_time_spreads(attempts)}
    spread = spreads["g"]
    assert spread.minimum_ms.value == Decimal(10)
    assert spread.maximum_ms.value == Decimal(30)
    assert spread.median_ms.value == Decimal(20)
    assert spread.interquartile_range_ms.value == Decimal(10)
    assert spread.unproved_count == 1
    assert spreads["single"].sample_count == 1
    assert spreads["single"].minimum_ms.state == "unavailable"
