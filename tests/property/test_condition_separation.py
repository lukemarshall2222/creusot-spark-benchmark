from __future__ import annotations

from collections import Counter
from decimal import Decimal
from uuid import UUID

import pytest
from hypothesis import given, settings, strategies as st

from scbench.core import (
    Arm,
    ExperimentalCondition,
    InteractiveLabel,
    PropertyLevel,
    Tool,
    Track,
    Unavailable,
)
from scbench.reports import (
    ConditionSlice,
    ConditionSliceError,
    EnvironmentIdentity,
    ReportRun,
    build_track_report,
)


@st.composite
def condition_cases(draw: st.DrawFn) -> tuple[ExperimentalCondition, tuple[ReportRun, ...]]:
    requested = draw(st.sampled_from(list(ExperimentalCondition)))
    conditions = draw(st.lists(st.sampled_from(list(ExperimentalCondition)), max_size=16))
    runs = tuple(
        ReportRun(
            run_id=UUID(int=index + 1),
            task_id=f"task-{index % 3}",
            task_version="v1",
            track=Track.MACHINE_ARITHMETIC_AND_CRYPTO,
            tool=Tool.GNATPROVE if index % 2 == 0 else Tool.CREUSOT,
            experimental_condition=condition,
            property_level=(
                PropertyLevel.AORTE if index % 2 == 0 else PropertyLevel.FUNCTIONAL_CORRECTNESS
            ),
            arm=Arm.EXPERT if index % 3 else Arm.NOVICE,
            interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
            numeric_metrics={"goal_count": Unavailable.with_value(Decimal(index))},
            numeric_units={"goal_count": "count"},
            numeric_observation_units={"goal_count": "Run"},
            categorical_metrics={"outcome": "fully verified"},
            environment=EnvironmentIdentity(
                image_digest=f"image-{index % 2}",
                tool_version="tool-1",
                why3_version="why3-1",
            ),
            configuration_version="config-v1",
        )
        for index, condition in enumerate(conditions)
    )
    return requested, runs


# Feature: spark-creusot-controlled-benchmark, Property 6: Experimental Conditions never pool
# **Validates: Requirements 4.3, 4.4, 4.5, 27.1, 27.4, 46.3, 47.3**
@settings(max_examples=100)
@given(case=condition_cases())
def test_property_6_experimental_conditions_never_pool(
    case: tuple[ExperimentalCondition, tuple[ReportRun, ...]],
) -> None:
    requested, runs = case
    counts = Counter(run.experimental_condition.value for run in runs)
    published_reports = []
    derived_records = []

    valid_selection = not runs or (set(counts) == {requested.value})
    if not valid_selection:
        expected = dict(counts)
        expected.setdefault(requested.value, 0)
        with pytest.raises(ConditionSliceError) as raised:
            scoped = ConditionSlice(requested, runs)
            published_reports.append(
                build_track_report(
                    scoped,
                    track=Track.MACHINE_ARITHMETIC_AND_CRYPTO,
                    quantile_method="linear",
                )
            )
            derived_records.append({"experimental_condition": scoped.condition.value})
        assert raised.value.counts == dict(sorted(expected.items()))
        assert published_reports == []
        assert derived_records == []
        return

    scoped = ConditionSlice(requested, runs)
    report = build_track_report(
        scoped,
        track=Track.MACHINE_ARITHMETIC_AND_CRYPTO,
        quantile_method="linear",
    )
    published_reports.append(report)
    derived_records.append({"experimental_condition": scoped.condition.value})

    assert scoped.count == len(runs)
    assert report.experimental_condition == requested
    assert derived_records == [{"experimental_condition": requested.value}]
    assert all(table.experimental_condition == requested for table in report.headline_tables)
    assert {table.property_level for table in report.headline_tables} == {
        run.property_level for run in runs
    }
    for table in report.headline_tables:
        expected_count = sum(run.property_level == table.property_level for run in runs)
        assert sum(panel.run_count for row in table.rows for panel in row.panels) == expected_count
