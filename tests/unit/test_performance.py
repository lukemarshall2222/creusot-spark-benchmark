from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from scbench.config.models import (
    Approvable,
    ApprovalStatus,
    CompilerSettings,
    ConfigDurationMs,
    HardwareClass,
    OutputComparisonRule,
    PerformanceQualification,
    PerformanceSettings,
    PerformanceVariantSettings,
)
from scbench.core import ExperimentalCondition, PropertyLevel, Unavailable, WorkerComparability
from scbench.corpus.models import JsonFixture
from scbench.execution import TestBuildResult as BuildResult, VectorObservation
from scbench.metrics import PerformanceRecordEntry, calculate_performance_statistics, derive_performance_metrics
from scbench.ops import InMemoryOperationsStore, ReservationConflict
from scbench.performance import (
    BuildValidationResult,
    ConcurrentActivity,
    HostAttributes,
    InputExecutionStatus,
    PerformanceCoordinator,
    PerformanceFailure,
    PerformanceInputObservation,
    PerformancePreparation,
    PerformanceRecord,
    PerformanceRepetition,
    PerformanceRequest,
    PerformanceRunner,
    PerformanceStatus,
    PerformanceVariant,
    RepetitionKind,
    VariantBuilder,
    WorkloadInputExecution,
    compiler_setting_failures,
)
from scbench.store import InMemoryResultsStore, RecordType
from tests.gate_helpers import gate_run, gate_task


def compiler() -> CompilerSettings:
    return CompilerSettings(compiler="rustc", compiler_version="1.80", flags=["-C", "target-cpu=native"], optimization_level="3")


def settings(*, measured: int = 2, warmups: int = 1, limit_ms: int = 1000) -> PerformanceSettings:
    return PerformanceSettings(
        measured_repetitions=measured,
        warmup_repetitions=warmups,
        per_repetition_time_limit=ConfigDurationMs(limit_ms),
        noise_threshold="0.1",
        unit="milliseconds",
        quartile_method="linear",
        variants=[
            PerformanceVariantSettings(variant=variant.value, build=compiler())
            for variant in PerformanceVariant
        ],
        qualifying_run=Approvable(
            status=ApprovalStatus.APPROVED,
            value=PerformanceQualification(
                condition=ExperimentalCondition.CONTROLLED,
                property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
            ),
        ),
        require_exclusive_host=Approvable(status=ApprovalStatus.APPROVED, value=True),
    )


def hardware(cpuset=frozenset({0})) -> HardwareClass:
    return HardwareClass(
        cpu_architecture="x86_64", cpu_model="test", physical_cores=2, logical_cores=2,
        memory_bytes=1024, kernel="linux", oci_runtime="podman", machine_type="bare-metal",
        frequency_governor="performance", turbo_boost="disabled", smt="disabled", cpuset=cpuset,
    )


def host() -> HostAttributes:
    return HostAttributes(**hardware().model_dump(exclude={"cpuset"}))


def store_qualifying_run(store: InMemoryResultsStore, *, condition=ExperimentalCondition.CONTROLLED, level=PropertyLevel.FUNCTIONAL_CORRECTNESS):
    run = gate_run().model_copy(update={"experimental_condition": condition, "property_level": level})
    return store.append(RecordType.RUN, "run-record-v1", run, idempotency_key=str(uuid4()))


def coordinator(store=None, operations=None, configured=None):
    return PerformanceCoordinator(
        results=store or InMemoryResultsStore(), operations=operations or InMemoryOperationsStore(),
        settings=configured or settings(), hardware_class=hardware(),
    )


def request(variant=PerformanceVariant.CREUSOT_RELEASE):
    task = gate_task()
    return task, PerformanceRequest(
        task_version={"task_id": task.task_id, "version": task.version},
        variant=variant,
        solution_commit="a" * 40 if variant != PerformanceVariant.UNVERIFIED_BASELINE else None,
        baseline_source_hash=(task.unverified_baseline.source.content_hash if variant == PerformanceVariant.UNVERIFIED_BASELINE else None),
    )


def preparation(*, configured=None, store=None, operations=None):
    store = store or InMemoryResultsStore()
    operations = operations or InMemoryOperationsStore()
    store_qualifying_run(store)
    task, perf_request = request()
    result = coordinator(store, operations, configured).prepare(
        perf_request, task=task, hardware_id="host-1", host_attributes=host(), effective_cpuset=frozenset({0})
    )
    assert result.preparation is not None
    return result.preparation, store


