from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.core import AttemptResult, GoalOutcome, MutationKind, TaskOutcome
from scbench.metrics import (
    MutationGoalObservation,
    MutationRunObservation,
    SeedAttemptObservation,
    derive_seed_time_spreads,
    derive_stability_metrics,
)
from scbench.mutation import MutationDisposition


@st.composite
def mutation_populations(draw):
    size = draw(st.integers(min_value=0, max_value=25))
    values = []
    for index in range(size):
        disposition = draw(st.sampled_from(tuple(MutationDisposition)))
        flagged = draw(st.booleans())
        comparable = draw(st.booleans())
        proved = draw(st.booleans())
        values.append(
            MutationRunObservation(
                mutation_id=str(index),
                kind=MutationKind.SOLVER_SYMBOL_RENAMING,
                disposition=disposition,
                task_outcome=TaskOutcome.FULLY_VERIFIED if proved else TaskOutcome.PARTIALLY_VERIFIED,
                exclusion_reason_codes=("collection-failed",) if flagged else (),
                query_level=True,
                goals=(MutationGoalObservation(
                    base_goal_id="g", solver="z3",
                    mutation_goal_id="m" if comparable else None,
                    outcome=GoalOutcome.PROVED if proved else GoalOutcome.UNPROVED,
                    comparable=comparable,
                ),),
            )
        )
    return tuple(values)


# Feature: spark-creusot-controlled-benchmark, Property 37: Stability metrics are bounded and handle missing denominators
@given(runs=mutation_populations(), times=st.lists(st.integers(min_value=0, max_value=10000), max_size=12))
def test_property_37_stability_metrics_are_bounded_and_handle_missing_denominators(
    runs, times
) -> None:
    """Property 37: Stability metrics are bounded and handle missing denominators.

    **Validates: Requirements 40.2, 40.3, 40.4, 40.6, 40.7, 40.8**
    """

    metrics = derive_stability_metrics(
        MutationKind.SOLVER_SYMBOL_RENAMING, runs, base_proved_goal_ids=("g", "absent")
    )
    for fraction in (
        metrics.stability_rate,
        *(item.proved_fraction for item in metrics.per_goal),
    ):
        if fraction.denominator == 0:
            assert fraction.value.state == "unavailable"
        else:
            assert fraction.value.state == "value"
            assert 0 <= fraction.value.value <= 1
    assert metrics.per_goal[1].unmatched_base_count == sum(
        run.disposition == MutationDisposition.VALID and not run.exclusion_reason_codes
        for run in runs
    )

    attempts = tuple(
        SeedAttemptObservation(
            mutation_id=str(index), root_goal_id="g", solver="z3",
            result=AttemptResult.PROVED, solver_time_ms=value,
        )
        for index, value in enumerate(times)
    )
    spreads = derive_seed_time_spreads(attempts)
    if times:
        spread = spreads[0]
        if len(times) < 2:
            assert spread.minimum_ms.state == "unavailable"
            assert spread.coefficient_of_variation.state == "unavailable"
        else:
            assert spread.minimum_ms.state == "value"
            assert spread.interquartile_range_ms.value >= 0
