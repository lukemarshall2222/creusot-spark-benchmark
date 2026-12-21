from __future__ import annotations

from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import ProofMeans, SolverAttemptNode
from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.adapters.fake.common import fake_hash, provenance
from scbench.core import AttemptResult, GoalOutcome, Unavailable
from scbench.sweep import derive_unique_solver_counts


complete_result = st.sampled_from(
    (
        AttemptResult.PROVED,
        AttemptResult.INVALID,
        AttemptResult.UNKNOWN,
        AttemptResult.TIMEOUT,
        AttemptResult.STEP_OR_RESOURCE_LIMIT,
        AttemptResult.ERROR,
    )
)


@st.composite
def sweep_matrices(draw: st.DrawFn):
    solver_count = draw(st.integers(min_value=1, max_value=4))
    root_count = draw(st.integers(min_value=1, max_value=6))
    solvers = tuple(f"solver-{index}" for index in range(solver_count))
    internal = draw(st.lists(st.booleans(), min_size=root_count, max_size=root_count))
    rows = []
    for is_internal in internal:
        if is_internal:
            rows.append(())
        else:
            rows.append(
                tuple(
                    draw(st.lists(complete_result, min_size=solver_count, max_size=solver_count))
                )
            )
    applicable_pairs = [
        (root_index, solver_index)
        for root_index, is_internal in enumerate(internal)
        if not is_internal
        for solver_index in range(solver_count)
    ]
    missing_pair = draw(st.none() | st.sampled_from(applicable_pairs)) if applicable_pairs else None
    return solvers, tuple(internal), tuple(rows), missing_pair


# Feature: spark-creusot-controlled-benchmark, Property 20: Solver Sweep completeness and Unique Solver Counts agree with the attempt matrix
# **Validates: Requirements 17.3, 17.4, 17.5, 17.9**
@settings(max_examples=120)
@given(case=sweep_matrices())
def test_solver_sweep_completeness_and_unique_counts_agree_with_attempt_matrix(case) -> None:
    solvers, internal, rows, missing_pair = case
    with TemporaryDirectory() as directory:
        base = normalize_artifacts(
            create_scenario_artifacts(
                FakeScenario.FULLY_PROVED, directory, solver_name=solvers[0]
            )
        )
    template_root = base.root_goals[0]
    template_node = template_root.attempt_tree[0]
    assert isinstance(template_node, SolverAttemptNode)

    roots = []
    for root_index, (is_internal, row) in enumerate(zip(internal, rows, strict=True)):
        root_id = f"root-{root_index}"
        if is_internal:
            roots.append(
                template_root.model_copy(
                    update={
                        "goal_id": root_id,
                        "native_id": f"native::{root_id}",
                        "normalized_root_fingerprint": fake_hash(root_id),
                        "attempt_tree": (),
                        "outcome": template_root.outcome.model_copy(
                            update={"value": Unavailable.with_value(GoalOutcome.PROVED)}
                        ),
                        "proof_means": (
                            ProofMeans(
                                kind="front-end",
                                detail="internal discharge",
                                **provenance("property-20/internal", "property-20"),
                            ),
                        ),
                    }
                )
            )
            continue

        nodes = []
        for solver_index, (solver, result) in enumerate(zip(solvers, row, strict=True)):
            if missing_pair == (root_index, solver_index):
                continue
            node_id = f"node-{root_index}-{solver_index}"
            attempt = template_node.attempt.model_copy(
                update={
                    "attempt_id": f"attempt-{root_index}-{solver_index}",
                    "root_goal_id": root_id,
                    "attempt_node_id": node_id,
                    "solver": template_node.attempt.solver.model_copy(update={"name": solver}),
                    "sequence": solver_index,
                    "raw_result": result.value,
                    "normalized_result": template_node.attempt.normalized_result.model_copy(
                        update={"value": Unavailable.with_value(result)}
                    ),
                    "proving": result == AttemptResult.PROVED,
                }
            )
            nodes.append(
                template_node.model_copy(update={"node_id": node_id, "attempt": attempt})
            )
        outcome = (
            GoalOutcome.PROVED
            if any(result == AttemptResult.PROVED for result in row)
            else GoalOutcome.UNPROVED
        )
        roots.append(
            template_root.model_copy(
                update={
                    "goal_id": root_id,
                    "native_id": f"native::{root_id}",
                    "normalized_root_fingerprint": fake_hash(root_id),
                    "attempt_tree": tuple(nodes),
                    "outcome": template_root.outcome.model_copy(
                        update={"value": Unavailable.with_value(outcome)}
                    ),
                    "proof_means": (),
                }
            )
        )
    run = base.model_copy(update={"root_goals": tuple(roots)})

    counts = derive_unique_solver_counts(run, solvers, is_solver_sweep=True)

    if missing_pair is not None:
        assert not counts.available
        root_index, solver_index = missing_pair
        assert any(
            pair.root_goal_id == f"root-{root_index}"
            and pair.solver == solvers[solver_index]
            for pair in counts.missing_pairs
        )
        assert all(value.state == "unavailable" for value in counts.solver_counts.values())
        assert counts.internally_proved_without_solver.state == "unavailable"
        assert counts.not_proved_by_any_solver.state == "unavailable"
        return

    assert counts.available
    expected_unique = {solver: 0 for solver in solvers}
    expected_not_proved = 0
    for is_internal, row in zip(internal, rows, strict=True):
        if is_internal:
            continue
        proving = {
            solver for solver, result in zip(solvers, row, strict=True)
            if result == AttemptResult.PROVED
        }
        if len(proving) == 1:
            expected_unique[next(iter(proving))] += 1
        if not proving:
            expected_not_proved += 1
    assert {
        solver: counts.solver_counts[solver].value for solver in solvers
    } == expected_unique
    assert counts.internally_proved_without_solver.value == sum(internal)
    assert counts.not_proved_by_any_solver.value == expected_not_proved
