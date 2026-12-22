from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from hypothesis import given, settings, strategies as st

from scbench.core import (
    Arm,
    ExperimentalCondition,
    GoalCategory,
    InteractiveLabel,
    PropertyLevel,
    Tool,
    Track,
    Unavailable,
)
from scbench.metrics.statistics import NumericDistribution
from scbench.reports import (
    ConditionSlice,
    EnvironmentIdentity,
    GoalRun,
    ReportRun,
    build_goal_level_comparisons,
    build_track_report,
)


def _linear_quantile(values: list[Decimal], numerator: int, denominator: int) -> Decimal:
    ordered = sorted(values)
    position = Decimal(len(ordered) - 1) * Decimal(numerator) / Decimal(denominator)
    lower = int(position)
    upper = lower if position == lower else lower + 1
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _assert_distribution(
    distribution: NumericDistribution,
    available: list[int | Decimal],
    omitted: int,
) -> None:
    values = [Decimal(value) for value in available]
    assert distribution.count == len(values)
    assert distribution.omitted_count == omitted
    if not values:
        for statistic in (
            distribution.minimum,
            distribution.first_quartile,
            distribution.median,
            distribution.third_quartile,
            distribution.maximum,
            distribution.mean,
        ):
            assert statistic.state == "unavailable"
        return
    assert distribution.minimum.value == min(values)
    assert distribution.first_quartile.value == _linear_quantile(values, 1, 4)
    assert distribution.median.value == _linear_quantile(values, 1, 2)
    assert distribution.third_quartile.value == _linear_quantile(values, 3, 4)
    assert distribution.maximum.value == max(values)
    assert distribution.mean.value == sum(values) / Decimal(len(values))


metric_state = st.one_of(
    st.integers(min_value=-1_000_000, max_value=1_000_000).map(
        lambda value: ("value", value)
    ),
    st.sampled_from((("unavailable", None), ("not_applicable", None))),
)


@st.composite
def report_cases(
    draw: st.DrawFn,
) -> tuple[ExperimentalCondition, Track, tuple[ReportRun, ...]]:
    condition = draw(st.sampled_from(list(ExperimentalCondition)))
    target_track = draw(st.sampled_from(list(Track)))
    specs = draw(
        st.lists(
            st.tuples(
                st.sampled_from(list(Track)),
                st.sampled_from(list(Tool)),
                st.sampled_from(list(PropertyLevel)),
                st.sampled_from(list(Arm)),
                st.integers(min_value=0, max_value=2),
                metric_state,
                st.one_of(st.none(), st.sampled_from(("fully verified", "partially verified"))),
            ),
            max_size=18,
        )
    )
    runs: list[ReportRun] = []
    for index, (track, tool, property_level, arm, environment_number, metric, category) in enumerate(specs):
        state, value = metric
        observation = (
            Unavailable.with_value(Decimal(value))
            if state == "value"
            else Unavailable[Decimal].unavailable("not-collected")
            if state == "unavailable"
            else Unavailable[Decimal].not_applicable("not-relevant")
        )
        runs.append(
            ReportRun(
                run_id=UUID(int=index + 1),
                task_id=f"task-{index % 4}",
                task_version="v1",
                track=track,
                tool=tool,
                experimental_condition=condition,
                property_level=property_level,
                arm=arm,
                interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
                numeric_metrics={"metric": observation},
                numeric_units={"metric": "units"},
                numeric_observation_units={"metric": "Run"},
                categorical_metrics={"outcome": category},
                environment=EnvironmentIdentity(
                    image_digest=f"image-{environment_number}",
                    tool_version=f"tool-{environment_number % 2}",
                    why3_version=f"why3-{environment_number}",
                    solver_identities=(f"solver-{environment_number}",),
                ),
                configuration_version=f"config-{environment_number % 2}",
            )
        )
    return condition, target_track, tuple(runs)


def test_property_45_empty_arm_has_zero_counts_unavailable_statistics_and_empty_plot() -> None:
    run = ReportRun(
        run_id=UUID(int=1),
        task_id="task",
        task_version="v1",
        track=Track.SHARED_ALGORITHMS,
        tool=Tool.GNATPROVE,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.AORTE,
        arm=Arm.EXPERT,
        interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
        numeric_metrics={"metric": Unavailable.with_value(Decimal("1"))},
        numeric_units={"metric": "units"},
        numeric_observation_units={"metric": "Run"},
        categorical_metrics={"outcome": "fully verified"},
        environment=EnvironmentIdentity(
            image_digest="image",
            tool_version="tool",
            why3_version="why3",
        ),
        configuration_version="config",
    )

    report = build_track_report(
        ConditionSlice(ExperimentalCondition.CONTROLLED, (run,)),
        track=Track.SHARED_ALGORITHMS,
        quantile_method="linear",
    )
    novice = next(
        row for row in report.headline_tables[0].rows if row.arm == Arm.NOVICE
    )

    assert all(panel.run_count == 0 for panel in novice.panels)
    assert all(panel.numeric["metric"].count == 0 for panel in novice.panels)
    assert all(panel.numeric["metric"].median.state == "unavailable" for panel in novice.panels)
    assert len(novice.plots) == 1
    assert novice.plots[0].metric == "metric"
    assert novice.plots[0].axis_minimum.state == "unavailable"
    assert novice.plots[0].axis_maximum.state == "unavailable"
    assert novice.plots[0].observations == {tool: () for tool in Tool}


