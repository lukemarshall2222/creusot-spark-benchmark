"""Correction-ready, condition-scoped per-Track report assembly."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Any, Mapping
from uuid import UUID

from pydantic import Field

from scbench.core import (
    Arm,
    ExperimentalCondition,
    Expressibility,
    InteractiveLabel,
    PropertyLevel,
    StrictModel,
    Tool,
    Track,
    Unavailable,
)
from scbench.metrics.statistics import NumericDistribution, numeric_distribution
from scbench.reports.slice import ConditionSlice


class EnvironmentIdentity(StrictModel):
    image_digest: str
    tool_version: str
    why3_version: str
    solver_identities: tuple[str, ...] = ()

    def key(self) -> str:
        return "|".join((self.image_digest, self.tool_version, self.why3_version, *self.solver_identities))


class ReportRun(StrictModel):
    run_id: UUID
    task_id: str
    task_version: str
    track: Track
    tool: Tool
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    arm: Arm
    interactive_label: InteractiveLabel
    pilot: bool = False
    reproduction: bool = False
    exclusion_reason_codes: tuple[str, ...] = ()
    numeric_metrics: dict[str, Unavailable[Decimal]] = Field(default_factory=dict)
    numeric_units: dict[str, str] = Field(default_factory=dict)
    numeric_observation_units: dict[str, str] = Field(default_factory=dict)
    categorical_metrics: dict[str, str | None] = Field(default_factory=dict)
    environment: EnvironmentIdentity
    configuration_version: str
    escape_hatch_counts: dict[str, int] = Field(default_factory=dict)
    test_vector_exclusion_count: int = Field(default=0, ge=0)

    @property
    def headline_eligible(self) -> bool:
        return not self.exclusion_reason_codes

    @property
    def unscored(self) -> bool:
        return "unscored" in self.exclusion_reason_codes


class CategoryValue(StrictModel):
    count: int = Field(ge=0)
    percentage: Decimal = Field(ge=0, le=100)


class CategoricalDistribution(StrictModel):
    observation_count: int = Field(ge=0)
    omitted_count: int = Field(ge=0)
    categories: dict[str, CategoryValue]


class SharedAxisPlot(StrictModel):
    metric: str
    axis_minimum: Unavailable[Decimal]
    axis_maximum: Unavailable[Decimal]
    observations: dict[Tool, tuple[Decimal, ...]]


class EnvironmentPanel(StrictModel):
    tool: Tool
    environment: EnvironmentIdentity
    run_count: int = Field(ge=0)
    numeric: dict[str, NumericDistribution]
    categorical: dict[str, CategoricalDistribution]


class ArmHeadlineRow(StrictModel):
    arm: Arm
    panels: tuple[EnvironmentPanel, ...]
    plots: tuple[SharedAxisPlot, ...]


class VersionStatement(StrictModel):
    tool: Tool
    environment: EnvironmentIdentity
    configuration_version: str
    run_count: int = Field(ge=0)


class HeadlineTable(StrictModel):
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    pilot: bool
    quantile_method: str
    rows: tuple[ArmHeadlineRow, ...]
    versions: tuple[VersionStatement, ...]


class ExclusionCount(StrictModel):
    reason_code: str
    tool: Tool
    arm: Arm
    count: int = Field(ge=0)


class InteractiveRunRow(StrictModel):
    run_id: UUID
    tool: Tool
    arm: Arm
    label: InteractiveLabel
    unscored: bool


class ToolOutcomeCount(StrictModel):
    tool: Tool
    not_expressible: int = Field(ge=0)
    partially_expressible: int = Field(ge=0)


class TrackReport(StrictModel):
    track: Track
    experimental_condition: ExperimentalCondition
    pilot_report: bool
    headline_tables: tuple[HeadlineTable, ...]
    exclusion_counts: tuple[ExclusionCount, ...]
    interactive_runs: tuple[InteractiveRunRow, ...]
    interactive_left_out_counts: dict[Tool, int]
    escape_hatch_counts: dict[Tool, dict[str, int]]
    test_vector_exclusion_counts: dict[Tool, int]
    expressibility_counts: tuple[ToolOutcomeCount, ...]
    performance_rows: tuple[dict[str, Any], ...]


def _category_distribution(values: tuple[str | None, ...]) -> CategoricalDistribution:
    available = tuple(value for value in values if value is not None)
    counts = Counter(available)
    denominator = len(available)
    return CategoricalDistribution(
        observation_count=denominator,
        omitted_count=len(values) - denominator,
        categories={
            category: CategoryValue(
                count=count,
                percentage=Decimal(count * 100) / Decimal(denominator),
            )
            for category, count in sorted(counts.items())
        } if denominator else {},
    )


def _numeric_for(
    runs: tuple[ReportRun, ...], metric: str, *, quantile_method: str
) -> tuple[NumericDistribution, tuple[Decimal, ...]]:
    observations = tuple(run.numeric_metrics.get(metric) for run in runs)
    values = tuple(
        observation.value
        for observation in observations
        if observation is not None and observation.state == "value" and observation.value is not None
    )
    unit = next((run.numeric_units[metric] for run in runs if metric in run.numeric_units), "value")
    observation_unit = next(
        (run.numeric_observation_units[metric] for run in runs if metric in run.numeric_observation_units),
        "Run",
    )
    return (
        numeric_distribution(
            values,
            omitted_count=len(runs) - len(values),
            quantile_method=quantile_method,
            unit=unit,
            unit_of_observation=observation_unit,
        ),
        values,
    )


def _headline_table(
    scoped: ConditionSlice[ReportRun], property_level: PropertyLevel, *, quantile_method: str, pilot: bool
) -> HeadlineTable:
    eligible = scoped.where(
        lambda run: run.property_level == property_level
        and run.headline_eligible
        and run.interactive_label == InteractiveLabel.FULLY_AUTOMATIC
    )
    numeric_names = sorted({name for run in eligible.runs for name in run.numeric_metrics})
    categorical_names = sorted({name for run in eligible.runs for name in run.categorical_metrics})
    rows: list[ArmHeadlineRow] = []
    versions: Counter[tuple[Tool, str, str]] = Counter()
    for arm in Arm:
        arm_runs = eligible.where(lambda run, arm=arm: run.arm == arm)
        panels: list[EnvironmentPanel] = []
        plot_values: dict[str, dict[Tool, list[Decimal]]] = {
            name: {tool: [] for tool in Tool} for name in numeric_names
        }
        for tool in Tool:
            tool_runs = arm_runs.where(lambda run, tool=tool: run.tool == tool)
            groups = tool_runs.group_by(lambda run: run.environment.key())
            if not groups:
                empty_environment = EnvironmentIdentity(
                    image_digest="not available", tool_version="not available", why3_version="not available"
                )
                panels.append(EnvironmentPanel(
                    tool=tool,
                    environment=empty_environment,
                    run_count=0,
                    numeric={name: _numeric_for((), name, quantile_method=quantile_method)[0] for name in numeric_names},
                    categorical={name: _category_distribution(()) for name in categorical_names},
                ))
            for group in groups.values():
                environment = group.runs[0].environment
                numeric: dict[str, NumericDistribution] = {}
                for name in numeric_names:
                    distribution, values = _numeric_for(group.runs, name, quantile_method=quantile_method)
                    numeric[name] = distribution
                    plot_values[name][tool].extend(values)
                panels.append(EnvironmentPanel(
                    tool=tool,
                    environment=environment,
                    run_count=group.count,
                    numeric=numeric,
                    categorical={
                        name: _category_distribution(tuple(run.categorical_metrics.get(name) for run in group.runs))
                        for name in categorical_names
                    },
                ))
                for configuration, count in Counter(run.configuration_version for run in group.runs).items():
                    versions[(tool, environment.key(), configuration)] += count
        plots: list[SharedAxisPlot] = []
        for name in numeric_names:
            combined = tuple(value for values in plot_values[name].values() for value in values)
            if combined:
                minimum = Unavailable.with_value(min(combined))
                maximum = Unavailable.with_value(max(combined))
            else:
                minimum = Unavailable[Decimal].unavailable("no-observations")
                maximum = Unavailable[Decimal].unavailable("no-observations")
            plots.append(SharedAxisPlot(
                metric=name,
                axis_minimum=minimum,
                axis_maximum=maximum,
                observations={tool: tuple(plot_values[name][tool]) for tool in Tool},
            ))
        rows.append(ArmHeadlineRow(arm=arm, panels=tuple(panels), plots=tuple(plots)))
    environment_by_key = {
        run.environment.key(): run.environment for run in eligible.runs
    }
    statements = tuple(
        VersionStatement(
            tool=tool,
            environment=environment_by_key[environment_key],
            configuration_version=configuration,
            run_count=count,
        )
        for (tool, environment_key, configuration), count in sorted(
            versions.items(), key=lambda item: (item[0][0].value, item[0][1], item[0][2])
        )
    )
    return HeadlineTable(
        experimental_condition=scoped.condition,
        property_level=property_level,
        pilot=pilot,
        quantile_method=quantile_method,
        rows=tuple(rows),
        versions=statements,
    )


def build_track_report(
    runs: ConditionSlice[ReportRun],
    *,
    track: Track,
    quantile_method: str,
    pilot_report: bool = False,
    expressibility: Mapping[Tool, tuple[Expressibility, ...]] | None = None,
    performance_rows: tuple[Mapping[str, Any], ...] = (),
) -> TrackReport:
    """Build one condition panel; callers create another slice for another condition."""

    track_runs = runs.where(lambda run: run.track == track)
    visible = track_runs.where(lambda run: run.pilot if pilot_report else not run.pilot)
    properties = sorted({run.property_level for run in visible.runs}, key=lambda value: value.value)
    tables = tuple(
        _headline_table(visible, property_level, quantile_method=quantile_method, pilot=pilot_report)
        for property_level in properties
    )
    # Pilot flags remain visible in main-report exclusion accounting, but
    # Reproductions are repeated observations and do not enter these counts.
    exclusions = Counter(
        (reason, run.tool, run.arm)
        for run in track_runs.runs
        if not run.reproduction
        for reason in run.exclusion_reason_codes
    )
    interactive_population = tuple(
        run for run in visible.runs if run.interactive_label != InteractiveLabel.FULLY_AUTOMATIC
    )
    escape_counts = {
        tool: dict(sorted(Counter({
            kind: sum(run.escape_hatch_counts.get(kind, 0) for run in visible.runs if run.tool == tool)
            for kind in {kind for run in visible.runs if run.tool == tool for kind in run.escape_hatch_counts}
        }).items()))
        for tool in Tool
    }
    judgments = expressibility or {}
    qualifying_performance = tuple(
        dict(row)
        for row in performance_rows
        if row.get("experimental_condition") in {runs.condition, runs.condition.value}
    )
    return TrackReport(
        track=track,
        experimental_condition=runs.condition,
        pilot_report=pilot_report,
        headline_tables=tables,
        exclusion_counts=tuple(
            ExclusionCount(reason_code=reason, tool=tool, arm=arm, count=count)
            for (reason, tool, arm), count in sorted(
                exclusions.items(), key=lambda item: (item[0][0], item[0][1].value, item[0][2].value)
            )
        ),
        interactive_runs=tuple(
            InteractiveRunRow(
                run_id=run.run_id,
                tool=run.tool,
                arm=run.arm,
                label=run.interactive_label,
                unscored=run.unscored,
            )
            for run in interactive_population
        ),
        interactive_left_out_counts={
            tool: sum(run.tool == tool for run in interactive_population) for tool in Tool
        },
        escape_hatch_counts=escape_counts,
        test_vector_exclusion_counts={
            tool: sum(run.test_vector_exclusion_count for run in visible.runs if run.tool == tool)
            for tool in Tool
        },
        expressibility_counts=tuple(
            ToolOutcomeCount(
                tool=tool,
                not_expressible=sum(value == Expressibility.NOT_EXPRESSIBLE for value in judgments.get(tool, ())),
                partially_expressible=sum(
                    value == Expressibility.PARTIALLY_EXPRESSIBLE for value in judgments.get(tool, ())
                ),
            )
            for tool in Tool
        ) if track in {
            Track.SHARED_ALGORITHMS,
            Track.OWNERSHIP_AND_MUTABLE_BORROWS,
            Track.MACHINE_ARITHMETIC_AND_CRYPTO,
            Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE,
            Track.CONCURRENCY_COVERAGE,
        } else (),
        performance_rows=qualifying_performance,
    )