def exact_output() -> OutputComparisonRule:
    return OutputComparisonRule(kind="exact-json")


class BuildExecutor:
    def __init__(self, *, build_ok=True, observation=None):
        self.build_ok = build_ok
        self.observation = observation

    def compile_variant(self, **kwargs):
        return BuildResult(succeeded=self.build_ok, executable="program" if self.build_ok else None)

    def run_baseline_test_vector(self, build, vector, **kwargs):
        return self.observation or VectorObservation(completed=True, output=vector.expected_output)


class WorkloadExecutor:
    def __init__(self, observation=None):
        self.observation = observation

    def run_workload_input(self, *, workload_input, **kwargs):
        return self.observation or PerformanceInputObservation(completed=True, output=workload_input.expected_output)


class TickClock:
    def __init__(self, step=1_000_000):
        self.value = 0
        self.step = step

    def __call__(self):
        self.value += self.step
        return self.value


def test_qualification_requires_configured_condition_and_property_level() -> None:
    store = InMemoryResultsStore()
    store_qualifying_run(store, condition=ExperimentalCondition.OUT_OF_THE_BOX)
    task, perf_request = request()
    result = coordinator(store=store).prepare(
        perf_request, task=task, hardware_id="host-1", host_attributes=host(), effective_cpuset=frozenset({0})
    )
    payload = PerformanceRecord.model_validate(result.refused_record.decoded_payload())
    assert payload.status == PerformanceStatus.REFUSED
    assert {reason.code for reason in payload.reasons} == {"commit-not-qualified"}


def test_reservation_pins_hardware_and_cpuset() -> None:
    operations = InMemoryOperationsStore()
    first = operations.reserve_performance_series(task_id="task", task_version="1", hardware_id="host-1", cpuset=frozenset({0}))
    assert operations.reserve_performance_series(task_id="task", task_version="1", hardware_id="host-1", cpuset=frozenset({0})) == first
    try:
        operations.reserve_performance_series(task_id="task", task_version="1", hardware_id="host-2", cpuset=frozenset({0}))
    except ReservationConflict:
        pass
    else:
        raise AssertionError("host mismatch must be refused")


def test_coordinator_refuses_cpuset_mismatch() -> None:
    store = InMemoryResultsStore()
    store_qualifying_run(store)
    task, perf_request = request()
    result = coordinator(store=store).prepare(
        perf_request, task=task, hardware_id="host-1", host_attributes=host(), effective_cpuset=frozenset({1})
    )
    payload = PerformanceRecord.model_validate(result.refused_record.decoded_payload())
    assert "cpuset-mismatch" in {reason.code for reason in payload.reasons}


def test_coordinator_refuses_host_different_from_prior_performance_record() -> None:
    store = InMemoryResultsStore()
    store_qualifying_run(store)
    prior = metric_record(PerformanceVariant.CREUSOT_RELEASE, (10, 10), hardware_id="host-1")
    store.append(RecordType.PERFORMANCE, "performance-record-v1", prior, idempotency_key="prior-performance")
    task, perf_request = request()
    result = coordinator(store=store).prepare(
        perf_request, task=task, hardware_id="host-2", host_attributes=host(), effective_cpuset=frozenset({0})
    )
    payload = PerformanceRecord.model_validate(result.refused_record.decoded_payload())
    assert "hardware-id-mismatch" in {reason.code for reason in payload.reasons}


def test_coordinator_refuses_absent_baseline() -> None:
    task, _ = request(PerformanceVariant.UNVERIFIED_BASELINE)
    task_without_baseline = task.model_copy(update={"unverified_baseline": None})
    perf_request = PerformanceRequest(
        task_version={"task_id": task.task_id, "version": task.version},
        variant=PerformanceVariant.UNVERIFIED_BASELINE,
    )
    result = coordinator().prepare(
        perf_request, task=task_without_baseline, hardware_id="host-1",
        host_attributes=host(), effective_cpuset=frozenset({0}),
    )
    payload = PerformanceRecord.model_validate(result.refused_record.decoded_payload())
    assert {"baseline-missing", "baseline-source-missing"} <= {reason.code for reason in payload.reasons}


def test_compiler_absence_and_mismatch_are_refusal_failures() -> None:
    assert compiler_setting_failures(compiler(), discovered_compiler_version=None)[0].code == "compiler-version-absent"
    assert compiler_setting_failures(compiler(), discovered_compiler_version="wrong")[0].code == "compiler-version-mismatch"


