"""Track-specific report sections assembled without cross-condition pooling."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from pydantic import Field

from scbench.core import ExperimentalCondition, PropertyLevel, StrictModel, Tool, Track
from scbench.reports.builder import ReportRun
from scbench.reports.slice import ConditionSlice


class TrackSection(StrictModel):
    section: str
    experimental_condition: ExperimentalCondition
    rows: tuple[dict[str, Any], ...]
    notes: tuple[str, ...] = ()


class TrackSections(StrictModel):
    track: Track
    experimental_condition: ExperimentalCondition
    sections: tuple[TrackSection, ...]


def _dump(value: Any) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return dict(value)


def _metric_name(value: Any) -> str:
    return str(value.metric_name if hasattr(value, "metric_name") else value.get("metric_name", ""))


def _dimensions(value: Any) -> Mapping[str, Any]:
    return value.dimensions if hasattr(value, "dimensions") else value.get("dimensions", {})


def _rows_for(metrics: tuple[Any, ...], name: str) -> tuple[dict[str, Any], ...]:
    return tuple(_dump(metric) for metric in metrics if _metric_name(metric) == name)


def build_track_sections(
    runs: ConditionSlice[ReportRun],
    *,
    track: Track,
    derived_metrics: Iterable[Any] = (),
    stability_rows: Iterable[Mapping[str, Any]] = (),
    control_replay_rows: Iterable[Mapping[str, Any]] = (),
    maintenance_rows: Iterable[Mapping[str, Any]] = (),
    coverage_matrix: Any | None = None,
    performance_rows: Iterable[Mapping[str, Any]] = (),
) -> TrackSections:
    """Render only the sections required by the requested Track."""

    metrics = tuple(
        metric for metric in derived_metrics
        if _dimensions(metric).get("experimental_condition") in {None, runs.condition, runs.condition.value}
    )
    sections: list[TrackSection] = []
    if track == Track.OWNERSHIP_AND_MUTABLE_BORROWS:
        sections.append(TrackSection(
            section="borrow-reasoning-comparison",
            experimental_condition=runs.condition,
            rows=_rows_for(metrics, "track2_borrow_reasoning"),
        ))
    elif track == Track.MACHINE_ARITHMETIC_AND_CRYPTO:
        rows = _rows_for(metrics, "track3_result")
        ordered = tuple(sorted(
            rows,
            key=lambda row: (
                str(row.get("dimensions", {}).get("property_level", "")),
                str(row.get("dimensions", {}).get("integer_semantics", "")),
                str(row.get("dimensions", {}).get("tool", "")),
            ),
        ))
        sections.append(TrackSection(
            section="property-level-and-integer-semantics",
            experimental_condition=runs.condition,
            rows=ordered,
            notes=("AoRTE and functional correctness are separate tables; Integer_Semantics is stated per row.",),
        ))
    elif track == Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE:
        sections.append(TrackSection(
            section="annotation-density-and-proved-fractions",
            experimental_condition=runs.condition,
            rows=_rows_for(metrics, "track4_metrics"),
        ))
    elif track == Track.PROOF_STABILITY:
        stable = tuple(
            dict(row) for row in stability_rows
            if row.get("experimental_condition") in {None, runs.condition, runs.condition.value}
        )
        controls = tuple(
            dict(row) for row in control_replay_rows
            if row.get("experimental_condition") in {None, runs.condition, runs.condition.value}
        )
        comparable = tuple(row for row in stable if row.get("comparable", True))
        not_comparable = tuple(row for row in (*stable, *controls) if not row.get("comparable", True))
        sections.extend((
            TrackSection(section="stability", experimental_condition=runs.condition, rows=comparable),
            TrackSection(section="control-replay", experimental_condition=runs.condition, rows=controls),
            TrackSection(
                section="not-comparable",
                experimental_condition=runs.condition,
                rows=not_comparable,
                notes=("Control replay failures do not enter stability denominators.",),
            ),
        ))
    elif track == Track.MAINTENANCE:
        rows = tuple(sorted(
            (
                dict(row) for row in maintenance_rows
                if row.get("experimental_condition") in {None, runs.condition, runs.condition.value}
            ),
            key=lambda row: (str(row.get("change_request_id", "")), str(row.get("tool", ""))),
        ))
        sections.append(TrackSection(
            section="maintenance-per-change-request",
            experimental_condition=runs.condition,
            rows=rows,
        ))
    elif track == Track.CONCURRENCY_COVERAGE:
        if coverage_matrix is None:
            matrix_rows: tuple[dict[str, Any], ...] = ()
            exclusions: tuple[dict[str, Any], ...] = ()
        else:
            matrix = _dump(coverage_matrix)
            matrix_rows = tuple(matrix.get("rows", ()))
            exclusions = tuple(matrix.get("excluded", ()))
        sections.extend((
            TrackSection(section="coverage-matrix", experimental_condition=runs.condition, rows=matrix_rows),
            TrackSection(section="full-metric-comparison-exclusions", experimental_condition=runs.condition, rows=exclusions),
        ))
    qualifying_performance = tuple(
        dict(row) for row in performance_rows
        if row.get("experimental_condition") in {runs.condition, runs.condition.value}
    )
    if qualifying_performance:
        sections.append(TrackSection(
            section="performance",
            experimental_condition=runs.condition,
            rows=qualifying_performance,
            notes=("SPARK checks-enabled and checks-suppressed variants remain separate rows; noisy flags are retained.",),
        ))
    return TrackSections(track=track, experimental_condition=runs.condition, sections=tuple(sections))