# Feature: spark-creusot-controlled-benchmark, Property 45: Report distributions use exact partitions and availability sets
# **Validates: Requirements 46.1, 46.2, 46.3, 46.4, 46.6, 46.7, 46.9, 46.10, 46.11**
@settings(max_examples=100)
@given(case=report_cases())
def test_property_45_report_distributions_use_exact_report_partitions(
    case: tuple[ExperimentalCondition, Track, tuple[ReportRun, ...]],
) -> None:
    condition, target_track, runs = case
    report = build_track_report(
        ConditionSlice(condition, runs),
        track=target_track,
        quantile_method="linear",
    )
    selected = tuple(run for run in runs if run.track == target_track)

    assert report.experimental_condition == condition
    assert {table.property_level for table in report.headline_tables} == {
        run.property_level for run in selected
    }
    for table in report.headline_tables:
        property_runs = tuple(
            run for run in selected if run.property_level == table.property_level
        )
        for row in table.rows:
            arm_runs = tuple(run for run in property_runs if run.arm == row.arm)
            for tool in Tool:
                tool_runs = tuple(run for run in arm_runs if run.tool == tool)
                panels = tuple(panel for panel in row.panels if panel.tool == tool)
                if not tool_runs:
                    assert len(panels) == 1
                    assert panels[0].run_count == 0
                    _assert_distribution(panels[0].numeric["metric"], [], 0)
                    assert panels[0].categorical["outcome"].observation_count == 0
                    assert panels[0].categorical["outcome"].categories == {}
                    continue

                expected_environments = {run.environment.key() for run in tool_runs}
                assert {panel.environment.key() for panel in panels} == expected_environments
                for panel in panels:
                    partition = tuple(
                        run for run in tool_runs if run.environment.key() == panel.environment.key()
                    )
                    available = [
                        run.numeric_metrics["metric"].value
                        for run in partition
                        if run.numeric_metrics["metric"].state == "value"
                    ]
                    _assert_distribution(
                        panel.numeric["metric"],
                        available,
                        len(partition) - len(available),
                    )
                    categorical = panel.categorical["outcome"]
                    expected_categories = [
                        run.categorical_metrics["outcome"]
                        for run in partition
                        if run.categorical_metrics["outcome"] is not None
                    ]
                    assert categorical.observation_count == len(expected_categories)
                    assert categorical.omitted_count == len(partition) - len(expected_categories)
                    assert sum(item.count for item in categorical.categories.values()) == len(
                        expected_categories
                    )
                    for category, item in categorical.categories.items():
                        count = expected_categories.count(category)
                        assert item.count == count
                        assert item.percentage == Decimal(count * 100) / Decimal(
                            len(expected_categories)
                        )

            plot = next(plot for plot in row.plots if plot.metric == "metric")
            all_available: list[Decimal] = []
            for tool in Tool:
                expected = sorted(
                    run.numeric_metrics["metric"].value
                    for run in arm_runs
                    if run.tool == tool and run.numeric_metrics["metric"].state == "value"
                )
                assert sorted(plot.observations[tool]) == expected
                all_available.extend(expected)
            if all_available:
                assert plot.axis_minimum.value == min(all_available)
                assert plot.axis_maximum.value == max(all_available)
            else:
                assert plot.axis_minimum.state == "unavailable"
                assert plot.axis_maximum.state == "unavailable"


