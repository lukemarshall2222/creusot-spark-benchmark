from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from scbench.config import Approvable, ApprovalStatus, TimingHardwareClassApproval
from scbench.config.models import HardwareClass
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
from scbench.reports import (
    ConditionSlice,
    EnvironmentIdentity,
    ReportRun,
    build_track_report,
    compare_cross_tool_timing,
)
from scbench.worker import (
    WorkerHardwareObservation,
    WorkerObservation,
    classify_worker_comparability,
)


def hardware(*, machine_type: str) -> HardwareClass:
    return HardwareClass(
        cpu_architecture="arm64",
        cpu_model="apple-m3",
        physical_cores=4,
        logical_cores=4,
        memory_bytes=8 * 1024**3,
        kernel="Linux 6.12",
        oci_runtime="podman 5.4",
        machine_type=machine_type,
        frequency_governor="performance",
        turbo_boost="disabled",
        smt="disabled",
        cpuset=frozenset({0, 1, 2, 3}),
    )


def observation(
    *,
    virtualization: str | None,
    emulation: str | None = "none",
    machine_type: str = "virtual-machine",
    exact: bool = True,
    timing: bool | None = True,
) -> WorkerObservation:
    expected = hardware(machine_type=machine_type)
    values = expected.model_dump(mode="python")
    if not exact:
        values["cpu_model"] = "different"
    return WorkerObservation(
        worker_identity="worker-1",
        linux_kernel="Linux 6.12",
        architecture="arm64",
        virtualization_mode=virtualization,
        emulation_mode=emulation,
        hardware=WorkerHardwareObservation(**values),
        timing_constraints_satisfied=timing,
    )


def virtual_approvals(*, approved: bool = True):
    return Approvable(
        status=ApprovalStatus.APPROVED if approved else ApprovalStatus.PROPOSED,
        value=[TimingHardwareClassApproval(hardware_class_id="vm")],
    )


def test_classifier_uses_exact_precedence_and_approval() -> None:
    classes = {"vm": hardware(machine_type="virtual-machine"), "native": hardware(machine_type="bare-metal")}
    emulated = classify_worker_comparability(
        observation(virtualization="applehv", emulation="rosetta"),
        hardware_classes=classes,
        virtualized_approvals=virtual_approvals(),
    )
    assert emulated.value == WorkerComparability.EMULATED_NOT_COMPARABLE

    approved = classify_worker_comparability(
        observation(virtualization="applehv"),
        hardware_classes=classes,
        virtualized_approvals=virtual_approvals(),
    )
    assert approved.value == WorkerComparability.APPROVED_VIRTUALIZED_COMPARABLE
    assert approved.hardware_class_id == "vm"

    for candidate in (
        observation(virtualization="applehv", exact=False),
        observation(virtualization="applehv"),
    ):
        result = classify_worker_comparability(
            candidate,
            hardware_classes=classes,
            virtualized_approvals=(virtual_approvals() if not candidate.hardware.cpu_model == "apple-m3" else virtual_approvals(approved=False)),
        )
        assert result.value == WorkerComparability.VIRTUALIZED_NOT_COMPARABLE

    native = classify_worker_comparability(
        observation(virtualization="none", machine_type="bare-metal"),
        hardware_classes=classes,
        approved_native_class_ids=("native",),
    )
    assert native.value == WorkerComparability.NATIVE_LINUX_COMPARABLE


def test_unknown_never_becomes_comparable_and_lists_undetermined_facts() -> None:
    unknown = observation(virtualization=None).model_copy(
        update={
            "architecture": None,
            "hardware": WorkerHardwareObservation(),
            "timing_constraints_satisfied": None,
        }
    )
    result = classify_worker_comparability(
        unknown,
        hardware_classes={"vm": hardware(machine_type="virtual-machine")},
        virtualized_approvals=virtual_approvals(),
    )
    assert result.value == WorkerComparability.UNKNOWN
    assert {"virtualization_mode", "architecture", "hardware.cpu_model"} <= set(
        result.undetermined_facts
    )


def report_run(
    *,
    tool: Tool,
    worker: str,
    architecture: str,
    comparability: WorkerComparability,
) -> ReportRun:
    return ReportRun(
        run_id=uuid4(),
        task_id="task",
        task_version="1",
        track=Track.SHARED_ALGORITHMS,
        tool=tool,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        arm=Arm.EXPERT,
        interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
        numeric_metrics={"wall_time": Unavailable.with_value(Decimal("12")), "goal_count": Unavailable.with_value(Decimal("4"))},
        numeric_units={"wall_time": "milliseconds", "goal_count": "goals"},
        numeric_observation_units={"wall_time": "Run", "goal_count": "Run"},
        worker_identity=worker,
        hardware_class_id="class-1",
        environment=EnvironmentIdentity(
            image_digest="sha256:image",
            tool_version="1",
            why3_version="1",
            worker_comparability=comparability,
            worker_architecture=architecture,
        ),
        configuration_version="config-1",
    )


def test_report_projects_timing_without_excluding_functional_metrics() -> None:
    run = report_run(
        tool=Tool.GNATPROVE,
        worker="worker-1",
        architecture="arm64",
        comparability=WorkerComparability.EMULATED_NOT_COMPARABLE,
    )
    assert run.headline_eligible
    report = build_track_report(
        ConditionSlice(ExperimentalCondition.CONTROLLED, (run,)),
        track=Track.SHARED_ALGORITHMS,
        quantile_method="linear",
    )
    panel = next(
        panel
        for row in report.headline_tables[0].rows
        for panel in row.panels
        if panel.tool == Tool.GNATPROVE and panel.run_count
    )
    assert panel.numeric["wall_time"].count == 0
    assert panel.numeric["wall_time"].omitted_count == 1
    assert panel.numeric["goal_count"].count == 1
    assert report.timing_omission_counts[0].worker_architecture == "arm64"


def test_cross_tool_pairing_requires_same_or_approved_equivalent_partition() -> None:
    left = report_run(
        tool=Tool.GNATPROVE,
        worker="worker-1",
        architecture="x86_64",
        comparability=WorkerComparability.NATIVE_LINUX_COMPARABLE,
    )
    right = report_run(
        tool=Tool.CREUSOT,
        worker="worker-2",
        architecture="x86_64",
        comparability=WorkerComparability.NATIVE_LINUX_COMPARABLE,
    )
    assert not compare_cross_tool_timing(left, right).comparable
    assert compare_cross_tool_timing(
        left,
        right,
        equivalent_worker_groups=(frozenset({"worker-1", "worker-2"}),),
    ).comparable
    changed_arch = right.model_copy(
        update={"environment": right.environment.model_copy(update={"worker_architecture": "arm64"})}
    )
    comparison = compare_cross_tool_timing(
        left,
        changed_arch,
        equivalent_worker_groups=(frozenset({"worker-1", "worker-2"}),),
    )
    assert not comparison.comparable
    assert "worker-architecture" in comparison.differences
