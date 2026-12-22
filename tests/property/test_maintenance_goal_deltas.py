from __future__ import annotations

from decimal import Decimal

from hypothesis import given, strategies as st

from scbench.core import (
    GoalCategory,
    GoalOutcome,
    Hash,
    RunStatus,
    SourceLocation,
    Tool,
    VersionedRuleRef,
)
from scbench.maintenance import MaintenanceGoal, PostChangeGoalEvidence, derive_goal_deltas
from scbench.matching import GoalDescriptor, GoalMatchingRules


def digest(character: str) -> Hash:
    return Hash.from_hex(character * 64)


def rules() -> GoalMatchingRules:
    return GoalMatchingRules(
        rule=VersionedRuleRef(id="maintenance-goals", version="1", content_hash=digest("a")),
        threshold=Decimal("0.9"),
        margin=Decimal("0.1"),
    )


def goal(identifier: str, stable: str, outcome: GoalOutcome, line: int) -> MaintenanceGoal:
    return MaintenanceGoal(
        descriptor=GoalDescriptor(
            goal_id=identifier,
            stable_adapter_id=stable,
            enclosing_item="pkg.f",
            category=GoalCategory.POSTCONDITION,
            root_fingerprint=digest("b"),
            source_location=SourceLocation(repo_path="src/main.adb", line=line),
        ),
        outcome=outcome,
    )


@st.composite
def goal_sets(draw):
    matched_count = draw(st.integers(min_value=0, max_value=20))
    removed_count = draw(st.integers(min_value=0, max_value=15))
    new_count = draw(st.integers(min_value=0, max_value=15))
    matched_outcomes = draw(
        st.lists(st.sampled_from(tuple(GoalOutcome)), min_size=matched_count, max_size=matched_count)
    )
    new_outcomes = draw(
        st.lists(st.sampled_from(tuple(GoalOutcome)), min_size=new_count, max_size=new_count)
    )
    pre = [goal(f"pre-{index}", f"stable-{index}", GoalOutcome.PROVED, index + 1) for index in range(matched_count)]
    post = [
        goal(f"post-{index}", f"stable-{index}", outcome, index + 101)
        for index, outcome in enumerate(matched_outcomes)
    ]
    pre.extend(
        goal(f"removed-{index}", f"removed-stable-{index}", GoalOutcome.PROVED, index + 201)
        for index in range(removed_count)
    )
    post.extend(
        goal(f"new-{index}", f"new-stable-{index}", outcome, index + 301)
        for index, outcome in enumerate(new_outcomes)
    )
    return tuple(pre), tuple(post), tuple(matched_outcomes), tuple(new_outcomes), removed_count


# Feature: spark-creusot-controlled-benchmark, Property 38: Change Request goal deltas form exact partitions
@given(data=goal_sets())
def test_property_38_change_request_goal_deltas_form_exact_partitions(data) -> None:
    """Property 38: Change Request goal deltas form exact partitions.

    **Validates: Requirements 42.1, 42.3, 42.4**
    """

    pre, post, matched_outcomes, new_outcomes, removed_count = data
    result = derive_goal_deltas(
        pre,
        PostChangeGoalEvidence(
            run_status=RunStatus.COMPLETED,
            has_task_outcome=True,
            goals=post,
        ),
        rules(),
        tool=Tool.CREUSOT,
    )
    assert result.partition is not None
    assert result.match_set is not None
    partition = result.partition
    assert result.broken_goals.value == sum(value != GoalOutcome.PROVED for value in matched_outcomes)
    assert result.new_proved_goals.value == sum(value == GoalOutcome.PROVED for value in new_outcomes)
    assert result.new_not_proved_goals.value == sum(value != GoalOutcome.PROVED for value in new_outcomes)
    assert result.removed_goals.value == removed_count

    new_partition = set(partition.new_proved_goal_ids) | set(partition.new_not_proved_goal_ids)
    assert set(partition.new_proved_goal_ids).isdisjoint(partition.new_not_proved_goal_ids)
    assert new_partition == set(result.match_set.unmatched_candidate_goal_ids)
    assert set(partition.removed_goal_ids) == set(result.match_set.unmatched_base_goal_ids)
    assert set(partition.broken_goal_ids) <= {pair.candidate_goal_id for pair in result.match_set.pairs}


@given(status=st.sampled_from((RunStatus.TOOL_ERROR, RunStatus.RUN_TIMEOUT)), collection_failed=st.booleans())
def test_property_38_unavailable_run_states_have_no_numeric_delta(status, collection_failed) -> None:
    """Property 38: unavailable Runs never produce numeric maintenance deltas.

    **Validates: Requirements 42.1, 42.3, 42.4**
    """

    result = derive_goal_deltas(
        (),
        PostChangeGoalEvidence(
            run_status=status,
            has_task_outcome=False,
            collection_failed=collection_failed,
        ),
        rules(),
        tool=Tool.GNATPROVE,
    )
    assert result.match_set is None
    assert result.partition is None
    assert all(
        value.state == "unavailable"
        for value in (
            result.broken_goals,
            result.new_proved_goals,
            result.new_not_proved_goals,
            result.removed_goals,
            result.failing_flow_checks,
        )
    )
