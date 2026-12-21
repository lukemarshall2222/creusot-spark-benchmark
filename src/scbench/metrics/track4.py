"""Track 4 annotation density and AoRTE proved-fraction metrics."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from scbench.core import (
    GoalCategory,
    GoalOutcome,
    Hash,
    LineClass,
    StrictModel,
    Unavailable,
    UtcInstant,
)
from scbench.metrics.framework import DerivedMetricRecord, MetricFraction, safe_fraction
from scbench.source.models import LineRecord

TRACK4_FUNCTION_VERSION = "track4-metrics-v1"
ANNOTATION_CLASSES = (
    LineClass.SPECIFICATION,
    LineClass.FLOW_CONTRACT,
    LineClass.PROOF_ANNOTATION,
)


class AnnotationDensityEntry(StrictModel):
    subset: str
    density_per_1000_executable_lines: MetricFraction


class GoalProvedFraction(StrictModel):
    category: GoalCategory | None
    outcomes: dict[GoalOutcome, int]
    total: int
    proved_fraction: MetricFraction


class Track4MetricValue(StrictModel):
    annotation_densities: tuple[AnnotationDensityEntry, ...]
    proved_by_category: tuple[GoalProvedFraction, ...]
    proved_for_aorte_set: GoalProvedFraction
    aorte_goal_set: Unavailable[frozenset[GoalCategory]]


def _density_entries(
    lines: tuple[LineRecord, ...], *, origin_available: bool
) -> tuple[AnnotationDensityEntry, ...]:
    executable = sum(line.final_class == LineClass.EXECUTABLE_CODE for line in lines)
    annotations = tuple(line for line in lines if line.final_class in ANNOTATION_CLASSES)
    values: list[tuple[str, int]] = [("total", len(annotations))]
    values.extend(
        (f"line_class:{line_class.value}", sum(line.final_class == line_class for line in annotations))
        for line_class in ANNOTATION_CLASSES
    )
    output = [
        AnnotationDensityEntry(
            subset=name,
            density_per_1000_executable_lines=safe_fraction(
                numerator,
                executable,
                scale=1000,
                zero_reason="zero-executable-line-denominator",
            ),
        )
        for name, numerator in values
    ]
    for origin in ("copied", "participant"):
        numerator = sum(line.origin == origin for line in annotations)
        fraction = (
            safe_fraction(
                numerator,
                executable,
                scale=1000,
                zero_reason="zero-executable-line-denominator",
            )
            if origin_available
            else MetricFraction(
                numerator=numerator,
                denominator=executable,
                value=Unavailable.unavailable("missing-frozen-specification-origin"),
            )
        )
        output.append(
            AnnotationDensityEntry(
                subset=f"origin:{origin}",
                density_per_1000_executable_lines=fraction,
            )
        )
    return tuple(output)


def _goal_fraction(
    rows: tuple[Mapping[str, Any], ...],
    category: GoalCategory | None,
    *,
    unavailable_reason: str | None = None,
) -> GoalProvedFraction:
    outcomes: Counter[GoalOutcome] = Counter()
    for row in rows:
        outcomes[GoalOutcome(str(row["outcome"]))] += 1
    total = len(rows)
    if unavailable_reason is not None:
        fraction = MetricFraction(
            numerator=outcomes[GoalOutcome.PROVED],
            denominator=total,
            value=Unavailable.unavailable(unavailable_reason),
        )
    else:
        fraction = safe_fraction(outcomes[GoalOutcome.PROVED], total)
    return GoalProvedFraction(
        category=category,
        outcomes={outcome: outcomes[outcome] for outcome in GoalOutcome},
        total=total,
        proved_fraction=fraction,
    )


def derive_track4_metrics(
    root_goals: Iterable[Mapping[str, Any]],
    lines: Iterable[LineRecord],
    *,
    aorte_goal_set: frozenset[GoalCategory] | None,
    origin_available: bool = True,
    source_record_id: UUID,
    correction_ids: tuple[UUID, ...],
    dimensions: dict[str, str | int | bool | None],
    configuration_version: str,
    configuration_hash: Hash,
    generated_at_utc: UtcInstant,
) -> DerivedMetricRecord:
    """Compute required Track 4 formulas, excluding flow/initialization checks."""

    line_values = tuple(lines)
    goal_values = tuple(
        row
        for row in root_goals
        if GoalCategory(str(row["category"]))
        not in {GoalCategory.FLOW, GoalCategory.INITIALIZATION}
    )
    runtime_rows = tuple(
        row for row in goal_values if GoalCategory(str(row["category"])) == GoalCategory.RUNTIME_CHECK
    )
    by_category: list[GoalProvedFraction] = [
        _goal_fraction(runtime_rows, GoalCategory.RUNTIME_CHECK)
    ]
    if aorte_goal_set is None:
        possible = tuple(
            category
            for category in GoalCategory
            if category not in {
                GoalCategory.RUNTIME_CHECK,
                GoalCategory.FLOW,
                GoalCategory.INITIALIZATION,
            }
        )
        by_category.extend(
            _goal_fraction((), category, unavailable_reason="missing-aorte-goal-set")
            for category in possible
        )
        whole = _goal_fraction((), None, unavailable_reason="missing-aorte-goal-set")
        recorded_set = Unavailable[frozenset[GoalCategory]].unavailable("missing-aorte-goal-set")
    else:
        categories = tuple(
            sorted(
                aorte_goal_set - {GoalCategory.RUNTIME_CHECK, GoalCategory.FLOW, GoalCategory.INITIALIZATION},
                key=lambda category: category.value,
            )
        )
        for category in categories:
            rows = tuple(
                row for row in goal_values if GoalCategory(str(row["category"])) == category
            )
            by_category.append(_goal_fraction(rows, category))
        set_rows = tuple(
            row for row in goal_values if GoalCategory(str(row["category"])) in aorte_goal_set
        )
        whole = _goal_fraction(set_rows, None)
        recorded_set = Unavailable.with_value(aorte_goal_set)
    value = Track4MetricValue(
        annotation_densities=_density_entries(line_values, origin_available=origin_available),
        proved_by_category=tuple(by_category),
        proved_for_aorte_set=whole,
        aorte_goal_set=recorded_set,
    )
    unavailable = sum(
        entry.density_per_1000_executable_lines.value.state != "value"
        for entry in value.annotation_densities
    ) + sum(
        entry.proved_fraction.value.state != "value"
        for entry in (*value.proved_by_category, value.proved_for_aorte_set)
    )
    return DerivedMetricRecord(
        metric_name="track4_metrics",
        function_name="derive_track4_metrics",
        function_version=TRACK4_FUNCTION_VERSION,
        dimensions=dimensions,
        value=value,
        unit="annotations per 1,000 executable lines and proved fraction",
        unavailable_counts={"formula_values": unavailable},
        source_record_ids=(source_record_id,),
        applied_correction_ids=tuple(dict.fromkeys(correction_ids)),
        configuration_version=configuration_version,
        configuration_hash=configuration_hash,
        selection_predicate=(
            "Track 4 Run; Annotation_Lines by required class/origin; root goals in configured "
            "AoRTE set; SPARK flow and initialization excluded"
        ),
        unit_of_observation="Run_Record",
        generated_at_utc=generated_at_utc,
    )
