from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from scbench.core import (
    Arm,
    ExperimentalCondition,
    InteractiveLabel,
    PropertyLevel,
    Tool,
    Track,
    Unavailable,
)
from scbench.metrics.statistics import configured_quantile, numeric_distribution, sample_variation
from scbench.reports import (
    ConditionSlice,
    ConditionSliceError,
    EnvironmentIdentity,
    GoalRun,
    ReportRun,
    build_goal_level_comparisons,
    build_track_report,
    build_track_sections,
)


def environment(image: str, tool_version: str = "1") -> EnvironmentIdentity:
    return EnvironmentIdentity(
        image_digest=image,
        tool_version=tool_version,
        why3_version="why3-1",
        solver_identities=("z3:4:abc",),
    )


def report_run(
    *,
    tool: Tool = Tool.GNATPROVE,
    image: str = "image-a",
    pilot: bool = False,
    interactive: InteractiveLabel = InteractiveLabel.FULLY_AUTOMATIC,
    exclusions: tuple[str, ...] = (),
    metric=Unavailable.with_value(Decimal("2")),
) -> ReportRun:
    return ReportRun(
        run_id=uuid4(),
        task_id="task",
        task_version="v1",
        track=Track.SHARED_ALGORITHMS,
        tool=tool,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        arm=Arm.EXPERT,
        interactive_label=interactive,
        pilot=pilot,
        exclusion_reason_codes=exclusions,
        numeric_metrics={"wall_time": metric},
        numeric_units={"wall_time": "milliseconds"},
        numeric_observation_units={"wall_time": "Run"},
        categorical_metrics={"outcome": "fully verified"},
        environment=environment(image),
        configuration_version="config-v1",
        escape_hatch_counts={"trusted": 1},
        test_vector_exclusion_count=int("tests-failed" in exclusions),
    )


def test_condition_slice_accepts_empty_and_rejects_mixed_with_counts() -> None:
    empty = ConditionSlice(ExperimentalCondition.CONTROLLED, ())
    assert empty.count == 0

    controlled = report_run()
    other = controlled.model_copy(update={"experimental_condition": ExperimentalCondition.OUT_OF_THE_BOX})
    with pytest.raises(ConditionSliceError) as raised:
        ConditionSlice(ExperimentalCondition.CONTROLLED, (controlled, other))
    assert raised.value.counts == {"controlled": 1, "out-of-the-box": 1}


def test_shared_statistics_use_configured_quantiles_and_sample_cv() -> None:
    assert configured_quantile((0, 10), Decimal("0.25"), method="linear") == Decimal("2.50")
    variation = sample_variation((1, 2, 3))
    assert variation.sample_standard_deviation.value == Decimal(1)
    assert variation.coefficient_of_variation.value == Decimal("0.5")
    distribution = numeric_distribution(
        (), omitted_count=2, quantile_method="linear", unit="ms", unit_of_observation="Run"
    )
    assert distribution.count == 0
    assert distribution.omitted_count == 2
    assert distribution.median.state == "unavailable"


def test_report_splits_environments_and_handles_empty_tool_interactive_pilot_unscored() -> None:
    available = report_run(image="image-a")
    unavailable = report_run(
        image="image-b", metric=Unavailable.unavailable("timing-disabled")
    )
    interactive = report_run(
        interactive=InteractiveLabel.INTERACTIVE,
        exclusions=("unscored",),
    )
    pilot = report_run(pilot=True, exclusions=("pilot",))
    scoped = ConditionSlice(
        ExperimentalCondition.CONTROLLED,
        (available, unavailable, interactive, pilot),
    )

    report = build_track_report(
        scoped,
        track=Track.SHARED_ALGORITHMS,
        quantile_method="linear",
    )
    table = report.headline_tables[0]
    expert = next(row for row in table.rows if row.arm == Arm.EXPERT)
    spark_panels = [panel for panel in expert.panels if panel.tool == Tool.GNATPROVE]
    creusot_panel = next(panel for panel in expert.panels if panel.tool == Tool.CREUSOT)
    assert len(spark_panels) == 2
    assert sum(panel.numeric["wall_time"].omitted_count for panel in spark_panels) == 1
    assert creusot_panel.run_count == 0
    assert creusot_panel.numeric["wall_time"].count == 0
    assert creusot_panel.numeric["wall_time"].median.state == "unavailable"
    assert report.interactive_left_out_counts[Tool.GNATPROVE] == 1
    assert report.interactive_runs[0].unscored is True
    assert any(item.reason_code == "pilot" for item in report.exclusion_counts)
    assert all(statement.run_count == 1 for statement in table.versions)

    pilot_report = build_track_report(
        scoped,
        track=Track.SHARED_ALGORITHMS,
        quantile_method="linear",
        pilot_report=True,
    )
    assert pilot_report.pilot_report is True
    assert pilot_report.headline_tables[0].pilot is True
    assert pilot_report.interactive_runs == ()