def test_baseline_build_flags_failed_and_not_executed_vectors(tmp_path: Path) -> None:
    task, _ = request(PerformanceVariant.UNVERIFIED_BASELINE)
    result = VariantBuilder(BuildExecutor(build_ok=False)).build(
        variant=PerformanceVariant.UNVERIFIED_BASELINE,
        source_revision=task.unverified_baseline.source.content_hash.hex,
        settings=compiler(), discovered_compiler_version="1.80", output_root=tmp_path,
        baseline_test_vectors=task.test_vectors, baseline_test_timeout_ms=100,
        output_comparison=exact_output(),
    )
    assert {failure.code for failure in result.failures} == {"build-failed", "baseline-test-not-executed"}
    assert result.baseline_test_results[0].status.value == "not executed"


def test_baseline_output_failure_identifies_test_vector(tmp_path: Path) -> None:
    task, _ = request(PerformanceVariant.UNVERIFIED_BASELINE)
    wrong = JsonFixture(kind="json", value="definitely-wrong")
    result = VariantBuilder(BuildExecutor(observation=VectorObservation(completed=True, output=wrong))).build(
        variant=PerformanceVariant.UNVERIFIED_BASELINE,
        source_revision=task.unverified_baseline.source.content_hash.hex,
        settings=compiler(), discovered_compiler_version="1.80", output_root=tmp_path,
        baseline_test_vectors=task.test_vectors, baseline_test_timeout_ms=100,
        output_comparison=exact_output(),
    )
    assert result.failures[0].code == "baseline-test-failed"
    assert task.test_vectors[0].test_vector_id in result.failures[0].message


def run_measurement(*, configured=None, executor=None):
    configured = configured or settings()
    prep, store = preparation(configured=configured)
    build = BuildValidationResult(
        variant=prep.request.variant, source_revision="a" * 40, settings=compiler(),
        build=BuildResult(succeeded=True, executable="program"),
    )
    envelope = PerformanceRunner(
        results=store, settings=configured, executor=executor or WorkloadExecutor(), monotonic_ns=TickClock()
    ).run(
        prep, build=build, output_comparison=exact_output(),
        concurrent_activity=ConcurrentActivity(other_run_count=1, other_performance_record_count=2, peak_concurrent_measurements=3),
    )
    return envelope, PerformanceRecord.model_validate(envelope.decoded_payload())


def test_warmups_are_recorded_but_excluded_from_measured_sample() -> None:
    _, record = run_measurement()
    assert record.status == PerformanceStatus.VALID
    assert [item.kind for item in record.repetitions] == [RepetitionKind.WARMUP, RepetitionKind.MEASURED, RepetitionKind.MEASURED]
    assert len(record.measured_times_ns()) == 2
    assert record.concurrent_activity.other_run_count == 1


def test_repetition_timeout_and_output_mismatch_are_invalid() -> None:
    timeout_settings = settings(measured=1, warmups=0, limit_ms=0)
    _, timed_out = run_measurement(configured=timeout_settings)
    assert timed_out.status == PerformanceStatus.INVALID
    assert timed_out.reasons[0].code == "repetition-time-limit"

    wrong = gate_task().workload.inputs[0].input
    _, mismatched = run_measurement(executor=WorkloadExecutor(PerformanceInputObservation(completed=True, output=wrong)))
    assert mismatched.status == PerformanceStatus.INVALID
    assert mismatched.reasons[0].code == "output-mismatch"
    assert mismatched.reasons[0].workload_input_index == 0


