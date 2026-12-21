"""Warm-up and measured repetition runner with immutable Performance_Records."""

from __future__ import annotations

import time
from typing import Callable, Protocol

from scbench.config.models import OutputComparisonRule, PerformanceSettings
from scbench.core import StrictModel, Unavailable
from scbench.corpus.models import DataFixture, WorkloadInput
from scbench.execution.test_vectors import compare_output
from scbench.performance.builds import BuildValidationResult
from scbench.performance.coordinator import PerformancePreparation
from scbench.performance.models import (
    ConcurrentActivity,
    InputExecutionStatus,
    PERFORMANCE_RECORD_SCHEMA_VERSION,
    PerformanceFailure,
    PerformanceRecord,
    PerformanceRepetition,
    PerformanceStatus,
    PerformanceVariant,
    RepetitionKind,
    WorkloadInputExecution,
)
from scbench.store import RecordEnvelope, RecordType, ResultsStore


class PerformanceInputObservation(StrictModel):
    completed: bool
    timed_out: bool = False
    output: DataFixture | None = None
    exit_status: int | None = None
    detail: str | None = None


class PerformanceExecutor(Protocol):
    def run_workload_input(
        self,
        *,
        variant: PerformanceVariant,
        source_revision: str,
        repetition_kind: RepetitionKind,
        repetition_number: int,
        workload_input_index: int,
        workload_input: WorkloadInput,
        remaining_time_ms: int,
    ) -> PerformanceInputObservation: ...


_REFUSAL_BUILD_CODES = {
    "compiler-settings-missing",
    "compiler-version-absent",
    "compiler-version-mismatch",
    "optimization-level-missing",
}


