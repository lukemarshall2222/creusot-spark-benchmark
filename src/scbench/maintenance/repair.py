"""UTC repair clock and deterministic first-qualifying-Run selection."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import StrEnum
from uuid import UUID

from pydantic import Field, model_validator

from scbench.core import (
    ExperimentalCondition,
    GoalOutcome,
    Hash,
    PropertyLevel,
    StrictModel,
    TaskOutcome,
    Tool,
    Unavailable,
    UtcInstant,
)
from scbench.maintenance.deltas import DiffLineCounts, MaintenanceFlowCheck


class RepairRunGoal(StrictModel):
    goal_id: str = Field(min_length=1)
    outcome: GoalOutcome


class RepairRunObservation(StrictModel):
    run_record_id: UUID
    write_sequence: int = Field(ge=1)
    commit: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    tool: Tool
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    started_at_utc: UtcInstant
    ended_at_utc: UtcInstant
    task_outcome: TaskOutcome | None = None
    headline_eligible: bool
    participant_invocation: bool
    specification_hash: Hash | None = None
    goals: tuple[RepairRunGoal, ...] = ()
    flow_checks: tuple[MaintenanceFlowCheck, ...] = ()

    @model_validator(mode="after")
    def ordered_timestamps(self) -> "RepairRunObservation":
        if self.ended_at_utc.root < self.started_at_utc.root:
            raise ValueError("Repair Run cannot end before it starts")
        return self


class RepairStatus(StrEnum):
    IN_PROGRESS = "repair-in-progress"
    REPAIRED = "repaired"
    UNREPAIRED = "unrepaired"


class SpecificationHashChanges(StrictModel):
    differs_from_post_change: Unavailable[bool]
    differs_from_pre_change: Unavailable[bool]


class UnresolvedRepairState(StrictModel):
    goal_ids: Unavailable[tuple[str, ...]]
    goal_count: Unavailable[int]
    failing_flow_checks: Unavailable[int]
    source_run_record_id: UUID | None = None


class RepairSelection(StrictModel):
    status: RepairStatus
    repaired_commit: str | None = None
    repaired_run_record_id: UUID | None = None
    elapsed_time_ms: int = Field(ge=0)
    verifier_invocations: int = Field(ge=0)
    repair_line_counts: DiffLineCounts | None = None
    specification_hash_changes: SpecificationHashChanges | None = None
    unresolved: UnresolvedRepairState | None = None
    deadline_utc: UtcInstant

    @model_validator(mode="after")
    def consistent_status(self) -> "RepairSelection":
        if self.status == RepairStatus.REPAIRED:
            if (
                self.repaired_commit is None
                or self.repaired_run_record_id is None
                or self.repair_line_counts is None
                or self.specification_hash_changes is None
                or self.unresolved is not None
            ):
                raise ValueError("repaired state requires commit, Run, lines and hash comparisons")
        elif self.repaired_commit is not None or self.repaired_run_record_id is not None:
            raise ValueError("only repaired state may identify a repaired commit or Run")
        if self.status == RepairStatus.UNREPAIRED and self.unresolved is None:
            raise ValueError("unrepaired state requires unresolved-goal evidence")
        if self.status == RepairStatus.IN_PROGRESS and self.unresolved is not None:
            raise ValueError("in-progress state cannot finalize unresolved goals")
        return self


AncestryCheck = Callable[[str, str], bool]
RepairDiff = Callable[[str, str], DiffLineCounts]


def _milliseconds(value: UtcInstant) -> int:
    return int(value.root.timestamp() * 1_000)


def _hash_change(repaired: Hash | None, compared: Hash | None, label: str) -> Unavailable[bool]:
    if repaired is None:
        return Unavailable[bool].unavailable("missing-repaired-specification-hash")
    if compared is None:
        return Unavailable[bool].unavailable(f"missing-{label}-specification-hash")
    return Unavailable.with_value(repaired != compared)


def select_repair(
    runs: Iterable[RepairRunObservation],
    *,
    post_change_commit: str,
    post_change_recorded_at_utc: UtcInstant,
    repair_time_budget_ms: int,
    tool: Tool,
    experimental_condition: ExperimentalCondition,
    property_level: PropertyLevel,
    now_utc: UtcInstant,
    is_ancestor: AncestryCheck,
    classify_repair_diff: RepairDiff,
    pre_change_specification_hash: Hash | None,
    post_change_specification_hash: Hash | None,
) -> RepairSelection:
    """Choose the first qualifying descendant before a strict UTC deadline."""

    if isinstance(repair_time_budget_ms, bool) or repair_time_budget_ms < 0:
        raise ValueError("Repair time budget must be a nonnegative integer")
    recorded_ms = _milliseconds(post_change_recorded_at_utc)
    # Build the UTC deadline without float conversion, preserving millisecond precision.
    from datetime import timedelta

    deadline_utc = UtcInstant(post_change_recorded_at_utc.root + timedelta(milliseconds=repair_time_budget_ms))

    applicable = tuple(
        run
        for run in runs
        if run.tool == tool
        and run.experimental_condition == experimental_condition
        and run.property_level == property_level
        and run.started_at_utc.root >= post_change_recorded_at_utc.root
        and is_ancestor(post_change_commit, run.commit)
    )
    qualifying = tuple(
        run
        for run in applicable
        if run.ended_at_utc.root < deadline_utc.root
        and run.task_outcome == TaskOutcome.FULLY_VERIFIED
        and run.headline_eligible
    )
    selected = min(
        qualifying,
        key=lambda run: (run.ended_at_utc.root, run.write_sequence),
        default=None,
    )
    if selected is not None:
        invocations = sum(
            run.participant_invocation
            and (
                run.ended_at_utc.root < selected.ended_at_utc.root
                or (
                    run.ended_at_utc.root == selected.ended_at_utc.root
                    and run.write_sequence <= selected.write_sequence
                )
            )
            for run in applicable
        )
        return RepairSelection(
            status=RepairStatus.REPAIRED,
            repaired_commit=selected.commit,
            repaired_run_record_id=selected.run_record_id,
            elapsed_time_ms=_milliseconds(selected.ended_at_utc) - recorded_ms,
            verifier_invocations=invocations,
            repair_line_counts=classify_repair_diff(post_change_commit, selected.commit),
            specification_hash_changes=SpecificationHashChanges(
                differs_from_post_change=_hash_change(
                    selected.specification_hash, post_change_specification_hash, "post-change"
                ),
                differs_from_pre_change=_hash_change(
                    selected.specification_hash, pre_change_specification_hash, "pre-change"
                ),
            ),
            deadline_utc=deadline_utc,
        )

    if now_utc.root < deadline_utc.root:
        return RepairSelection(
            status=RepairStatus.IN_PROGRESS,
            elapsed_time_ms=max(0, _milliseconds(now_utc) - recorded_ms),
            verifier_invocations=sum(run.participant_invocation for run in applicable),
            deadline_utc=deadline_utc,
        )

    outcome_runs = tuple(
        run
        for run in applicable
        if run.ended_at_utc.root < deadline_utc.root and run.task_outcome is not None
    )
    latest = max(
        outcome_runs,
        key=lambda run: (run.ended_at_utc.root, run.write_sequence),
        default=None,
    )
    if latest is None:
        unresolved = UnresolvedRepairState(
            goal_ids=Unavailable[tuple[str, ...]].unavailable("no-outcome-before-deadline"),
            goal_count=Unavailable[int].unavailable("no-outcome-before-deadline"),
            failing_flow_checks=(
                Unavailable[int].unavailable("no-outcome-before-deadline")
                if tool == Tool.GNATPROVE
                else Unavailable[int].not_applicable("not-SPARK")
            ),
        )
    else:
        identifiers = tuple(
            sorted(goal.goal_id for goal in latest.goals if goal.outcome != GoalOutcome.PROVED)
        )
        unresolved = UnresolvedRepairState(
            goal_ids=Unavailable.with_value(identifiers),
            goal_count=Unavailable.with_value(len(identifiers)),
            failing_flow_checks=(
                Unavailable.with_value(sum(item.failed for item in latest.flow_checks))
                if tool == Tool.GNATPROVE
                else Unavailable[int].not_applicable("not-SPARK")
            ),
            source_run_record_id=latest.run_record_id,
        )
    return RepairSelection(
        status=RepairStatus.UNREPAIRED,
        elapsed_time_ms=repair_time_budget_ms,
        verifier_invocations=sum(
            run.participant_invocation and run.ended_at_utc.root < deadline_utc.root
            for run in applicable
        ),
        unresolved=unresolved,
        deadline_utc=deadline_utc,
    )
