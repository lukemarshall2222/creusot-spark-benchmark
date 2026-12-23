from __future__ import annotations

import json
from pathlib import Path

from scbench.adapters.gnatprove import (
    GnatproveNormalizationContext,
    attach_session_and_inputs,
    discover_solver_inputs,
    merge_parsed_artifacts,
    normalize_parsed,
    parse_gnatprove_out,
    parse_sarif,
    parse_why3_session,
)
from scbench.core import AttemptResult, GoalCategory, GoalOutcome, TaskOutcome

FIXTURES = Path(__file__).parent / "gnatprove" / "parser-contract"
REAL_FIXTURES = Path(__file__).parents[2] / "study" / "real-tools" / "fixtures" / "actual"


def test_fixture_provenance_explicitly_disclaims_capability_proof() -> None:
    provenance = json.loads((FIXTURES / "provenance.json").read_text(encoding="utf-8"))
    matrix = json.loads((FIXTURES / "scenario-matrix.json").read_text(encoding="utf-8"))

    assert provenance["fixture_kind"] == "representative-parser-contract"
    assert provenance["pinned_binary_capture"] is False
    assert provenance["capability_evidence"] is False
    assert matrix["capability_evidence"] is False
    assert set(matrix["verification"]) == {"fully-proved", "partially-proved", "timeout", "abnormal-exit"}
    assert set(matrix["strategy_shapes"]) == {"sequential-provers", "parallel-provers", "split-goals"}
    assert set(matrix["test_vectors"]) == {"pass", "mismatch", "expected-error", "timeout", "compile-failure"}


def test_real_162_summary_rows_are_not_malformed_goal_diagnostics() -> None:
    parsed = parse_gnatprove_out(
        (REAL_FIXTURES / "gnatprove.out").read_bytes(),
        artifact="gnatprove.out",
    )

    assert parsed.goals == ()
    assert parsed.issues == ()
    assert parsed.summary_total_checks == 4
    assert parsed.summary_justified_checks == 0
    assert parsed.summary_unproved_checks == 0


def test_real_task61_summary_rejects_exit_zero_with_unproved_obligations() -> None:
    parsed = parse_gnatprove_out(
        (FIXTURES / "real-162-task61-unproved.out").read_bytes(),
        artifact="gnatprove.out",
    )

    assert parsed.issues == ()
    assert parsed.summary_total_checks == 20
    assert parsed.summary_justified_checks == 0
    assert parsed.summary_unproved_checks == 1


def test_justified_check_is_never_normalized_as_fully_verified() -> None:
    parsed = parse_gnatprove_out("unit.ads:2: postcondition justified")
    normalized = normalize_parsed(
        parsed,
        GnatproveNormalizationContext(
            tool_version="16.2.0",
            process_exit_status=0,
            normal_exit_statuses=frozenset({0}),
        ),
    )

    assert normalized.task_outcome.value.state == "value"
    assert normalized.task_outcome.value.value == TaskOutcome.PARTIALLY_VERIFIED


def test_representative_gnatprove_out_maps_every_required_status_category_and_justified() -> None:
    parsed = parse_gnatprove_out((FIXTURES / "gnatprove.out").read_bytes())

    outcomes = {goal.outcome for goal in parsed.goals}
    categories = {goal.category for goal in parsed.goals} | {check.category for check in parsed.flow_checks}
    attempts = {attempt.result for goal in parsed.goals for attempt in goal.attempts}

    assert {GoalOutcome.PROVED, GoalOutcome.UNPROVED, GoalOutcome.TIMEOUT, GoalOutcome.ERROR} <= outcomes
    assert {
        GoalCategory.RUNTIME_CHECK,
        GoalCategory.ASSERTION,
        GoalCategory.LOOP_INVARIANT,
        GoalCategory.PRECONDITION,
        GoalCategory.POSTCONDITION,
        GoalCategory.TERMINATION,
        GoalCategory.FLOW,
        GoalCategory.INITIALIZATION,
    } <= categories
    assert {
        AttemptResult.PROVED,
        AttemptResult.INVALID,
        AttemptResult.UNKNOWN,
        AttemptResult.TIMEOUT,
        AttemptResult.STEP_OR_RESOURCE_LIMIT,
        AttemptResult.INTERRUPTED,
        AttemptResult.ERROR,
    } <= attempts
    justified = next(goal for goal in parsed.goals if goal.native_id == "VC_PRE")
    assert justified.justified
    assert justified.outcome == GoalOutcome.PROVED
    assert any(item.location == justified.location and not item.aggregate_only for item in parsed.justifications)
    assert any(item.aggregate_only for item in parsed.justifications)
    assert next(goal for goal in parsed.goals if goal.native_id == "VC_CACHE").cache_origin == "cache"
    assert {check.result for check in parsed.flow_checks} == {"passed", "failed"}


def test_sarif_session_and_saved_inputs_merge_by_stable_goal_identity() -> None:
    text = parse_gnatprove_out((FIXTURES / "gnatprove.out").read_bytes())
    sarif = parse_sarif((FIXTURES / "gnatprove.sarif").read_bytes())
    attempts, transformations, session_issues = parse_why3_session(
        (FIXTURES / "why3session.xml").read_bytes()
    )
    inputs, input_issues = discover_solver_inputs(FIXTURES / "solver-inputs")
    merged = merge_parsed_artifacts((text, sarif))
    complete = attach_session_and_inputs(
        merged.__class__(
            merged.goals,
            merged.flow_checks,
            transformations,
            merged.justifications,
            merged.solver_inputs,
            merged.issues,
            merged.parsed_spark,
            merged.outcome_mapping_version,
            merged.category_mapping_version,
        ),
        attempts,
        inputs,
    )

    assert session_issues == ()
    assert input_issues == ()
    assert {item.name for item in complete.transformations} == {"split_vc"}
    division = next(goal for goal in complete.goals if goal.native_id == "VC_DIVISION")
    assert any(attempt.solver_input is not None for attempt in division.attempts)
    assert all(item.sent_to_solver is True for item in complete.solver_inputs)
    assert not any(issue.code == "unlinked-solver-input" for issue in complete.issues)


def test_malformed_and_partial_artifacts_keep_partial_evidence_and_issues() -> None:
    malformed = parse_sarif((FIXTURES / "malformed.sarif").read_bytes())
    partial = parse_gnatprove_out((FIXTURES / "partial.out").read_bytes())

    assert malformed.goals == ()
    assert malformed.issues[0].code == "malformed-sarif-result"
    assert len(partial.goals) == 1
    assert partial.goals[0].raw_status is None
    assert partial.goals[0].outcome is None
    assert {issue.code for issue in partial.issues} >= {"missing-status", "malformed-diagnostic"}