def goal_run(
    tool: Tool,
    *,
    track: Track = Track.SHARED_ALGORITHMS,
    sweep: bool = False,
) -> GoalRun:
    return GoalRun(
        run_id=uuid4(),
        task_id="goal-task",
        task_version="v1",
        track=track,
        tool=tool,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        image_digest=f"{tool.value}-image",
        why3_version="why3",
        goal_category_mapping_version="map-v1",
        solution_commit="a" * 40,
        headline_eligible=True,
        is_solver_sweep=sweep,
        configured_solvers=("z3",),
        root_goals=({"goal_id": "g1", "category": "assertion"},),
        solver_attempts=({"goal_id": "g1", "solver_name": "z3", "result": "proved"},),
        solver_inputs=({
            "goal_id": "g1",
            "solver_name": "z3",
            "byte_size": 10,
            "assertion_count": None,
            "quantified_formula_count": 1,
            "declared_symbol_count": 2,
        },),
        flow_check_count=1 if tool == Tool.GNATPROVE else 0,
    )


def test_goal_comparison_excludes_track7_and_marks_unique_counts_unavailable_without_sweeps() -> None:
    runs = (
        goal_run(Tool.GNATPROVE),
        goal_run(Tool.CREUSOT),
        goal_run(Tool.GNATPROVE, track=Track.CONCURRENCY_COVERAGE).model_copy(update={"task_id": "track7"}),
        goal_run(Tool.CREUSOT, track=Track.CONCURRENCY_COVERAGE).model_copy(update={"task_id": "track7"}),
    )
    comparisons = build_goal_level_comparisons(
        ConditionSlice(ExperimentalCondition.CONTROLLED, runs)
    )
    assert [comparison.task_id for comparison in comparisons] == ["goal-task"]
    comparison = comparisons[0]
    assert set(comparison.missing_sweep_tools) == set(Tool)
    assert all(
        value.state == "unavailable"
        for row in comparison.unique_solver_rows
        for value in row.values.values()
    )
    assertion_encoding = next(row for row in comparison.encoding_rows if "assertion_count" in row.quantity)
    assert assertion_encoding.values[Tool.GNATPROVE].distribution.omitted_count == 1


def test_track_specific_sections_keep_required_rows_and_condition_scope() -> None:
    scoped = ConditionSlice(ExperimentalCondition.CONTROLLED, (report_run(),))
    track3_metrics = (
        {
            "metric_name": "track3_result",
            "dimensions": {
                "experimental_condition": "controlled",
                "property_level": "functional correctness",
                "integer_semantics": "machine",
                "tool": "GNATprove",
            },
            "value": {"goal_total": 1},
        },
        {
            "metric_name": "track3_result",
            "dimensions": {
                "experimental_condition": "out-of-the-box",
                "property_level": "AoRTE",
                "integer_semantics": "machine",
                "tool": "Creusot",
            },
            "value": {"goal_total": 99},
        },
    )
    track3 = build_track_sections(
        scoped,
        track=Track.MACHINE_ARITHMETIC_AND_CRYPTO,
        derived_metrics=track3_metrics,
        performance_rows=(
            {"experimental_condition": "controlled", "variant": "spark-checks-enabled"},
            {"experimental_condition": "out-of-the-box", "variant": "creusot-release"},
        ),
    )
    assert [section.section for section in track3.sections] == [
        "property-level-and-integer-semantics",
        "performance",
    ]
    assert len(track3.sections[0].rows) == 1
    assert track3.sections[1].rows[0]["variant"] == "spark-checks-enabled"

    stability = build_track_sections(
        scoped,
        track=Track.PROOF_STABILITY,
        stability_rows=(
            {"pair": "ok", "comparable": True},
            {"pair": "bad", "comparable": False},
        ),
        control_replay_rows=({"pair": "control", "comparable": False},),
    )
    assert [section.section for section in stability.sections] == [
        "stability",
        "control-replay",
        "not-comparable",
    ]
    assert {row["pair"] for row in stability.sections[-1].rows} == {"bad", "control"}

    coverage = build_track_sections(
        scoped,
        track=Track.CONCURRENCY_COVERAGE,
        coverage_matrix={
            "rows": ({"task_id": "t7"},),
            "excluded": ({"task_id": "excluded"},),
        },
    )
    assert coverage.sections[0].rows[0]["task_id"] == "t7"
    assert coverage.sections[1].rows[0]["task_id"] == "excluded"
