"""Matched-task goal and Solver comparisons under one Experimental Condition."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    PropertyLevel,
    StrictModel,
    Tool,
    Track,
)
from scbench.metrics.statistics import NumericDistribution, numeric_distribution
from scbench.reports.slice import ConditionSlice


class GoalRun(StrictModel):
    run_id: UUID
    task_id: str
    task_version: str
    track: Track
    tool: Tool
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    image_digest: str
    why3_version: str
    goal_category_mapping_version: str
    solution_commit: str
    headline_eligible: bool
    is_solver_sweep: bool = False
    goal_splitting_applied: bool = False
    configured_solvers: tuple[str, ...] = ()
    root_goals: tuple[dict[str, Any], ...] = ()
    solver_attempts: tuple[dict[str, Any], ...] = ()
    solver_inputs: tuple[dict[str, Any], ...] = ()
    flow_check_count: int = Field(default=0, ge=0)
    initialization_check_count: int = Field(default=0, ge=0)


class ComparisonValue(StrictModel):
    state: Literal["value", "not_attempted", "unavailable", "not_applicable"]
    distribution: NumericDistribution | None = None
    reason: str | None = None


class SideBySideRow(StrictModel):
    quantity: str
    values: dict[Tool, ComparisonValue]


class GoalComparisonMetadata(StrictModel):
    tool: Tool
    why3_versions: tuple[str, ...]
    image_digest: str
    goal_category_mapping_versions: tuple[str, ...]
    run_count: int = Field(ge=0)
    distinct_solution_commits: int = Field(ge=0)
    splitting_run_count: int = Field(ge=0)


class GoalLevelComparison(StrictModel):
    task_id: str
    task_version: str
    track: Track
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    spark_image_digest: str
    creusot_image_digest: str
    metadata: tuple[GoalComparisonMetadata, ...]
    root_goal_rows: tuple[SideBySideRow, ...]
    encoding_rows: tuple[SideBySideRow, ...]
    solver_attempt_rows: tuple[SideBySideRow, ...]
    unique_solver_rows: tuple[SideBySideRow, ...]
    missing_sweep_tools: tuple[Tool, ...]


def _distribution(values: tuple[int | Decimal, ...], omitted: int = 0, *, unit: str = "count", observation: str = "Run") -> NumericDistribution:
    return numeric_distribution(
        values,
        omitted_count=omitted,
        quantile_method="linear",
        unit=unit,
        unit_of_observation=observation,
    )


def _value(values: tuple[int | Decimal, ...], *, omitted: int = 0, unit: str = "count", observation: str = "Run") -> ComparisonValue:
    return ComparisonValue(
        state="value",
        distribution=_distribution(values, omitted, unit=unit, observation=observation),
    )


def _not_attempted(solver: str) -> ComparisonValue:
    return ComparisonValue(state="not_attempted", reason=f"{solver} was not attempted")


def _root_rows(by_tool: dict[Tool, tuple[GoalRun, ...]]) -> tuple[SideBySideRow, ...]:
    rows: list[SideBySideRow] = []
    categories: tuple[GoalCategory | None, ...] = (None, *tuple(GoalCategory))
    for category in categories:
        label = "total Proof_Goals" if category is None else f"Proof_Goals: {category.value}"
        values: dict[Tool, ComparisonValue] = {}
        for tool, runs in by_tool.items():
            counts = tuple(
                len(run.root_goals)
                if category is None
                else sum(str(goal.get("category")) == category.value for goal in run.root_goals)
                for run in runs
            )
            values[tool] = _value(counts)
        rows.append(SideBySideRow(quantity=label, values=values))
    rows.append(SideBySideRow(
        quantity="SPARK flow and initialization checks",
        values={
            Tool.GNATPROVE: _value(tuple(
                run.flow_check_count + run.initialization_check_count
                for run in by_tool[Tool.GNATPROVE]
            )),
            Tool.CREUSOT: ComparisonValue(state="not_applicable", reason="Creusot has no SPARK flow/initialization checks"),
        },
    ))
    return tuple(rows)


def _encoding_rows(by_tool: dict[Tool, tuple[GoalRun, ...]], solvers: tuple[str, ...]) -> tuple[SideBySideRow, ...]:
    rows: list[SideBySideRow] = []
    measures = ("byte_size", "assertion_count", "quantified_formula_count", "declared_symbol_count")
    for solver in solvers:
        for measure in measures:
            values: dict[Tool, ComparisonValue] = {}
            for tool, runs in by_tool.items():
                attempted = any(
                    str(attempt.get("solver_name")) == solver
                    for run in runs for attempt in run.solver_attempts
                )
                if not attempted:
                    values[tool] = _not_attempted(solver)
                    continue
                observations = tuple(
                    item.get(measure)
                    for run in runs
                    for item in run.solver_inputs
                    if str(item.get("solver_name")) == solver
                )
                available = tuple(Decimal(str(item)) for item in observations if item is not None)
                values[tool] = _value(
                    available,
                    omitted=len(observations) - len(available),
                    unit="bytes" if measure == "byte_size" else "count",
                    observation="Solver_Input",
                )
            rows.append(SideBySideRow(quantity=f"{solver}: {measure}", values=values))
    return tuple(rows)


def _solver_rows(by_tool: dict[Tool, tuple[GoalRun, ...]], solvers: tuple[str, ...]) -> tuple[SideBySideRow, ...]:
    output: list[SideBySideRow] = []
    for solver in solvers:
        for sweep, mode in ((False, "non-sweep"), (True, "Solver_Sweep")):
            for quantity in ("attempted Proof_Goals", "proved Proof_Goals"):
                values: dict[Tool, ComparisonValue] = {}
                for tool, runs in by_tool.items():
                    selected = tuple(run for run in runs if run.is_solver_sweep == sweep)
                    attempts = tuple(
                        tuple(
                            attempt for attempt in run.solver_attempts
                            if str(attempt.get("solver_name")) == solver
                        )
                        for run in selected
                    )
                    if not selected or not any(attempts):
                        values[tool] = _not_attempted(solver)
                        continue
                    counts: list[int] = []
                    for run_attempts in attempts:
                        goal_ids = {
                            str(attempt.get("goal_id"))
                            for attempt in run_attempts
                            if quantity == "attempted Proof_Goals" or str(attempt.get("result")) == "proved"
                        }
                        counts.append(len(goal_ids))
                    values[tool] = _value(tuple(counts))
                output.append(SideBySideRow(quantity=f"{solver} {mode}: {quantity}", values=values))
    return tuple(output)


def _unique_rows(
    by_tool: dict[Tool, tuple[GoalRun, ...]], solvers: tuple[str, ...]
) -> tuple[tuple[SideBySideRow, ...], tuple[Tool, ...]]:
    missing = tuple(tool for tool, runs in by_tool.items() if not any(run.is_solver_sweep for run in runs))
    if missing:
        reason = "missing Solver_Sweep for " + ", ".join(tool.value for tool in missing)
        return (
            tuple(SideBySideRow(
                quantity=f"{solver}: Unique_Solver_Count",
                values={tool: ComparisonValue(state="unavailable", reason=reason) for tool in Tool},
            ) for solver in solvers),
            missing,
        )
    rows: list[SideBySideRow] = []
    for solver in solvers:
        values: dict[Tool, ComparisonValue] = {}
        for tool, runs in by_tool.items():
            counts: list[int] = []
            for run in runs:
                if not run.is_solver_sweep:
                    continue
                proved_by_goal: dict[str, set[str]] = {}
                for attempt in run.solver_attempts:
                    if str(attempt.get("result")) == "proved":
                        proved_by_goal.setdefault(str(attempt.get("goal_id")), set()).add(str(attempt.get("solver_name")))
                counts.append(sum(names == {solver} for names in proved_by_goal.values()))
            values[tool] = _value(tuple(counts))
        rows.append(SideBySideRow(quantity=f"{solver}: Unique_Solver_Count", values=values))
    return tuple(rows), ()


def build_goal_level_comparisons(
    runs: ConditionSlice[GoalRun],
    *,
    full_metric_track7: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[GoalLevelComparison, ...]:
    """Build every eligible Task/property/image-pair comparison in the slice."""

    eligible = runs.where(lambda run: run.headline_eligible)
    keys = sorted({
        (run.task_id, run.task_version, run.track, run.property_level)
        for run in eligible.runs
        if run.track != Track.CONCURRENCY_COVERAGE
        or (run.task_id, run.task_version) in full_metric_track7
    }, key=lambda item: (item[0], item[1], int(item[2]), item[3].value))
    comparisons: list[GoalLevelComparison] = []
    for task_id, task_version, track, property_level in keys:
        task_runs = eligible.where(lambda run: (
            run.task_id, run.task_version, run.property_level
        ) == (task_id, task_version, property_level))
        spark_images = sorted({run.image_digest for run in task_runs.runs if run.tool == Tool.GNATPROVE})
        creusot_images = sorted({run.image_digest for run in task_runs.runs if run.tool == Tool.CREUSOT})
        for spark_image in spark_images:
            for creusot_image in creusot_images:
                by_tool = {
                    Tool.GNATPROVE: tuple(run for run in task_runs.runs if run.tool == Tool.GNATPROVE and run.image_digest == spark_image),
                    Tool.CREUSOT: tuple(run for run in task_runs.runs if run.tool == Tool.CREUSOT and run.image_digest == creusot_image),
                }
                if not all(by_tool.values()):
                    continue
                solvers = tuple(sorted({solver for tool_runs in by_tool.values() for run in tool_runs for solver in run.configured_solvers}))
                unique_rows, missing = _unique_rows(by_tool, solvers)
                metadata = tuple(
                    GoalComparisonMetadata(
                        tool=tool,
                        why3_versions=tuple(sorted({run.why3_version for run in tool_runs})),
                        image_digest=spark_image if tool == Tool.GNATPROVE else creusot_image,
                        goal_category_mapping_versions=tuple(sorted({run.goal_category_mapping_version for run in tool_runs})),
                        run_count=len(tool_runs),
                        distinct_solution_commits=len({run.solution_commit for run in tool_runs}),
                        splitting_run_count=sum(run.goal_splitting_applied for run in tool_runs),
                    )
                    for tool, tool_runs in by_tool.items()
                )
                comparisons.append(GoalLevelComparison(
                    task_id=task_id,
                    task_version=task_version,
                    track=track,
                    experimental_condition=runs.condition,
                    property_level=property_level,
                    spark_image_digest=spark_image,
                    creusot_image_digest=creusot_image,
                    metadata=metadata,
                    root_goal_rows=_root_rows(by_tool),
                    encoding_rows=_encoding_rows(by_tool, solvers),
                    solver_attempt_rows=_solver_rows(by_tool, solvers),
                    unique_solver_rows=unique_rows,
                    missing_sweep_tools=missing,
                ))
    return tuple(comparisons)
