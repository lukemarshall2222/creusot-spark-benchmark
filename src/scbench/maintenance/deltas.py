"""Goal-delta partitions and version-control diff line classification."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Literal

from pydantic import Field, model_validator

from scbench.core import (
    GoalOutcome,
    LineClass,
    RunStatus,
    StrictModel,
    Tool,
    Unavailable,
    VersionedRuleRef,
)
from scbench.matching import (
    GoalDescriptor,
    GoalLineMap,
    GoalMatchSet,
    GoalMatchingRules,
    match_goals,
)
from scbench.source.models import LineClassificationReport


class MaintenanceGoal(StrictModel):
    descriptor: GoalDescriptor
    outcome: GoalOutcome


class MaintenanceFlowCheck(StrictModel):
    check_id: str = Field(min_length=1)
    failed: bool


class GoalDeltaPartition(StrictModel):
    broken_goal_ids: tuple[str, ...]
    new_proved_goal_ids: tuple[str, ...]
    new_not_proved_goal_ids: tuple[str, ...]
    removed_goal_ids: tuple[str, ...]

    @model_validator(mode="after")
    def disjoint(self) -> "GoalDeltaPartition":
        groups = (
            set(self.broken_goal_ids),
            set(self.new_proved_goal_ids),
            set(self.new_not_proved_goal_ids),
            set(self.removed_goal_ids),
        )
        if any(groups[left] & groups[right] for left in range(4) for right in range(left + 1, 4)):
            raise ValueError("Change_Request goal-delta partitions must be disjoint")
        return self


class GoalDeltaCounts(StrictModel):
    broken_goals: Unavailable[int]
    new_proved_goals: Unavailable[int]
    new_not_proved_goals: Unavailable[int]
    removed_goals: Unavailable[int]
    failing_flow_checks: Unavailable[int]
    matching_rule: VersionedRuleRef
    match_set: GoalMatchSet | None = None
    partition: GoalDeltaPartition | None = None


class PostChangeGoalEvidence(StrictModel):
    run_status: RunStatus
    has_task_outcome: bool
    collection_failed: bool = False
    goals: tuple[MaintenanceGoal, ...] = ()
    flow_checks: tuple[MaintenanceFlowCheck, ...] = ()


def _unavailable_goal_deltas(reason: str, rule: VersionedRuleRef) -> GoalDeltaCounts:
    value = Unavailable[int].unavailable(reason)
    return GoalDeltaCounts(
        broken_goals=value,
        new_proved_goals=value,
        new_not_proved_goals=value,
        removed_goals=value,
        failing_flow_checks=value,
        matching_rule=rule,
    )


def derive_goal_deltas(
    pre_change_goals: Iterable[MaintenanceGoal],
    post_change: PostChangeGoalEvidence,
    rules: GoalMatchingRules,
    *,
    tool: Tool,
    pre_change_flow_checks: Iterable[MaintenanceFlowCheck] = (),
    change_diff_map: GoalLineMap | None = None,
) -> GoalDeltaCounts:
    """Match root goals once and construct the exact Requirement 42.3 partitions."""

    if post_change.run_status in {RunStatus.TOOL_ERROR, RunStatus.RUN_TIMEOUT}:
        return _unavailable_goal_deltas(post_change.run_status.value, rules.rule)
    if post_change.collection_failed:
        return _unavailable_goal_deltas("collection-failed", rules.rule)
    if not post_change.has_task_outcome:
        return _unavailable_goal_deltas("no-task-outcome", rules.rule)

    pre_values = tuple(pre_change_goals)
    post_values = tuple(post_change.goals)
    pre_by_id = {item.descriptor.goal_id: item for item in pre_values}
    post_by_id = {item.descriptor.goal_id: item for item in post_values}
    if len(pre_by_id) != len(pre_values) or len(post_by_id) != len(post_values):
        raise ValueError("goal IDs must be unique in each maintenance Run")
    matched = match_goals(
        (item.descriptor for item in pre_values),
        (item.descriptor for item in post_values),
        rules,
        change_diff_map=change_diff_map,
    )
    broken = tuple(
        sorted(
            pair.candidate_goal_id
            for pair in matched.pairs
            if post_by_id[pair.candidate_goal_id].outcome != GoalOutcome.PROVED
        )
    )
    new_proved = tuple(
        sorted(
            identifier
            for identifier in matched.unmatched_candidate_goal_ids
            if post_by_id[identifier].outcome == GoalOutcome.PROVED
        )
    )
    new_not_proved = tuple(
        sorted(
            identifier
            for identifier in matched.unmatched_candidate_goal_ids
            if post_by_id[identifier].outcome != GoalOutcome.PROVED
        )
    )
    removed = tuple(sorted(matched.unmatched_base_goal_ids))
    partition = GoalDeltaPartition(
        broken_goal_ids=broken,
        new_proved_goal_ids=new_proved,
        new_not_proved_goal_ids=new_not_proved,
        removed_goal_ids=removed,
    )

    if tool == Tool.GNATPROVE:
        pre_flow_ids = {item.check_id for item in pre_change_flow_checks}
        failing_flow = sum(
            item.check_id in pre_flow_ids and item.failed for item in post_change.flow_checks
        )
        flow_value = Unavailable.with_value(failing_flow)
    else:
        flow_value = Unavailable[int].not_applicable(
            "not-SPARK", "flow and initialization checks apply only to SPARK"
        )
    return GoalDeltaCounts(
        broken_goals=Unavailable.with_value(len(broken)),
        new_proved_goals=Unavailable.with_value(len(new_proved)),
        new_not_proved_goals=Unavailable.with_value(len(new_not_proved)),
        removed_goals=Unavailable.with_value(len(removed)),
        failing_flow_checks=flow_value,
        matching_rule=rules.rule,
        match_set=matched,
        partition=partition,
    )


class DiffLine(StrictModel):
    side: Literal["deleted", "added"]
    file: str = Field(min_length=1)
    line: int = Field(ge=1)
    text: str


class DiffLineCounts(StrictModel):
    added_by_class: dict[LineClass, int]
    deleted_by_class: dict[LineClass, int]
    added_blank: int = Field(default=0, ge=0)
    deleted_blank: int = Field(default=0, ge=0)
    added_comment_only: int = Field(default=0, ge=0)
    deleted_comment_only: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def complete_classes(self) -> "DiffLineCounts":
        expected = set(LineClass)
        if set(self.added_by_class) != expected or set(self.deleted_by_class) != expected:
            raise ValueError("diff counts must contain every Line_Class")
        if any(value < 0 for value in (*self.added_by_class.values(), *self.deleted_by_class.values())):
            raise ValueError("diff line counts cannot be negative")
        return self


def _comment_only(text: str, markers: tuple[str, ...]) -> bool:
    stripped = text.strip()
    return bool(stripped) and any(stripped.startswith(marker) for marker in markers)


def classify_diff_lines(
    lines: Iterable[DiffLine],
    *,
    pre_change: LineClassificationReport,
    post_change: LineClassificationReport,
    comment_markers: tuple[str, ...] = ("#", "//", "--", "/*", "*", "*/"),
) -> DiffLineCounts:
    """Classify deletions from pre-change evidence and additions from post-change evidence."""

    pre = {(item.file, item.line): item.final_class for item in pre_change.lines}
    post = {(item.file, item.line): item.final_class for item in post_change.lines}
    added: Counter[LineClass] = Counter({item: 0 for item in LineClass})
    deleted: Counter[LineClass] = Counter({item: 0 for item in LineClass})
    blank = {"added": 0, "deleted": 0}
    comments = {"added": 0, "deleted": 0}
    for item in lines:
        if not item.text.strip():
            blank[item.side] += 1
            continue
        if _comment_only(item.text, comment_markers):
            comments[item.side] += 1
            continue
        lookup = pre if item.side == "deleted" else post
        try:
            line_class = lookup[(item.file, item.line)]
        except KeyError as error:
            source = "pre-change" if item.side == "deleted" else "post-change"
            raise ValueError(
                f"{source} classification missing for {item.file}:{item.line}"
            ) from error
        (deleted if item.side == "deleted" else added)[line_class] += 1
    return DiffLineCounts(
        added_by_class={item: added[item] for item in LineClass},
        deleted_by_class={item: deleted[item] for item in LineClass},
        added_blank=blank["added"],
        deleted_blank=blank["deleted"],
        added_comment_only=comments["added"],
        deleted_comment_only=comments["deleted"],
    )
