from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from scbench.adapters.evidence import (
    NormalizedRun,
    PostSplitSubgoal,
    ProvenancedModel,
    SolverAttemptNode,
    TransformationNode,
)
from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.core import GoalOutcome, RunStatus, TaskOutcome


def _normalized(tmp_path: Path, scenario: FakeScenario, **kwargs: object) -> NormalizedRun:
    artifacts = create_scenario_artifacts(scenario, tmp_path / scenario.value, **kwargs)
    return normalize_artifacts(artifacts)


def test_normalized_run_preserves_attempt_limits_identity_and_provenance(tmp_path: Path) -> None:
    run = _normalized(tmp_path, FakeScenario.FULLY_PROVED)

    assert run.task_outcome.value.value == TaskOutcome.FULLY_VERIFIED
    assert {goal.goal_id for goal in run.root_goals} == {"goal-assert", "goal-post"}
    attempt_node = run.root_goals[0].attempt_tree[0]
    assert isinstance(attempt_node, SolverAttemptNode)
    attempt = attempt_node.attempt
    assert attempt.raw_result == "valid"
    assert attempt.normalized_result.value.value.value == "proved"
    assert attempt.declared_limits[0].value == 1000
    assert attempt.effective_limits[0].value == 1000
    assert attempt.calibration_data_hash.value.state == "not_applicable"
    assert attempt.solver_input.state == "value"
    assert attempt.solver.runtime_closure.entries
    assert run.proof_cache.state.value.value == "not available"
    assert run.effective_settings.settings[0].effective_value.value == "1000"
    assert run.process_telemetry.complete

    def assert_provenance(value: object) -> None:
        if isinstance(value, ProvenancedModel):
            assert value.artifact_refs
            assert value.producer.version
        if hasattr(value.__class__, "model_fields"):
            for name in value.__class__.model_fields:
                assert_provenance(getattr(value, name))
        elif isinstance(value, (tuple, list)):
            for item in value:
                assert_provenance(item)
        elif isinstance(value, dict):
            for item in value.values():
                assert_provenance(item)

    assert_provenance(run)


def test_result_dependent_split_trees_keep_the_same_root_goal_set(tmp_path: Path) -> None:
    early = _normalized(
        tmp_path / "early",
        FakeScenario.RESULT_DEPENDENT_SPLIT_TREES,
        split_variant="early-success",
    )
    split = _normalized(
        tmp_path / "split",
        FakeScenario.RESULT_DEPENDENT_SPLIT_TREES,
        split_variant="split-success",
    )

    assert [goal.goal_id for goal in early.root_goals] == [goal.goal_id for goal in split.root_goals]
    early_transform = early.root_goals[1].attempt_tree[0]
    split_transform = split.root_goals[1].attempt_tree[0]
    assert isinstance(early_transform, TransformationNode)
    assert isinstance(split_transform, TransformationNode)
    assert len(early_transform.children) == 1
    assert len(split_transform.children) == 2
    assert all(isinstance(child, PostSplitSubgoal) for child in split_transform.children)


def test_normalized_run_rejects_attempt_owned_by_another_root(tmp_path: Path) -> None:
    run = _normalized(tmp_path, FakeScenario.FULLY_PROVED)
    payload = run.model_dump(mode="python")
    payload["root_goals"][0]["attempt_tree"][0]["attempt"]["root_goal_id"] = "goal-post"

    with pytest.raises(ValidationError, match="own only its own Solver Attempts"):
        NormalizedRun.model_validate(payload)


@pytest.mark.parametrize(
    ("scenario", "status", "task_state"),
    [
        (FakeScenario.PARTIALLY_PROVED, RunStatus.COMPLETED, TaskOutcome.PARTIALLY_VERIFIED),
        (FakeScenario.TIMEOUT, RunStatus.RUN_TIMEOUT, None),
        (FakeScenario.TOOL_ERROR, RunStatus.TOOL_ERROR, None),
        (FakeScenario.FLOW_FAILURE, RunStatus.COMPLETED, TaskOutcome.PARTIALLY_VERIFIED),
    ],
)
def test_outcome_scenarios_preserve_partial_evidence(
    tmp_path: Path,
    scenario: FakeScenario,
    status: RunStatus,
    task_state: TaskOutcome | None,
) -> None:
    run = _normalized(tmp_path, scenario)

    assert run.run_status.value == status
    if task_state is None:
        assert run.task_outcome.value.state == "unavailable"
    else:
        assert run.task_outcome.value.value == task_state
    assert run.root_goals


def test_zero_and_unknown_statuses_are_collection_issues(tmp_path: Path) -> None:
    zero = _normalized(tmp_path / "zero", FakeScenario.ZERO_ROOT_GOALS)
    unknown = _normalized(tmp_path / "unknown", FakeScenario.UNKNOWN_STATUS)

    assert zero.root_goals == ()
    assert zero.task_outcome.value.state == "unavailable"
    assert any(issue.code == "collection-failed" for issue in zero.issues)
    goal = next(item for item in unknown.root_goals if item.goal_id == "goal-post")
    assert goal.outcome.value.state == "unavailable"
    attempt = goal.attempt_tree[0]
    assert isinstance(attempt, SolverAttemptNode)
    assert attempt.attempt.normalized_result.value.state == "unavailable"
    assert {issue.affected_id for issue in unknown.issues} >= {"goal-post", "attempt-goal-post-0"}