@st.composite
def goal_cases(draw: st.DrawFn) -> tuple[ExperimentalCondition, tuple[GoalRun, ...]]:
    condition = draw(st.sampled_from(list(ExperimentalCondition)))
    runs: list[GoalRun] = []
    next_id = 1
    for tool in Tool:
        specs = draw(
            st.lists(
                st.tuples(
                    st.booleans(),
                    st.lists(st.sampled_from(list(GoalCategory)), max_size=6),
                    st.lists(
                        st.tuples(st.booleans(), st.booleans(), st.one_of(st.none(), st.integers(0, 10_000))),
                        max_size=6,
                    ),
                ),
                min_size=1,
                max_size=4,
            )
        )
        for sweep, categories, attempt_specs in specs:
            attempts = []
            inputs = []
            for goal_index, category in enumerate(categories):
                attempted, proved, encoding_value = (
                    attempt_specs[goal_index]
                    if goal_index < len(attempt_specs)
                    else (False, False, None)
                )
                if attempted:
                    attempts.append(
                        {
                            "goal_id": f"g-{goal_index}",
                            "solver_name": "z3",
                            "result": "proved" if proved else "unknown",
                        }
                    )
                    inputs.append(
                        {
                            "goal_id": f"g-{goal_index}",
                            "solver_name": "z3",
                            "byte_size": encoding_value,
                            "assertion_count": encoding_value,
                            "quantified_formula_count": encoding_value,
                            "declared_symbol_count": encoding_value,
                        }
                    )
            runs.append(
                GoalRun(
                    run_id=UUID(int=next_id),
                    task_id="matched-task",
                    task_version="v1",
                    track=Track.SHARED_ALGORITHMS,
                    tool=tool,
                    experimental_condition=condition,
                    property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
                    image_digest=f"{tool.value}-image",
                    why3_version="why3-1",
                    goal_category_mapping_version="mapping-v1",
                    solution_commit=f"{next_id:040x}",
                    headline_eligible=True,
                    is_solver_sweep=sweep,
                    configured_solvers=("z3",),
                    root_goals=tuple(
                        {"goal_id": f"g-{index}", "category": category.value}
                        for index, category in enumerate(categories)
                    ),
                    solver_attempts=tuple(attempts),
                    solver_inputs=tuple(inputs),
                )
            )
            next_id += 1
    return condition, tuple(runs)


# Feature: spark-creusot-controlled-benchmark, Property 45: Report distributions use exact partitions and availability sets
# **Validates: Requirements 47.1, 47.3, 47.5, 47.6, 47.7**
@settings(max_examples=100)
@given(case=goal_cases())
def test_property_45_goal_distributions_use_exact_availability_sets(
    case: tuple[ExperimentalCondition, tuple[GoalRun, ...]],
) -> None:
    condition, runs = case
    comparisons = build_goal_level_comparisons(ConditionSlice(condition, runs))
    assert len(comparisons) == 1
    comparison = comparisons[0]
    assert comparison.experimental_condition == condition

    for tool in Tool:
        tool_runs = tuple(run for run in runs if run.tool == tool)
        total_row = next(row for row in comparison.root_goal_rows if row.quantity == "total Proof_Goals")
        _assert_distribution(
            total_row.values[tool].distribution,
            [len(run.root_goals) for run in tool_runs],
            0,
        )
        for category in GoalCategory:
            row = next(
                row
                for row in comparison.root_goal_rows
                if row.quantity == f"Proof_Goals: {category.value}"
            )
            expected = [
                sum(goal["category"] == category.value for goal in run.root_goals)
                for run in tool_runs
            ]
            _assert_distribution(row.values[tool].distribution, expected, 0)

        encoding_row = next(
            row for row in comparison.encoding_rows if row.quantity == "z3: byte_size"
        )
        attempted = any(run.solver_attempts for run in tool_runs)
        if not attempted:
            assert encoding_row.values[tool].state == "not_attempted"
        else:
            observations = [
                item["byte_size"] for run in tool_runs for item in run.solver_inputs
            ]
            available = [value for value in observations if value is not None]
            _assert_distribution(
                encoding_row.values[tool].distribution,
                available,
                len(observations) - len(available),
            )

        for sweep, mode in ((False, "non-sweep"), (True, "Solver_Sweep")):
            selected = tuple(run for run in tool_runs if run.is_solver_sweep == sweep)
            for quantity, proved_only in (
                ("attempted Proof_Goals", False),
                ("proved Proof_Goals", True),
            ):
                row = next(
                    row
                    for row in comparison.solver_attempt_rows
                    if row.quantity == f"z3 {mode}: {quantity}"
                )
                if not selected or not any(run.solver_attempts for run in selected):
                    assert row.values[tool].state == "not_attempted"
                else:
                    expected = []
                    for run in selected:
                        ids = {
                            attempt["goal_id"]
                            for attempt in run.solver_attempts
                            if not proved_only or attempt["result"] == "proved"
                        }
                        expected.append(len(ids))
                    _assert_distribution(row.values[tool].distribution, expected, 0)

    missing = tuple(tool for tool in Tool if not any(run.is_solver_sweep for run in runs if run.tool == tool))
    assert comparison.missing_sweep_tools == missing
    unique_row = comparison.unique_solver_rows[0]
    if missing:
        assert all(value.state == "unavailable" for value in unique_row.values.values())
    else:
        for tool in Tool:
            expected = [
                sum(attempt["result"] == "proved" for attempt in run.solver_attempts)
                for run in runs
                if run.tool == tool and run.is_solver_sweep
            ]
            _assert_distribution(unique_row.values[tool].distribution, expected, 0)
