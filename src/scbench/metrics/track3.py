"""Track 3 results partitioned by Property_Level and Integer_Semantics."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field

from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    GoalOutcome,
    Hash,
    IntegerSemantics,
    PropertyLevel,
    StrictModel,
    TaskOutcome,
    Tool,
    UtcInstant,
)
from scbench.metrics.framework import DerivedMetricRecord

TRACK3_FUNCTION_VERSION = "track3-per-level-v1"


class Track3Availability(StrEnum):
    RESULT = "result"
    NO_ELIGIBLE_RUN = "no eligible Run"


class Track3RunInput(StrictModel):
    source_record_id: UUID
    correction_ids: tuple[UUID, ...] = ()
    write_sequence: int = Field(ge=1)
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    tool: Tool
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    integer_semantics: IntegerSemantics
    headline_eligible: bool
    task_outcome: TaskOutcome | None
    root_goals: tuple[dict[str, Any], ...]
    times: dict[str, Any] = Field(default_factory=dict)

    def grouping_key(self) -> tuple[Any, ...]:
        return (
            self.task_id,
            self.task_version,
            self.tool,
            self.experimental_condition,
            self.property_level,
            self.integer_semantics,
        )


class Track3ResultValue(StrictModel):
    availability: Track3Availability
    task_outcome: TaskOutcome | None = None
    goal_total: int = Field(ge=0)
    counts_by_category: dict[GoalCategory, int]
    counts_by_outcome: dict[GoalOutcome, int]
    counts_by_category_and_outcome: dict[str, int]
    times: dict[str, Any]


def _value(run: Track3RunInput | None) -> Track3ResultValue:
    if run is None:
        return Track3ResultValue(
            availability=Track3Availability.NO_ELIGIBLE_RUN,
            goal_total=0,
            counts_by_category={category: 0 for category in GoalCategory},
            counts_by_outcome={outcome: 0 for outcome in GoalOutcome},
            counts_by_category_and_outcome={},
            times={},
        )
    categories: Counter[GoalCategory] = Counter()
    outcomes: Counter[GoalOutcome] = Counter()
    cross: Counter[str] = Counter()
    for row in run.root_goals:
        category = GoalCategory(str(row["category"]))
        outcome = GoalOutcome(str(row["outcome"]))
        categories[category] += 1
        outcomes[outcome] += 1
        cross[f"{category.value}|{outcome.value}"] += 1
    return Track3ResultValue(
        availability=Track3Availability.RESULT,
        task_outcome=run.task_outcome,
        goal_total=len(run.root_goals),
        counts_by_category={category: categories[category] for category in GoalCategory},
        counts_by_outcome={outcome: outcomes[outcome] for outcome in GoalOutcome},
        counts_by_category_and_outcome=dict(sorted(cross.items())),
        times=run.times,
    )


def derive_track3_results(
    runs: Iterable[Track3RunInput],
    *,
    expected_keys: Iterable[
        tuple[str, str, Tool, ExperimentalCondition, PropertyLevel, IntegerSemantics]
    ] = (),
    configuration_version: str,
    configuration_hash: Hash,
    generated_at_utc: UtcInstant,
) -> tuple[DerivedMetricRecord, ...]:
    """Select one earliest eligible Run for each fully partitioned row."""

    all_runs = tuple(runs)
    grouped: dict[tuple[Any, ...], list[Track3RunInput]] = {}
    for run in all_runs:
        grouped.setdefault(run.grouping_key(), []).append(run)
    keys = set(grouped) | set(expected_keys)
    output: list[DerivedMetricRecord] = []
    for key in sorted(keys, key=lambda item: tuple(str(value) for value in item)):
        candidates = sorted(grouped.get(key, ()), key=lambda item: item.write_sequence)
        selected = next((run for run in candidates if run.headline_eligible), None)
        task_id, task_version, tool, condition, property_level, integer_semantics = key
        source_ids = (selected.source_record_id,) if selected is not None else tuple(
            run.source_record_id for run in candidates
        )
        corrections = () if selected is None else tuple(dict.fromkeys(selected.correction_ids))
        result = _value(selected)
        output.append(
            DerivedMetricRecord(
                metric_name="track3_result",
                function_name="derive_track3_results",
                function_version=TRACK3_FUNCTION_VERSION,
                dimensions={
                    "task_id": task_id,
                    "task_version": task_version,
                    "tool": tool.value,
                    "experimental_condition": condition.value,
                    "property_level": property_level.value,
                    "integer_semantics": integer_semantics.value,
                },
                value=result,
                unit="Proof_Goals and milliseconds",
                denominator=result.goal_total,
                unavailable_counts={"eligible_runs": int(selected is None)},
                source_record_ids=source_ids,
                applied_correction_ids=corrections,
                configuration_version=configuration_version,
                configuration_hash=configuration_hash,
                selection_predicate=(
                    "earliest Headline_Eligible Track 3 Run within one Tool, condition, "
                    "Property_Level, and Integer_Semantics"
                ),
                unit_of_observation="Task version × Tool × Experimental Condition × Property Level × Integer Semantics",
                generated_at_utc=generated_at_utc,
            )
        )
    return tuple(output)
