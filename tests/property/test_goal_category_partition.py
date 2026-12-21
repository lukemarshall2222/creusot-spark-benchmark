from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import EvidenceValue, PostSplitSubgoal, TransformationNode
from scbench.adapters.fake.common import fake_hash, fake_rule, provenance
from scbench.collect import GoalCollection, RootGoalRecord, SplittingApplied, collect_counts
from scbench.core import GoalCategory, GoalOutcome, SourceLocation, Tool, Unavailable


@st.composite
def categorized_roots(draw: st.DrawFn) -> tuple[Tool, list[GoalCategory], list[int], str]:
    tool = draw(st.sampled_from(list(Tool)))
    categories = draw(
        st.lists(st.sampled_from(list(GoalCategory)), min_size=1, max_size=20)
    )
    if tool == Tool.CREUSOT:
        categories = [
            GoalCategory.UNCATEGORIZED
            if category in {GoalCategory.FLOW, GoalCategory.INITIALIZATION}
            else category
            for category in categories
        ]
    leaf_counts = draw(
        st.lists(
            st.integers(min_value=0, max_value=4),
            min_size=len(categories),
            max_size=len(categories),
        )
    )
    stage = draw(st.sampled_from(("pre-split", "post-split")))
    return tool, categories, leaf_counts, stage


def _tree(root_index: int, leaf_count: int):
    if leaf_count == 0:
        return ()
    path = "generated/property-19"
    children = tuple(
        PostSplitSubgoal(
            node_id=f"leaf-{root_index}-{leaf_index}",
            normalized_fingerprint=fake_hash(f"leaf:{root_index}:{leaf_index}"),
            deterministic_sibling_index=leaf_index,
            outcome=EvidenceValue(
                value=Unavailable.with_value(GoalOutcome.PROVED),
                **provenance(path, "property-19-outcome"),
            ),
            children=(),
            **provenance(path, "property-19-tree"),
        )
        for leaf_index in range(leaf_count)
    )
    return (
        TransformationNode(
            node_id=f"split-{root_index}",
            name="split_goal_wp",
            origin="automatic-strategy",
            deterministic_sibling_index=0,
            children=children,
            **provenance(path, "property-19-tree"),
        ),
    )


# Feature: spark-creusot-controlled-benchmark, Property 19: Goal categories form a complete partition
# **Validates: Requirements 16.1, 16.2, 16.3, 16.4**
@settings(max_examples=100)
@given(case=categorized_roots())
def test_goal_categories_form_a_complete_partition(
    case: tuple[Tool, list[GoalCategory], list[int], str],
) -> None:
    tool, categories, leaf_counts, stage = case
    location = SourceLocation(repo_path="src/task.toy", line=1)
    roots = tuple(
        RootGoalRecord(
            goal_id=f"goal-{index}",
            adapter_goal_id=f"adapter-goal-{index}",
            source_location=location.model_copy(update={"line": index + 1}),
            frontend_label=category.value,
            category=category,
            outcome=Unavailable.with_value(GoalOutcome.PROVED),
            normalized_root_fingerprint=fake_hash(f"root:{index}").hex,
        )
        for index, category in enumerate(categories)
    )
    goals = GoalCollection(
        roots=roots,
        checks=(),
        goal_outcome_mapping=fake_rule("property-19-outcomes"),
        failures=(),
    )
    trees = {
        root.adapter_goal_id: _tree(index, leaf_counts[index])
        for index, root in enumerate(roots)
    }

    counts = collect_counts(
        tool,
        goals,
        trees,
        category_mapping=fake_rule("property-19-categories"),
        configured_stage=stage,
    )

    assert counts.proof_goal_total.value == len(roots)
    applicable_counts = [
        value.value for value in counts.by_category.values() if value.state == "value"
    ]
    assert sum(applicable_counts) == len(roots)
    for category in GoalCategory:
        value = counts.by_category[category]
        if tool == Tool.CREUSOT and category in {
            GoalCategory.FLOW,
            GoalCategory.INITIALIZATION,
        }:
            assert value.state == "not_applicable"
        else:
            assert value.value == categories.count(category)

    expected_leaves = sum(value if value else 1 for value in leaf_counts)
    assert counts.pre_split_root_count.value == len(roots)
    assert counts.post_split_leaf_count.value == expected_leaves
    assert counts.splitting_applied == (
        SplittingApplied.YES if any(leaf_counts) else SplittingApplied.NO
    )
    expected_reporting = expected_leaves if stage == "post-split" else len(roots)
    assert counts.reporting_stage_count.value == expected_reporting
