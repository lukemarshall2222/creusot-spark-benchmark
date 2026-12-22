from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.core import AttemptResult, GoalOutcome, MutationKind, TaskOutcome
from scbench.metrics import MutationGoalObservation, MutationRunObservation, derive_stability_metrics
from scbench.mutation import (
    ControlPairOutcome,
    MutationDisposition,
    apply_control_comparability,
)


# Feature: spark-creusot-controlled-benchmark, Property 48: Query-mutation comparability follows control replay
@given(
    base_proved=st.lists(st.booleans(), min_size=1, max_size=16),
    control_proved=st.lists(st.booleans(), min_size=1, max_size=16),
)
def test_property_48_query_mutation_comparability_follows_control_replay(
    base_proved, control_proved
) -> None:
    """Property 48: Query-mutation comparability follows control replay.

    **Validates: Requirements 39.4, 39.7, 39.10, 40.1, 40.2, 40.3, 40.5, 40.7**
    """

    size = min(len(base_proved), len(control_proved))
    outcomes = tuple(
        ControlPairOutcome(
            root_goal_id=f"g{index}", solver="z3",
            base_attempt_result=AttemptResult.PROVED if base_proved[index] else AttemptResult.UNKNOWN,
            control_attempt_result=AttemptResult.PROVED if control_proved[index] else AttemptResult.UNKNOWN,
            comparable=base_proved[index] and control_proved[index],
            reason=None if base_proved[index] and control_proved[index] else "not-reproduced",
        )
        for index in range(size)
    )
    mutation = MutationRunObservation(
        mutation_id="mutant", kind=MutationKind.SOLVER_SYMBOL_RENAMING,
        disposition=MutationDisposition.VALID,
        task_outcome=TaskOutcome.FULLY_VERIFIED, query_level=True,
        goals=tuple(
            MutationGoalObservation(
                base_goal_id=f"g{index}", solver="z3", mutation_goal_id=f"m{index}",
                outcome=GoalOutcome.PROVED,
            )
            for index in range(size)
        ),
    )
    updated = apply_control_comparability(mutation, outcomes)
    assert [item.comparable for item in updated.goals] == [
        base_proved[index] and control_proved[index] for index in range(size)
    ]

    control_run = MutationRunObservation(
        mutation_id="control", kind=MutationKind.CONTROL,
        disposition=MutationDisposition.VALID,
        task_outcome=TaskOutcome.FULLY_VERIFIED,
    )
    metrics = derive_stability_metrics(
        MutationKind.SOLVER_SYMBOL_RENAMING,
        (control_run, updated),
        base_proved_goal_ids=tuple(f"g{index}" for index in range(size)),
    )
    assert metrics.counts.configured == 1
    expected_denominator = 1 if any(
        base_proved[index] and control_proved[index] for index in range(size)
    ) else 0
    assert metrics.stability_rate.denominator == expected_denominator
