from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.config import Approvable, ApprovalStatus, TimingHardwareClassApproval
from scbench.config.models import CompilerSettings, HardwareClass
from scbench.core import (
    ExperimentalCondition,
    PropertyLevel,
    Unavailable,
    WorkerComparability,
)
from scbench.corpus.models import TaskVersionReference
from scbench.metrics import PerformanceRecordEntry, derive_performance_metrics
from scbench.performance import (
    ConcurrentActivity,
    HostAttributes,
    InputExecutionStatus,
    PerformanceRecord,
    PerformanceRepetition,
    PerformanceStatus,
    PerformanceVariant,
    RepetitionKind,
    WorkloadInputExecution,
)
from scbench.corpus.models import JsonFixture
from scbench.worker import (
    WorkerHardwareObservation,
    WorkerObservation,
    WorkerTimingIdentity,
    classify_worker_comparability,
    timing_pairing,
)


def exact_hardware(machine_type: str) -> HardwareClass:
    return HardwareClass(
        cpu_architecture="x86_64",
        cpu_model="test-cpu",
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


# Feature: spark-creusot-controlled-benchmark, Property 51: Worker Comparability classification is total and mutually exclusive
# **Validates: Requirements 52.1, 52.2, 52.3, 52.4, 52.5, 52.6**
@given(
    scenario=st.sampled_from(
        ("emulated", "approved-vm", "unapproved-vm", "native", "unknown")
    ),
    mismatch=st.booleans(),
)
def test_property_51_worker_comparability_is_total_and_mutually_exclusive(
    scenario: str,
    mismatch: bool,
) -> None:
    """Property 51 assigns exactly one closed value using exact precedence."""

    virtual = exact_hardware("virtual-machine")
    native = exact_hardware("bare-metal")
    hardware = virtual if scenario in {"emulated", "approved-vm", "unapproved-vm"} else native
    observed = hardware.model_dump(mode="python")
    if mismatch:
        observed["cpu_model"] = "other-cpu"
    virtualization = "applehv" if scenario in {"emulated", "approved-vm", "unapproved-vm"} else "none"
    emulation = "rosetta" if scenario == "emulated" else "none"
    architecture = None if scenario == "unknown" else "x86_64"
    if scenario == "unknown":
        virtualization = None
    observation = WorkerObservation(
        worker_identity="worker",
        architecture=architecture,
        linux_kernel="Linux 6.12",
        virtualization_mode=virtualization,
        emulation_mode=emulation,
        hardware=WorkerHardwareObservation(**observed),
        timing_constraints_satisfied=True,
    )
    approvals = Approvable(
        status=(ApprovalStatus.APPROVED if scenario == "approved-vm" else ApprovalStatus.PROPOSED),
        value=[TimingHardwareClassApproval(hardware_class_id="vm")],
    )
    result = classify_worker_comparability(
        observation,
        hardware_classes={"vm": virtual, "native": native},
        approved_native_class_ids=("native",),
        virtualized_approvals=approvals,
    )
    assert result.value in set(WorkerComparability)
    if scenario == "emulated":
        assert result.value == WorkerComparability.EMULATED_NOT_COMPARABLE
    elif scenario == "approved-vm" and not mismatch:
        assert result.value == WorkerComparability.APPROVED_VIRTUALIZED_COMPARABLE
    elif scenario in {"approved-vm", "unapproved-vm"}:
        assert result.value == WorkerComparability.VIRTUALIZED_NOT_COMPARABLE
    elif scenario == "native" and not mismatch:
        assert result.value == WorkerComparability.NATIVE_LINUX_COMPARABLE
    else:
        assert result.value == WorkerComparability.UNKNOWN
        assert result.undetermined_facts or result.mismatched_facts


def performance_record(
    comparability: WorkerComparability,
    architecture: str,
    samples: tuple[int, ...],
) -> PerformanceRecord:
    expected = JsonFixture(kind="json", value=0)
    repetitions = tuple(
        PerformanceRepetition(
            kind=RepetitionKind.MEASURED,
            number=index,
            inputs=(
                WorkloadInputExecution(
                    workload_input_index=0,
                    status=InputExecutionStatus.PASSED,
                    expected=expected,
                    observed=expected,
                ),
            ),
            wall_time_ns=Unavailable.with_value(value),
        )
        for index, value in enumerate(samples, 1)
    )
    host = HostAttributes(
        cpu_architecture=architecture,
        cpu_model="cpu",
        physical_cores=2,
        logical_cores=2,
        memory_bytes=1024,
        kernel="Linux",
        oci_runtime="podman",
        machine_type="virtual-machine",
        frequency_governor="performance",
        turbo_boost="disabled",
        smt="disabled",
    )
    return PerformanceRecord(
        request_id=uuid4(),
        task_version=TaskVersionReference(task_id="task", version="1"),
        variant=PerformanceVariant.CREUSOT_RELEASE,
        source_revision="a" * 40,
        qualifying_run_id=uuid4(),
        qualifying_experimental_condition=ExperimentalCondition.CONTROLLED,
        qualifying_property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        series_experimental_condition=ExperimentalCondition.CONTROLLED,
        series_property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        build_settings=CompilerSettings(
            compiler="rustc",
            compiler_version="1",
            flags=("-O",),
            optimization_level="3",
        ),
        hardware_id="host",
        host_attributes=host,
        worker_identity="worker",
        worker_architecture=architecture,
        hardware_class_id="class",
        virtualization_mode="applehv",
        emulation_mode=("rosetta" if comparability == WorkerComparability.EMULATED_NOT_COMPARABLE else "none"),
        worker_comparability=comparability,
        undetermined_comparability_facts=("virtualization_mode",) if comparability == WorkerComparability.UNKNOWN else (),
        cpuset=(0,),
        measured_repetition_count=len(samples),
        warmup_repetition_count=0,
        per_repetition_time_limit_ms=1000,
        runtime_measure="elapsed-wall-clock",
        runtime_unit="nanoseconds",
        workload_hash={"algorithm": "sha256", "hex": "a" * 64},
        workload_input_count=1,
        repetitions=repetitions,
        concurrent_activity=ConcurrentActivity(
            other_run_count=0,
            other_performance_record_count=0,
            peak_concurrent_measurements=1,
        ),
        status=PerformanceStatus.VALID,
    )


# Feature: spark-creusot-controlled-benchmark, Property 52: Non-comparable workers preserve function but never enter headline timing
# **Validates: Requirements 52.7, 52.8, 52.9, 52.10, 52.11, 52.12, 52.13, 52.14**
@given(
    comparability=st.sampled_from(
        (
            WorkerComparability.VIRTUALIZED_NOT_COMPARABLE,
            WorkerComparability.EMULATED_NOT_COMPARABLE,
            WorkerComparability.UNKNOWN,
        )
    ),
    architecture=st.sampled_from(("arm64", "x86_64")),
    samples=st.lists(st.integers(min_value=1, max_value=10**9), min_size=1, max_size=5).map(tuple),
)
def test_property_52_noncomparable_workers_preserve_function_but_not_timing(
    comparability: WorkerComparability,
    architecture: str,
    samples: tuple[int, ...],
) -> None:
    """Property 52 keeps raw evidence while headline statistics omit it."""

    record = performance_record(comparability, architecture, samples)
    before = record.measured_times_ns()
    results = derive_performance_metrics(
        (PerformanceRecordEntry(record_id=uuid4(), record=record),),
        quartile_method="linear",
        unit="nanoseconds",
        noise_threshold=Decimal("1"),
    )
    row = results.rows[0]
    assert record.measured_times_ns() == before == samples
    assert row.statistics.sample_count == 0
    assert row.statistics.median.reason_code == "worker-not-timing-comparable"
    assert row.ratio_to_baseline.value.reason_code == "worker-not-timing-comparable"
    assert results.omitted_counts[0].omitted_repetitions == len(samples)
    assert results.omitted_counts[0].worker_comparability == comparability
    assert results.omitted_counts[0].worker_architecture == architecture

    identity = WorkerTimingIdentity(
        worker_identity="worker",
        hardware_class_id="class",
        architecture=architecture,
        comparability=comparability,
    )
    assert not timing_pairing(identity, identity).comparable

    other_partition = identity.model_copy(
        update={"architecture": "arm64" if architecture == "x86_64" else "x86_64"}
    )
    assert not timing_pairing(identity, other_partition).comparable
