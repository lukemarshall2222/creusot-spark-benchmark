from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from hypothesis import given, strategies as st

from scbench.core import (
    ExperimentalCondition,
    GoalOutcome,
    PropertyLevel,
    TaskOutcome,
    Tool,
    UtcInstant,
)
from scbench.maintenance import (
    DiffLineCounts,
    RepairRunGoal,
    RepairRunObservation,
    RepairStatus,
    select_repair,
)
from scbench.core import LineClass


BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)
POST_COMMIT = "0" * 40


def instant(milliseconds: int) -> UtcInstant:
    return UtcInstant(BASE + timedelta(milliseconds=milliseconds))


def zero_diff(_before: str, _after: str) -> DiffLineCounts:
    return DiffLineCounts(
        added_by_class={item: 0 for item in LineClass},
        deleted_by_class={item: 0 for item in LineClass},
    )


@st.composite
def repair_histories(draw):
    budget = draw(st.integers(min_value=1, max_value=10_000))
    size = draw(st.integers(min_value=0, max_value=30))
    runs = []
    for index in range(size):
        ended = draw(st.integers(min_value=0, max_value=budget + 2_000))
        fully = draw(st.booleans())
        eligible = draw(st.booleans())
        descendant = draw(st.booleans())
        outcome_bearing = draw(st.booleans())
        commit = (f"{index + 1:040x}" if descendant else f"f{index + 1:039x}"[-40:])
        runs.append(
            RepairRunObservation(
                run_record_id=UUID(int=index + 1),
                write_sequence=index + 1,
                commit=commit,
                tool=Tool.GNATPROVE,
                experimental_condition=ExperimentalCondition.CONTROLLED,
                property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
                started_at_utc=instant(0),
                ended_at_utc=instant(ended),
                task_outcome=(
                    TaskOutcome.FULLY_VERIFIED
                    if fully
                    else TaskOutcome.PARTIALLY_VERIFIED
                    if outcome_bearing
                    else None
                ),
                headline_eligible=eligible,
                participant_invocation=draw(st.booleans()),
                goals=(RepairRunGoal(goal_id=f"g-{index}", outcome=GoalOutcome.UNPROVED),),
            )
        )
    return budget, tuple(runs)


# Feature: spark-creusot-controlled-benchmark, Property 39: Repair selection chooses the first qualifying Run or the deadline state
@given(data=repair_histories())
def test_property_39_first_qualifying_repair_or_deadline_state(data) -> None:
    """Property 39: Repair selection chooses the first qualifying Run or deadline state.

    **Validates: Requirements 41.2, 41.4, 41.5, 42.6, 42.7, 42.8**
    """

    budget, runs = data
    descendants = {run.commit for run in runs if not run.commit.startswith("f")}
    result = select_repair(
        runs,
        post_change_commit=POST_COMMIT,
        post_change_recorded_at_utc=instant(0),
        repair_time_budget_ms=budget,
        tool=Tool.GNATPROVE,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        now_utc=instant(budget),
        is_ancestor=lambda before, after: before == POST_COMMIT and after in descendants,
        classify_repair_diff=zero_diff,
        pre_change_specification_hash=None,
        post_change_specification_hash=None,
    )
    qualifying = [
        run
        for run in runs
        if run.commit in descendants
        and run.ended_at_utc.root < instant(budget).root
        and run.task_outcome == TaskOutcome.FULLY_VERIFIED
        and run.headline_eligible
    ]
    expected = min(
        qualifying,
        key=lambda run: (run.ended_at_utc.root, run.write_sequence),
        default=None,
    )
    if expected is not None:
        assert result.status == RepairStatus.REPAIRED
        assert result.repaired_run_record_id == expected.run_record_id
        assert result.repaired_commit == expected.commit
    else:
        assert result.status == RepairStatus.UNREPAIRED
        outcome_runs = [
            run
            for run in runs
            if run.commit in descendants
            and run.ended_at_utc.root < instant(budget).root
            and run.task_outcome is not None
        ]
        latest = max(
            outcome_runs,
            key=lambda run: (run.ended_at_utc.root, run.write_sequence),
            default=None,
        )
        assert result.unresolved is not None
        assert result.unresolved.source_run_record_id == (
            None if latest is None else latest.run_record_id
        )


def test_equal_end_timestamps_use_write_sequence_for_first_and_latest() -> None:
    """Equal UTC timestamps are resolved by immutable write sequence."""

    runs = tuple(
        RepairRunObservation(
            run_record_id=UUID(int=index),
            write_sequence=index,
            commit=f"{index:040x}",
            tool=Tool.CREUSOT,
            experimental_condition=ExperimentalCondition.CONTROLLED,
            property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
            started_at_utc=instant(0),
            ended_at_utc=instant(500),
            task_outcome=TaskOutcome.FULLY_VERIFIED,
            headline_eligible=True,
            participant_invocation=True,
        )
        for index in (1, 2)
    )
    result = select_repair(
        runs,
        post_change_commit=POST_COMMIT,
        post_change_recorded_at_utc=instant(0),
        repair_time_budget_ms=1000,
        tool=Tool.CREUSOT,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        now_utc=instant(1000),
        is_ancestor=lambda _before, _after: True,
        classify_repair_diff=zero_diff,
        pre_change_specification_hash=None,
        post_change_specification_hash=None,
    )
    assert result.repaired_run_record_id == UUID(int=1)
    assert result.verifier_invocations == 1


def test_deadline_without_outcome_records_explicit_unavailability() -> None:
    """No outcome-bearing Run before the deadline never invents unresolved goals."""

    result = select_repair(
        (),
        post_change_commit=POST_COMMIT,
        post_change_recorded_at_utc=instant(0),
        repair_time_budget_ms=1000,
        tool=Tool.GNATPROVE,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        now_utc=instant(1000),
        is_ancestor=lambda _before, _after: True,
        classify_repair_diff=zero_diff,
        pre_change_specification_hash=None,
        post_change_specification_hash=None,
    )
    assert result.status == RepairStatus.UNREPAIRED
    assert result.unresolved is not None
    assert result.unresolved.goal_count.state == "unavailable"
    assert result.unresolved.goal_count.reason_code == "no-outcome-before-deadline"
