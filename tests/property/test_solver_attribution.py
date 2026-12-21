from __future__ import annotations

from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import ProofMeans, SolverAttemptNode
from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.adapters.fake.common import fake_rule, provenance
from scbench.collect import collect_attempts, collect_goals
from scbench.core import AttemptResult, Unavailable


attempt_cases = st.lists(
    st.tuples(
        st.sampled_from(("z3", "cvc5", "alt-ergo", "colibri")),
        st.sampled_from(list(AttemptResult)),
    ),
    max_size=12,
)


# Feature: spark-creusot-controlled-benchmark, Property 21: Solver attribution includes every successful prover
# **Validates: Requirements 17.1, 17.2, 17.8**
@settings(max_examples=100)
@given(attempt_specs=attempt_cases, has_non_solver_means=st.booleans())
def test_solver_attribution_includes_every_successful_prover(
    attempt_specs: list[tuple[str, AttemptResult]],
    has_non_solver_means: bool,
) -> None:
    with TemporaryDirectory() as directory:
        run = normalize_artifacts(
            create_scenario_artifacts(FakeScenario.FULLY_PROVED, directory)
        )

    base_root = run.root_goals[0]
    template = base_root.attempt_tree[0]
    assert isinstance(template, SolverAttemptNode)
    nodes = []
    for index, (solver_name, result) in enumerate(attempt_specs):
        node_id = f"generated-node-{index}"
        attempt = template.attempt.model_copy(
            update={
                "attempt_id": f"generated-attempt-{index}",
                "root_goal_id": base_root.goal_id,
                "attempt_node_id": node_id,
                "solver": template.attempt.solver.model_copy(
                    update={"name": solver_name}
                ),
                "sequence": index,
                "raw_result": result.value,
                "normalized_result": template.attempt.normalized_result.model_copy(
                    update={"value": Unavailable.with_value(result)}
                ),
                "proving": result == AttemptResult.PROVED,
            }
        )
        nodes.append(template.model_copy(update={"node_id": node_id, "attempt": attempt}))

    means = (
        ProofMeans(
            kind="front-end",
            detail="discharged by front end",
            **provenance("generated/property-21", "property-21-proof-means"),
        ),
    ) if has_non_solver_means else ()
    root = base_root.model_copy(
        update={"attempt_tree": tuple(nodes), "proof_means": means}
    )
    run = run.model_copy(update={"root_goals": (root,)})
    goals = collect_goals(run, outcome_mapping=fake_rule("property-21-outcomes"))

    collection = collect_attempts(run, goals, is_solver_sweep=False)

    expected = {
        solver_name
        for solver_name, result in attempt_specs
        if result == AttemptResult.PROVED
    }
    assert len(collection.attributions) == 1
    attribution = collection.attributions[0]
    if expected:
        assert attribution.proving_solvers.value == frozenset(expected)
    elif has_non_solver_means:
        assert attribution.proving_solvers.value == frozenset()
        assert attribution.non_solver_means == (
            "front-end:discharged by front end",
        )
    else:
        assert attribution.proving_solvers.state == "unavailable"
        assert attribution.proving_solvers.reason_code == "proving-attribution-undetermined"
