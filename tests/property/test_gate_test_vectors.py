from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.core import ExclusionFlagReason, TaskOutcome
from scbench.gates import GateContext, GateRegistry
from scbench.gates.test_gate import register_test_gate
from scbench.store import InMemoryResultsStore
from tests.gate_helpers import gate_run, gate_task


# Feature: spark-creusot-controlled-benchmark, Property 5: Test outcome and gate classification is exact
# **Validates: Requirements 12.3, 12.5, 12.6, 32.1, 32.2, 32.3**
@settings(max_examples=100)
@given(
    statuses=st.lists(
        st.sampled_from(("pass", "fail", "not executed", "absent")),
        min_size=1,
        max_size=8,
    ),
    fully_verified=st.booleans(),
)
def test_test_outcome_and_gate_classification_is_exact(
    statuses: list[str], fully_verified: bool
) -> None:
    identifiers = tuple(f"v{index}" for index in range(len(statuses)))
    task = gate_task(vector_ids=identifiers)
    results = tuple(
        {
            "test_vector_id": identifier,
            "status": status,
            "reason": None if status == "pass" else "generated",
        }
        for identifier, status in zip(identifiers, statuses, strict=True)
        if status != "absent"
    )
    run = gate_run(
        task,
        test_results=results,
        task_outcome=(
            TaskOutcome.FULLY_VERIFIED
            if fully_verified
            else TaskOutcome.PARTIALLY_VERIFIED
        ),
    )
    registry = GateRegistry()
    register_test_gate(registry)
    evaluation = registry.evaluate(
        GateContext(run=run, task=task, store=InMemoryResultsStore())
    )
    by_reason = {flag.reason_code: flag for flag in evaluation.flags}
    expected_failed = tuple(
        identifier
        for identifier, status in zip(identifiers, statuses, strict=True)
        if status == "fail"
    )
    expected_missing = tuple(
        identifier
        for identifier, status in zip(identifiers, statuses, strict=True)
        if status in {"not executed", "absent"}
    )
    assert (ExclusionFlagReason.TESTS_FAILED in by_reason) == bool(expected_failed)
    assert (ExclusionFlagReason.TESTS_NOT_EXECUTED in by_reason) == bool(expected_missing)
    if expected_failed:
        assert by_reason[ExclusionFlagReason.TESTS_FAILED].evidence["test_vector_ids"] == expected_failed
    if expected_missing:
        assert by_reason[ExclusionFlagReason.TESTS_NOT_EXECUTED].evidence["test_vector_ids"] == expected_missing
    # Gate classification is independent of Task_Outcome.
    opposite = run.model_copy(
        update={
            "task_outcome": (
                TaskOutcome.PARTIALLY_VERIFIED
                if fully_verified
                else TaskOutcome.FULLY_VERIFIED
            )
        }
    )
    assert registry.evaluate(
        GateContext(run=opposite, task=task, store=InMemoryResultsStore())
    ).flags == evaluation.flags
