from __future__ import annotations

from pathlib import Path
from uuid import UUID

from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.adapters.fake.common import fake_rule
from scbench.collect import (
    EncodingCountingRules,
    collect_attempts,
    collect_counts,
    collect_encoding_metrics,
    collect_goals,
    collect_timings,
    normalize_root_formula,
    parse_smtlib2,
)
from scbench.collect.smtlib import count_heads, head
from scbench.core import GoalCategory, GoalOutcome, Tool


def _run(tmp_path: Path):
    artifacts = create_scenario_artifacts(FakeScenario.FULLY_PROVED, tmp_path)
    return normalize_artifacts(artifacts)


def test_collectors_preserve_stable_links_counts_timings_and_actual_solver_inputs(tmp_path: Path) -> None:
    run = _run(tmp_path)
    goals = collect_goals(run, outcome_mapping=fake_rule("goal-outcomes", "2"))
    attempts = collect_attempts(run, goals, is_solver_sweep=False)
    counts = collect_counts(
        Tool.CREUSOT,
        goals,
        {root.goal_id: root.attempt_tree for root in run.root_goals},
        category_mapping=fake_rule("goal-categories", "3"),
    )
    encodings = collect_encoding_metrics(
        run,
        goals,
        attempts,
        rules_by_language={
            "SMT-LIB 2": EncodingCountingRules(
                language="SMT-LIB 2", rule=fake_rule("smtlib-counts", "4")
            )
        },
    )
    timings = collect_timings(run)

    assert all(UUID(root.goal_id).version == 5 for root in goals.roots)
    assert {root.outcome.value for root in goals.roots} == {GoalOutcome.PROVED}
    assert counts.proof_goal_total.value == 2
    assert counts.by_category[GoalCategory.ASSERTION].value == 1
    assert counts.by_category[GoalCategory.FLOW].state == "not_applicable"
    assert {attempt.root_goal_id for attempt in attempts.attempts} == {
        root.goal_id for root in goals.roots
    }
    assert len(encodings.inputs) == 2
    assert all(metric.byte_size.value > 0 for metric in encodings.inputs)
    assert all(metric.assertion_count.value == 1 for metric in encodings.inputs)
    assert timings.total_cpu.milliseconds.value == 30
    assert timings.wall_clock.clock_type.value == "wall-clock"


def test_smtlib_parser_handles_comments_strings_and_nested_quantifiers() -> None:
    source = '''
    ; command comment
    (declare-fun |user symbol| (Int) Bool)
    (assert (forall ((x Int)) (exists ((y Int)) (= x y))))
    (set-info :notes "a string with ""quotes"" and ; text")
    (check-sat)
    '''
    expressions = parse_smtlib2(source)

    assert [head(item) for item in expressions] == [
        "declare-fun", "assert", "set-info", "check-sat"
    ]
    assert count_heads(expressions, frozenset({"forall", "exists"})) == 2


def test_root_fingerprint_normalization_only_alpha_renames_generated_identifiers() -> None:
    left = "forall %12. hypothesis(tmp_3 = 7) -> f(%12) <= 9"
    right = "forall %99. hypothesis(tmp_81 = 7) -> f(%99) <= 9"

    assert normalize_root_formula(left) == normalize_root_formula(right)
    assert "forall" in normalize_root_formula(left)
    assert "<= 9" in normalize_root_formula(left)
