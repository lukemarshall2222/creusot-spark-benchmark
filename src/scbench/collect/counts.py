"""Proof-goal category, outcome, flow-check, and split-tree counts."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from scbench.adapters.evidence import AttemptTreeNode, PostSplitSubgoal, TransformationNode
from scbench.core import GoalCategory, GoalOutcome, StrictModel, Tool, Unavailable, VersionedRuleRef
from scbench.collect.goals import GoalCollection


class SplittingApplied(StrEnum):
    YES = "yes"
    NO = "no"
    UNDETERMINED = "undetermined"


class GoalCounts(StrictModel):
    proof_goal_total: Unavailable[int]
    by_category: dict[GoalCategory, Unavailable[int]]
    by_outcome: dict[GoalOutcome, Unavailable[int]]
    flow_initialization_check_count: Unavailable[int]
    splitting_applied: SplittingApplied
    pre_split_root_count: Unavailable[int]
    post_split_leaf_count: Unavailable[int]
    configured_counting_stage: str
    reporting_stage_count: Unavailable[int]
    category_mapping: VersionedRuleRef
    aorte_goal_set: Unavailable[frozenset[GoalCategory]]


def _contains_split(nodes: tuple[AttemptTreeNode, ...]) -> bool:
    for node in nodes:
        if isinstance(node, TransformationNode) and (
            "split" in node.name.lower() or any(isinstance(child, PostSplitSubgoal) for child in node.children)
        ):
            return True
        if not hasattr(node, "children"):
            continue
        if _contains_split(node.children):
            return True
    return False


def _leaf_count(nodes: tuple[AttemptTreeNode, ...]) -> int:
    subgoals = [node for node in nodes if isinstance(node, PostSplitSubgoal)]
    if subgoals:
        return sum(_leaf_count(node.children) if any(isinstance(child, PostSplitSubgoal) for child in node.children) else 1 for node in subgoals)
    nested = [node for node in nodes if isinstance(node, TransformationNode)]
    if nested:
        return sum(max(1, _leaf_count(node.children)) for node in nested)
    return 1


def collect_counts(
    run_tool: Tool,
    goals: GoalCollection,
    attempt_trees: dict[str, tuple[AttemptTreeNode, ...]],
    *,
    category_mapping: VersionedRuleRef,
    configured_stage: str = "pre-split",
    aorte_goal_set: frozenset[GoalCategory] | None = None,
    is_aorte_run: bool = False,
) -> GoalCounts:
    mapping_available = bool(goals.roots) and all(root.outcome.state == "value" for root in goals.roots)
    unavailable = Unavailable[int].unavailable("goal-outcome-mapping-failed")
    if mapping_available:
        total = Unavailable.with_value(len(goals.roots))
        raw_categories = {category: 0 for category in GoalCategory}
        raw_outcomes = {outcome: 0 for outcome in GoalOutcome}
        for root in goals.roots:
            raw_categories[root.category] += 1
            assert root.outcome.value is not None
            raw_outcomes[root.outcome.value] += 1
        category_counts: dict[GoalCategory, Unavailable[int]] = {}
        for category, count in raw_categories.items():
            if run_tool == Tool.CREUSOT and category in {GoalCategory.FLOW, GoalCategory.INITIALIZATION}:
                category_counts[category] = Unavailable.not_applicable("spark-only-category")
            else:
                category_counts[category] = Unavailable.with_value(count)
        outcome_counts = {key: Unavailable.with_value(value) for key, value in raw_outcomes.items()}
    else:
        total = unavailable
        category_counts = {
            category: (
                Unavailable.not_applicable("spark-only-category")
                if run_tool == Tool.CREUSOT and category in {GoalCategory.FLOW, GoalCategory.INITIALIZATION}
                else Unavailable.unavailable("goal-outcome-mapping-failed")
            )
            for category in GoalCategory
        }
        outcome_counts = {
            outcome: Unavailable.unavailable("goal-outcome-mapping-failed") for outcome in GoalOutcome
        }

    if run_tool == Tool.CREUSOT:
        check_count = Unavailable.not_applicable("spark-flow-analysis-only")
    elif goals.checks:
        check_count = Unavailable.with_value(len(goals.checks))
    else:
        check_count = Unavailable.unavailable("missing-flow-analysis-results")

    split_values = [_contains_split(nodes) for nodes in attempt_trees.values()]
    splitting = SplittingApplied.YES if any(split_values) else SplittingApplied.NO
    pre_count = Unavailable.with_value(len(goals.roots)) if goals.roots else unavailable
    post_value = sum(_leaf_count(attempt_trees.get(root.adapter_goal_id, ())) for root in goals.roots)
    post_count = Unavailable.with_value(post_value) if goals.roots else unavailable
    selected = post_count if configured_stage == "post-split" else pre_count
    if is_aorte_run:
        recorded_aorte = (
            Unavailable.with_value(aorte_goal_set)
            if aorte_goal_set is not None
            else Unavailable.unavailable("missing-aorte-goal-set")
        )
    else:
        recorded_aorte = Unavailable.not_applicable("not-an-aorte-run")
    return GoalCounts(
        proof_goal_total=total,
        by_category=category_counts,
        by_outcome=outcome_counts,
        flow_initialization_check_count=check_count,
        splitting_applied=splitting,
        pre_split_root_count=pre_count,
        post_split_leaf_count=post_count,
        configured_counting_stage=configured_stage,
        reporting_stage_count=selected,
        category_mapping=category_mapping,
        aorte_goal_set=recorded_aorte,
    )
