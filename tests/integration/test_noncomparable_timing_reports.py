from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from scbench.core import (
    Arm,
    ExperimentalCondition,
    InteractiveLabel,
    PropertyLevel,
    Tool,
    Track,
    Unavailable,
    WorkerComparability,
)
from scbench.metrics import PerformanceRecordEntry, derive_performance_metrics
from scbench.reports import (
    ConditionSlice,
    EnvironmentIdentity,
    ReportRun,
    build_track_report,
    compare_cross_tool_timing,
)
from tests.property.test_worker_comparability import performance_record


def _report_run(
    tool: Tool,
    worker: str,
    comparability: WorkerComparability,
    architecture: str,
    *,
    hardware_class: str = "class-a",
) -> ReportRun:
    return ReportRun(
        run_id=uuid4(),
        task_id="task35",
        task_version="1",
        track=Track.SHARED_ALGORITHMS,
        tool=tool,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        arm=Arm.EXPERT,
        interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
        exclusion_reason_codes=(),
        numeric_metrics={
            "wall_time": Unavailable.with_value(Decimal("10")),
            "goal_count": Unavailable.with_value(Decimal("7")),
        },
        numeric_units={"wall_time": "milliseconds", "goal_count": "goals"},
        numeric_observation_units={"wall_time": "Run", "goal_count": "Run"},
        categorical_metrics={"outcome": "fully verified"},
        worker_identity=worker,
        hardware_class_id=hardware_class,
        environment=EnvironmentIdentity(
            image_digest=f"image:{tool.value}:{worker}",
            tool_version="1",
            why3_version="1",
            worker_comparability=comparability,
            worker_architecture=architecture,
        ),
        configuration_version="task35-config",
    )


def test_noncomparable_performance_is_stored_omitted_and_counted_by_partition() -> None:
    records = (
        performance_record(
            WorkerComparability.VIRTUALIZED_NOT_COMPARABLE, "arm64", (10, 20)
        ),
        performance_record(
            WorkerComparability.EMULATED_NOT_COMPARABLE, "x86_64", (30,)
        ),
        performance_record(WorkerComparability.UNKNOWN, "arm64", (40, 50, 60)),
    )
    entries = tuple(
        PerformanceRecordEntry(record_id=uuid4(), record=record) for record in records
    )

    derived = derive_performance_metrics(
        entries,
        quartile_method="linear",
        unit="nanoseconds",
        noise_threshold=Decimal("1"),
    )

    assert [record.measured_times_ns() for record in records] == [
        (10, 20), (30,), (40, 50, 60)
    ]
    assert all(row.statistics.sample_count == 0 for row in derived.rows)
    assert all(
        row.statistics.median.reason_code == "worker-not-timing-comparable"
        for row in derived.rows
    )
    counts = {
        (item.worker_comparability, item.worker_architecture): item.omitted_repetitions
        for item in derived.omitted_counts
    }
    assert counts == {
        (WorkerComparability.VIRTUALIZED_NOT_COMPARABLE, "arm64"): 2,
        (WorkerComparability.EMULATED_NOT_COMPARABLE, "x86_64"): 1,
        (WorkerComparability.UNKNOWN, "arm64"): 3,
    }


def test_report_preserves_functional_eligibility_partitions_and_pairing_rules() -> None:
    virtual = _report_run(
        Tool.GNATPROVE,
        "worker-vm",
        WorkerComparability.VIRTUALIZED_NOT_COMPARABLE,
        "arm64",
    )
    emulated = _report_run(
        Tool.CREUSOT,
        "worker-emulated",
        WorkerComparability.EMULATED_NOT_COMPARABLE,
        "arm64",
    )
    native_spark = _report_run(
        Tool.GNATPROVE,
        "worker-native-a",
        WorkerComparability.NATIVE_LINUX_COMPARABLE,
        "x86_64",
    )
    native_creusot = _report_run(
        Tool.CREUSOT,
        "worker-native-b",
        WorkerComparability.NATIVE_LINUX_COMPARABLE,
        "x86_64",
    )
    report = build_track_report(
        ConditionSlice(
            ExperimentalCondition.CONTROLLED,
            (virtual, emulated, native_spark, native_creusot),
        ),
        track=Track.SHARED_ALGORITHMS,
        quantile_method="linear",
    )

    assert all(run.headline_eligible for run in (virtual, emulated, native_spark, native_creusot))
    assert {(item.worker_comparability, item.worker_architecture, item.metric) for item in report.timing_omission_counts} == {
        (WorkerComparability.VIRTUALIZED_NOT_COMPARABLE, "arm64", "wall_time"),
        (WorkerComparability.EMULATED_NOT_COMPARABLE, "arm64", "wall_time"),
    }
    expert = next(row for row in report.headline_tables[0].rows if row.arm == Arm.EXPERT)
    partitions = {
        (panel.environment.worker_comparability, panel.environment.worker_architecture)
        for panel in expert.panels
        if panel.run_count
    }
    assert partitions == {
        (WorkerComparability.VIRTUALIZED_NOT_COMPARABLE, "arm64"),
        (WorkerComparability.EMULATED_NOT_COMPARABLE, "arm64"),
        (WorkerComparability.NATIVE_LINUX_COMPARABLE, "x86_64"),
    }
    noncomparable_panels = [
        panel for panel in expert.panels
        if panel.run_count and not panel.environment.worker_comparability.timing_comparable
    ]
    assert all(panel.numeric["wall_time"].count == 0 for panel in noncomparable_panels)
    assert all(panel.numeric["goal_count"].count == 1 for panel in noncomparable_panels)
    assert not any(
        plot.metric == "wall_time"
        and plot.worker_comparability is None
        and any(plot.observations.values())
        for plot in expert.plots
    )

    same = compare_cross_tool_timing(
        native_spark,
        native_creusot.model_copy(update={"worker_identity": "worker-native-a"}),
    )
    equivalent = compare_cross_tool_timing(
        native_spark,
        native_creusot,
        equivalent_worker_groups=(frozenset({"worker-native-a", "worker-native-b"}),),
    )
    different = compare_cross_tool_timing(native_spark, emulated)
    assert same.comparable and equivalent.comparable
    assert not different.comparable
    assert set(different.differences) >= {
        "worker-comparability-not-timing-comparable",
        "worker-comparability",
        "worker-architecture",
        "worker-identity",
    }
