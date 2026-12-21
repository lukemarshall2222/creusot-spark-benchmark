from __future__ import annotations

from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import SolverAttemptNode
from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.adapters.fake.common import fake_hash, fake_rule
from scbench.collect import (
    EncodingCountingRules,
    collect_attempts,
    collect_encoding_metrics,
    collect_goals,
)
from scbench.core import SourceLocation, Unavailable


# Feature: spark-creusot-controlled-benchmark, Property 23: Missing Solver Inputs have one unambiguous interpretation
# **Validates: Requirements 18.6, 18.7**
@settings(max_examples=100)
@given(
    missing_attempt_count=st.integers(min_value=1, max_value=6),
    no_attempt_goal_count=st.integers(min_value=0, max_value=6),
)
def test_missing_solver_inputs_have_one_unambiguous_interpretation(
    missing_attempt_count: int,
    no_attempt_goal_count: int,
) -> None:
    with TemporaryDirectory() as directory:
        run = normalize_artifacts(
            create_scenario_artifacts(FakeScenario.FULLY_PROVED, directory)
        )

    base_root = run.root_goals[0]
    template = base_root.attempt_tree[0]
    assert isinstance(template, SolverAttemptNode)
    roots = []
    missing_adapter_ids = set()
    no_attempt_adapter_ids = set()
    total = missing_attempt_count + no_attempt_goal_count
    for index in range(total):
        adapter_id = f"generated-root-{index}"
        location = base_root.source_location.model_copy(
            update={"value": SourceLocation(repo_path="src/task.toy", line=index + 1)}
        )
        root = base_root.model_copy(
            update={
                "goal_id": adapter_id,
                "native_id": f"native::{adapter_id}",
                "source_location": location,
                "normalized_root_fingerprint": fake_hash(f"root:{index}"),
            }
        )
        if index < missing_attempt_count:
            node_id = f"missing-input-node-{index}"
            attempt = template.attempt.model_copy(
                update={
                    "attempt_id": f"missing-input-attempt-{index}",
                    "root_goal_id": adapter_id,
                    "attempt_node_id": node_id,
                    "sequence": index,
                    "solver_input": Unavailable.unavailable(
                        "missing-solver-input", f"generated-input-{index}.smt2"
                    ),
                }
            )
            root = root.model_copy(
                update={
                    "attempt_tree": (
                        template.model_copy(
                            update={"node_id": node_id, "attempt": attempt}
                        ),
                    )
                }
            )
            missing_adapter_ids.add(adapter_id)
        else:
            root = root.model_copy(update={"attempt_tree": ()})
            no_attempt_adapter_ids.add(adapter_id)
        roots.append(root)

    run = run.model_copy(update={"root_goals": tuple(roots)})
    goals = collect_goals(run, outcome_mapping=fake_rule("property-23-outcomes"))
    attempts = collect_attempts(run, goals, is_solver_sweep=False)
    encodings = collect_encoding_metrics(
        run,
        goals,
        attempts,
        rules_by_language={
            "SMT-LIB 2": EncodingCountingRules(
                language="SMT-LIB 2",
                rule=fake_rule("property-23-counting-rules"),
            )
        },
    )

    stable_by_adapter = {root.adapter_goal_id: root.goal_id for root in goals.roots}
    expected_missing_roots = {stable_by_adapter[item] for item in missing_adapter_ids}
    expected_omitted_roots = {stable_by_adapter[item] for item in no_attempt_adapter_ids}
    assert len(encodings.inputs) == missing_attempt_count
    assert len(encodings.missing_inputs) == missing_attempt_count
    assert {item.root_goal_id for item in encodings.missing_inputs} == expected_missing_roots
    for metric in encodings.inputs:
        for measure in (
            metric.byte_size,
            metric.assertion_count,
            metric.quantified_formula_count,
            metric.declared_symbol_count,
        ):
            assert measure.state == "unavailable"
            assert measure.reason_code == "missing-solver-input"

    assert encodings.root_goals_without_attempts == no_attempt_goal_count
    assert not ({item.root_goal_id for item in encodings.inputs} & expected_omitted_roots)