class PerformanceRunner:
    def __init__(
        self,
        *,
        results: ResultsStore,
        settings: PerformanceSettings,
        executor: PerformanceExecutor,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        self.results = results
        self.settings = settings
        self.executor = executor
        self.monotonic_ns = monotonic_ns

    def _source_revision(self, preparation: PerformancePreparation) -> str:
        request = preparation.request
        if request.variant == PerformanceVariant.UNVERIFIED_BASELINE:
            assert request.baseline_source_hash is not None
            return request.baseline_source_hash.hex
        assert request.solution_commit is not None
        return request.solution_commit

    def _base_record_values(
        self,
        preparation: PerformancePreparation,
        *,
        concurrent_activity: ConcurrentActivity | None,
    ) -> dict:
        request = preparation.request
        qualifying = preparation.qualifying_run
        return {
            "request_id": request.request_id,
            "task_version": request.task_version,
            "variant": request.variant,
            "source_revision": self._source_revision(preparation),
            "baseline_language": (
                preparation.task.unverified_baseline.language
                if request.variant == PerformanceVariant.UNVERIFIED_BASELINE else None
            ),
            "qualifying_run_id": qualifying.record_id if qualifying else None,
            "qualifying_experimental_condition": qualifying.run.experimental_condition if qualifying else None,
            "qualifying_property_level": qualifying.run.property_level if qualifying else None,
            "series_experimental_condition": self.settings.qualifying_run.value.condition,
            "series_property_level": self.settings.qualifying_run.value.property_level,
            "image_manifest_digest": request.image_manifest_digest,
            "build_settings": preparation.variant_settings.build,
            "hardware_id": preparation.hardware_id,
            "host_attributes": preparation.host_attributes,
            "worker_identity": preparation.worker_identity,
            "worker_architecture": preparation.worker_architecture,
            "hardware_class_id": preparation.hardware_class_id,
            "virtualization_mode": preparation.virtualization_mode,
            "emulation_mode": preparation.emulation_mode,
            "worker_comparability": preparation.worker_comparability,
            "undetermined_comparability_facts": preparation.undetermined_comparability_facts,
            "provider_name": preparation.provider_name,
            "provider_version": preparation.provider_version,
            "controller_macos_release": preparation.controller_macos_release,
            "controller_architecture": preparation.controller_architecture,
            "cpuset": tuple(sorted(preparation.cpuset)) if preparation.cpuset is not None else None,
            "measured_repetition_count": self.settings.measured_repetitions,
            "warmup_repetition_count": self.settings.warmup_repetitions,
            "per_repetition_time_limit_ms": self.settings.per_repetition_time_limit.root,
            "runtime_measure": self.settings.runtime_measure,
            "runtime_unit": self.settings.unit,
            "workload_hash": preparation.task.content_hash,
            "workload_input_count": len(preparation.task.workload.inputs),
            "concurrent_activity": concurrent_activity,
        }

    def _append(self, record: PerformanceRecord) -> RecordEnvelope:
        return self.results.append(
            RecordType.PERFORMANCE,
            PERFORMANCE_RECORD_SCHEMA_VERSION,
            record,
            idempotency_key=f"performance:{record.request_id}",
        )

    def _not_executed_repetitions(
        self,
        preparation: PerformancePreparation,
        reason: str,
    ) -> tuple[PerformanceRepetition, ...]:
        repetitions: list[PerformanceRepetition] = []
        for kind, count in (
            (RepetitionKind.WARMUP, self.settings.warmup_repetitions),
            (RepetitionKind.MEASURED, self.settings.measured_repetitions),
        ):
            for number in range(1, count + 1):
                repetitions.append(PerformanceRepetition(
                    kind=kind,
                    number=number,
                    inputs=tuple(
                        WorkloadInputExecution(
                            workload_input_index=index,
                            status=InputExecutionStatus.NOT_EXECUTED,
                            expected=item.expected_output,
                            detail=reason,
                        )
                        for index, item in enumerate(preparation.task.workload.inputs)
                    ),
                    wall_time_ns=Unavailable[int].unavailable("not-executed", reason),
                ))
        return tuple(repetitions)

    def run(
        self,
        preparation: PerformancePreparation,
        *,
        build: BuildValidationResult,
        output_comparison: OutputComparisonRule,
        concurrent_activity: ConcurrentActivity,
    ) -> RecordEnvelope:
        base = self._base_record_values(preparation, concurrent_activity=concurrent_activity)
        if build.failures and any(item.code in _REFUSAL_BUILD_CODES for item in build.failures):
            return self._append(PerformanceRecord(
                **base,
                repetitions=(),
                baseline_test_results=build.baseline_test_results,
                build_output_paths=build.build_output_paths,
                status=PerformanceStatus.REFUSED,
                reasons=build.failures,
            ))
        if not build.usable:
            return self._append(PerformanceRecord(
                **base,
                repetitions=self._not_executed_repetitions(preparation, "variant build or baseline validation failed"),
                baseline_test_results=build.baseline_test_results,
                build_output_paths=build.build_output_paths,
                status=PerformanceStatus.INVALID,
                reasons=build.failures or (PerformanceFailure(code="build-failed", message="Performance_Variant failed to build"),),
            ))

        source_revision = self._source_revision(preparation)
        limit_ns = self.settings.per_repetition_time_limit.root * 1_000_000
        reasons: list[PerformanceFailure] = []
        repetitions: list[PerformanceRepetition] = []
        for kind, count in (
            (RepetitionKind.WARMUP, self.settings.warmup_repetitions),
            (RepetitionKind.MEASURED, self.settings.measured_repetitions),
        ):
            for number in range(1, count + 1):
                started = self.monotonic_ns()
                checks: list[WorkloadInputExecution] = []
                blocked_reason: str | None = None
                for index, workload_input in enumerate(preparation.task.workload.inputs):
                    if blocked_reason is not None:
                        checks.append(WorkloadInputExecution(
                            workload_input_index=index,
                            status=InputExecutionStatus.NOT_EXECUTED,
                            expected=workload_input.expected_output,
                            detail=blocked_reason,
                        ))
                        continue
                    elapsed_ns = max(0, self.monotonic_ns() - started)
                    remaining_ms = max(0, (limit_ns - elapsed_ns) // 1_000_000)
                    observation = self.executor.run_workload_input(
                        variant=preparation.request.variant,
                        source_revision=source_revision,
                        repetition_kind=kind,
                        repetition_number=number,
                        workload_input_index=index,
                        workload_input=workload_input,
                        remaining_time_ms=remaining_ms,
                    )
                    elapsed_ns = max(0, self.monotonic_ns() - started)
                    if observation.timed_out or elapsed_ns > limit_ns:
                        status = InputExecutionStatus.TIME_LIMIT
                        detail = "per-repetition time limit exceeded"
                        code = "repetition-time-limit"
                        blocked_reason = detail
                    elif not observation.completed:
                        status = InputExecutionStatus.EARLY_TERMINATION
                        detail = observation.detail or "terminated before producing an output"
                        code = "early-termination"
                        blocked_reason = detail
                    elif not compare_output(workload_input.expected_output, observation.output, output_comparison):
                        status = InputExecutionStatus.OUTPUT_MISMATCH
                        detail = "observed output differs from the Workload expectation"
                        code = "output-mismatch"
                    else:
                        status = InputExecutionStatus.PASSED
                        detail = None
                        code = None
                    checks.append(WorkloadInputExecution(
                        workload_input_index=index,
                        status=status,
                        expected=workload_input.expected_output,
                        observed=observation.output,
                        detail=detail,
                    ))
                    if code is not None:
                        reasons.append(PerformanceFailure(
                            code=code,
                            message=detail or code,
                            repetition_kind=kind,
                            repetition_number=number,
                            workload_input_index=index,
                            expected=workload_input.expected_output if code == "output-mismatch" else None,
                            observed=observation.output if code == "output-mismatch" else None,
                        ))
                elapsed = max(0, self.monotonic_ns() - started)
                repetitions.append(PerformanceRepetition(
                    kind=kind,
                    number=number,
                    inputs=tuple(checks),
                    wall_time_ns=(
                        Unavailable[int].unavailable("repetition-incomplete", blocked_reason)
                        if blocked_reason is not None
                        else Unavailable.with_value(elapsed)
                    ),
                ))
        status = PerformanceStatus.INVALID if reasons else PerformanceStatus.VALID
        return self._append(PerformanceRecord(
            **base,
            repetitions=tuple(repetitions),
            baseline_test_results=build.baseline_test_results,
            build_output_paths=build.build_output_paths,
            status=status,
            reasons=tuple(reasons),
        ))