def metric_record(variant, samples, *, hardware_id="host-1", status=PerformanceStatus.VALID, reasons=()):
    task = gate_task()
    reps = tuple(
        PerformanceRepetition(
            kind=RepetitionKind.MEASURED, number=index + 1,
            inputs=(WorkloadInputExecution(
                workload_input_index=0, status=InputExecutionStatus.PASSED,
                expected=task.workload.inputs[0].expected_output,
                observed=task.workload.inputs[0].expected_output,
            ),),
            wall_time_ns=Unavailable.with_value(value),
        )
        for index, value in enumerate(samples)
    )
    if status == PerformanceStatus.INVALID:
        reps = tuple(
            item.model_copy(update={"inputs": (item.inputs[0].model_copy(update={"status": InputExecutionStatus.OUTPUT_MISMATCH}),)})
            for item in reps
        )
    return PerformanceRecord(
        request_id=uuid4(), task_version={"task_id": "task", "version": "1"}, variant=variant,
        source_revision="b" * 64 if variant == PerformanceVariant.UNVERIFIED_BASELINE else "a" * 40,
        baseline_language=task.unverified_baseline.language if variant == PerformanceVariant.UNVERIFIED_BASELINE else None,
        qualifying_run_id=None if variant == PerformanceVariant.UNVERIFIED_BASELINE else uuid4(),
        qualifying_experimental_condition=None if variant == PerformanceVariant.UNVERIFIED_BASELINE else ExperimentalCondition.CONTROLLED,
        qualifying_property_level=None if variant == PerformanceVariant.UNVERIFIED_BASELINE else PropertyLevel.FUNCTIONAL_CORRECTNESS,
        series_experimental_condition=ExperimentalCondition.CONTROLLED,
        series_property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        build_settings=compiler(), hardware_id=hardware_id, host_attributes=host(),
        worker_identity=hardware_id, worker_architecture="x86_64",
        hardware_class_id="test-native", virtualization_mode="none", emulation_mode="none",
        worker_comparability=WorkerComparability.NATIVE_LINUX_COMPARABLE,
        undetermined_comparability_facts=(), cpuset=(0,),
        measured_repetition_count=len(samples), warmup_repetition_count=0, per_repetition_time_limit_ms=1000,
        runtime_measure="elapsed-wall-clock", runtime_unit="nanoseconds", workload_hash=task.content_hash,
        workload_input_count=1, repetitions=reps,
        concurrent_activity=ConcurrentActivity(other_run_count=0, other_performance_record_count=0, peak_concurrent_measurements=1),
        status=status, reasons=reasons,
    )


def test_zero_and_one_sample_statistics_and_cv_threshold_equality() -> None:
    empty = calculate_performance_statistics((), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("1"))
    assert empty.sample_count == 0 and empty.median.state == "unavailable"
    one = calculate_performance_statistics((5,), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("0"))
    assert one.median.value == 5 and one.coefficient_of_variation.state == "unavailable"
    sample = (0, 2)
    exact_cv = Decimal(2).sqrt()
    equal = calculate_performance_statistics(sample, quartile_method="linear", unit="nanoseconds", noise_threshold=exact_cv)
    assert equal.coefficient_of_variation.value == exact_cv
    assert not equal.noisy


def test_baseline_pairing_and_non_positive_baseline_median() -> None:
    variant = PerformanceRecordEntry(record_id=uuid4(), record=metric_record(PerformanceVariant.CREUSOT_RELEASE, (20, 20)))
    wrong_host = PerformanceRecordEntry(record_id=uuid4(), record=metric_record(PerformanceVariant.UNVERIFIED_BASELINE, (10, 10), hardware_id="other"))
    paired = derive_performance_metrics((variant, wrong_host), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("1"))
    assert paired.rows[0].ratio_to_baseline.value.reason_code == "baseline-missing"

    zero = PerformanceRecordEntry(record_id=uuid4(), record=metric_record(PerformanceVariant.UNVERIFIED_BASELINE, (0, 0)))
    result = derive_performance_metrics((variant, zero), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("1"))
    assert result.rows[0].ratio_to_baseline.value.reason_code == "non-positive-baseline-median"

    baseline = PerformanceRecordEntry(record_id=uuid4(), record=metric_record(PerformanceVariant.UNVERIFIED_BASELINE, (10, 10)))
    result = derive_performance_metrics((variant, baseline), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("1"))
    assert result.rows[0].ratio_to_baseline.value.value == Decimal(2)
    assert result.rows[0].ratio_to_baseline.baseline_record_id == baseline.record_id


def test_invalid_records_are_listed_and_spark_variants_remain_separate() -> None:
    reason = PerformanceFailure(code="output-mismatch", message="wrong output")
    invalid = PerformanceRecordEntry(
        record_id=uuid4(),
        record=metric_record(PerformanceVariant.SPARK_CHECKS_ENABLED, (1,), status=PerformanceStatus.INVALID, reasons=(reason,)),
    )
    suppressed = PerformanceRecordEntry(record_id=uuid4(), record=metric_record(PerformanceVariant.SPARK_CHECKS_SUPPRESSED, (2,)))
    result = derive_performance_metrics((invalid, suppressed), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("1"))
    assert result.invalid_records[0].record_id == invalid.record_id
    assert [row.variant for row in result.rows] == [PerformanceVariant.SPARK_CHECKS_SUPPRESSED]
