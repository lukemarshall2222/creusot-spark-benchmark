from __future__ import annotations

from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st

from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.adapters.fake.common import fake_rule
from scbench.collect import collect_goals, diagnose_root_set


@st.composite
def root_orders_and_tree_shapes(draw: st.DrawFn) -> tuple[tuple[int, int], str, str]:
    order = draw(st.sampled_from(((0, 1), (1, 0))))
    left_shape = draw(st.sampled_from(("unsplit", "early-success", "split-success")))
    right_shape = draw(st.sampled_from(("unsplit", "early-success", "split-success")))
    return order, left_shape, right_shape


def _run(shape: str, directory: str):
    if shape == "unsplit":
        artifacts = create_scenario_artifacts(FakeScenario.FULLY_PROVED, directory)
    else:
        artifacts = create_scenario_artifacts(
            FakeScenario.RESULT_DEPENDENT_SPLIT_TREES,
            directory,
            split_variant=shape,
        )
    return normalize_artifacts(artifacts)


# Feature: spark-creusot-controlled-benchmark, Property 18: Goal identity is deterministic for unchanged verification inputs
# **Validates: Requirements 15.1, 15.2**
@settings(max_examples=100)
@given(case=root_orders_and_tree_shapes())
def test_goal_identity_is_deterministic_for_unchanged_verification_inputs(
    case: tuple[tuple[int, int], str, str],
) -> None:
    order, left_shape, right_shape = case
    with TemporaryDirectory() as directory:
        left = _run(left_shape, f"{directory}/left")
        right = _run(right_shape, f"{directory}/right")

    left = left.model_copy(update={"root_goals": tuple(left.root_goals[index] for index in order)})
    reverse_order = tuple(reversed(order))
    right = right.model_copy(
        update={"root_goals": tuple(right.root_goals[index] for index in reverse_order)}
    )
    mapping = fake_rule("property-18-goal-outcomes")
    left_goals = collect_goals(left, outcome_mapping=mapping)
    right_goals = collect_goals(right, outcome_mapping=mapping)

    left_by_id = {
        goal.goal_id: (goal.source_location, goal.category) for goal in left_goals.roots
    }
    right_by_id = {
        goal.goal_id: (goal.source_location, goal.category) for goal in right_goals.roots
    }
    diagnostic = diagnose_root_set(
        tuple(left_by_id), tuple(right_by_id), identical_inputs=True
    )

    assert left_by_id == right_by_id
    assert not diagnostic.root_set_changed
    assert not diagnostic.collection_failed
