from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.adapters.fake.common import fake_rule
from scbench.collect.goals import CheckRecord, CollectionFailure, GoalCollection, RootGoalRecord
from scbench.collect.outcome import classify_task_outcome
from scbench.core import GoalCategory, GoalOutcome, RunStatus, SourceLocation, TaskOutcome, Tool, Unavailable


# Feature: spark-creusot-controlled-benchmark, Property 17: Task Outcome classification is total and mutually exclusive over classifiable Runs
# **Validates: Requirements 15.3, 15.4, 15.6, 15.9**
@given(
    status=st.sampled_from(list(RunStatus)),
    tool=st.sampled_from(list(Tool)),
    outcomes=st.lists(st.sampled_from(list(GoalOutcome)), max_size=12),
    checks_pass=st.lists(st.booleans(), max_size=8),
    collection_failed=st.booleans(),
)
def test_task_outcome_classification_is_total_and_mutually_exclusive(
    status: RunStatus,
    tool: Tool,
    outcomes: list[GoalOutcome],
    checks_pass: list[bool],
    collection_failed: bool,
) -> None:
    location = SourceLocation(repo_path="src/task.toy", line=1)
    roots = tuple(
        RootGoalRecord(
            goal_id=f"goal-{index}",
            adapter_goal_id=f"native-{index}",
            source_location=location,
            category=GoalCategory.ASSERTION,
            outcome=Unavailable.with_value(outcome),
            normalized_root_fingerprint=f"{index:064x}",
        )
        for index, outcome in enumerate(outcomes)
    )
    checks = tuple(
        CheckRecord(
            check_id=f"check-{index}",
            adapter_check_id=f"native-check-{index}",
            source_location=location,
            category=GoalCategory.FLOW,
            raw_result="passed" if passed else "failed",
            result=Unavailable.with_value("passed" if passed else "failed"),
        )
        for index, passed in enumerate(checks_pass)
    )
    failures = (
        CollectionFailure(code="generated-collection-failure", detail="generated failure"),
    ) if collection_failed else ()
    goals = GoalCollection(
        roots=roots,
        checks=checks,
        goal_outcome_mapping=fake_rule("property-17-outcome-map"),
        failures=failures,
    )

    result = classify_task_outcome(run_status=status, tool=tool, goals=goals)
    no_outcome = result.state != "value"
    fully = result.state == "value" and result.value == TaskOutcome.FULLY_VERIFIED
    partially = result.state == "value" and result.value == TaskOutcome.PARTIALLY_VERIFIED

    assert sum((no_outcome, fully, partially)) == 1
    must_have_no_outcome = (
        status in {RunStatus.TOOL_ERROR, RunStatus.RUN_TIMEOUT}
        or collection_failed
        or not outcomes
    )
    assert no_outcome == must_have_no_outcome
    if not must_have_no_outcome:
        expected_fully = all(outcome == GoalOutcome.PROVED for outcome in outcomes) and (
            tool == Tool.CREUSOT or all(checks_pass)
        )
        assert fully == expected_fully
        assert partially != expected_fully
