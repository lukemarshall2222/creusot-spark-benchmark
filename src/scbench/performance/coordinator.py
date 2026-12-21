"""Qualification and per-Task-version host reservation for performance series."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import Field

from scbench.config.models import HardwareClass, PerformanceSettings, PerformanceVariantSettings
from scbench.core import Hash, StrictModel, TaskOutcome, Tool, Track, WorkerComparability
from scbench.corpus.models import TaskVersion, TaskVersionReference
from scbench.ops import OperationsStore, PerformanceHostReservation, ReservationConflict
from scbench.performance.models import (
    HostAttributes,
    PERFORMANCE_RECORD_SCHEMA_VERSION,
    PerformanceFailure,
    PerformanceRecord,
    PerformanceStatus,
    PerformanceVariant,
)
from scbench.run.models import RunRecord
from scbench.store import RecordEnvelope, RecordType, ResultsStore, effective_record


class PerformanceRequest(StrictModel):
    request_id: UUID = Field(default_factory=uuid4)
    task_version: TaskVersionReference
    variant: PerformanceVariant
    solution_commit: str | None = None
    baseline_source_hash: Hash | None = None
    image_manifest_digest: Hash | None = None


class QualifiedRun(StrictModel):
    record_id: UUID
    run: RunRecord


class PerformancePreparation(StrictModel):
    request: PerformanceRequest
    task: TaskVersion
    variant_settings: PerformanceVariantSettings
    qualifying_run: QualifiedRun | None
    hardware_id: str
    host_attributes: HostAttributes
    cpuset: frozenset[int] | None
    worker_identity: str
    worker_architecture: str
    hardware_class_id: str | None
    virtualization_mode: str | None
    emulation_mode: str | None
    worker_comparability: WorkerComparability
    undetermined_comparability_facts: tuple[str, ...]
    provider_name: str | None
    provider_version: str | None
    controller_macos_release: str | None
    controller_architecture: str | None
    reservation: PerformanceHostReservation


@dataclass(frozen=True, slots=True)
class CoordinationResult:
    preparation: PerformancePreparation | None = None
    refused_record: RecordEnvelope | None = None


_VARIANT_TOOL = {
    PerformanceVariant.SPARK_CHECKS_ENABLED: Tool.GNATPROVE,
    PerformanceVariant.SPARK_CHECKS_SUPPRESSED: Tool.GNATPROVE,
    PerformanceVariant.CREUSOT_RELEASE: Tool.CREUSOT,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def host_mismatches(expected: HardwareClass, actual: HostAttributes) -> tuple[str, ...]:
    expected_values = expected.model_dump(mode="python", exclude={"cpuset"})
    actual_values = actual.model_dump(mode="python")
    return tuple(
        f"{name}: expected {expected_values[name]!r}, found {actual_values[name]!r}"
        for name in expected_values
        if expected_values[name] != actual_values[name]
    )


class PerformanceCoordinator:
    def __init__(
        self,
        *,
        results: ResultsStore,
        operations: OperationsStore,
        settings: PerformanceSettings,
        hardware_class: HardwareClass,
    ) -> None:
        self.results = results
        self.operations = operations
        self.settings = settings
        self.hardware_class = hardware_class

    def _variant_settings(self, variant: PerformanceVariant) -> PerformanceVariantSettings | None:
        return next((item for item in self.settings.variants if item.variant == variant.value), None)

    def _qualifying_run(self, request: PerformanceRequest) -> QualifiedRun | None:
        tool = _VARIANT_TOOL.get(request.variant)
        if tool is None or request.solution_commit is None:
            return None
        candidates: list[tuple[int, QualifiedRun]] = []
        for envelope in self.results.records(RecordType.RUN):
            try:
                payload = effective_record(self.results, envelope.record_id).effective_payload
                run = RunRecord.model_validate(payload)
            except (ValueError, KeyError):
                continue
            if (
                run.task_version == request.task_version
                and run.tool == tool
                and run.solution_commit == request.solution_commit
                and run.experimental_condition == self.settings.qualifying_run.value.condition
                and run.property_level == self.settings.qualifying_run.value.property_level
                and run.task_outcome == TaskOutcome.FULLY_VERIFIED
                and not run.exclusion_flags
            ):
                candidates.append((envelope.write_sequence, QualifiedRun(record_id=envelope.record_id, run=run)))
        return max(candidates, key=lambda item: item[0])[1] if candidates else None

    def _prior_records(self, task: TaskVersionReference) -> tuple[PerformanceRecord, ...]:
        records: list[PerformanceRecord] = []
        for envelope in self.results.records(RecordType.PERFORMANCE):
            try:
                record = PerformanceRecord.model_validate(
                    effective_record(self.results, envelope.record_id).effective_payload
                )
            except (ValueError, KeyError):
                continue
            if record.task_version == task and record.status != PerformanceStatus.REFUSED:
                records.append(record)
        return tuple(records)

    def _refuse(
        self,
        request: PerformanceRequest,
        reasons: tuple[PerformanceFailure, ...],
        *,
        task: TaskVersion,
        host: HostAttributes | None = None,
        hardware_id: str | None = None,
        cpuset: frozenset[int] | None = None,
        variant_settings: PerformanceVariantSettings | None = None,
    ) -> RecordEnvelope:
        record = PerformanceRecord(
            request_id=request.request_id,
            task_version=request.task_version,
            variant=request.variant,
            source_revision=(
                request.baseline_source_hash.hex
                if request.variant == PerformanceVariant.UNVERIFIED_BASELINE and request.baseline_source_hash
                else request.solution_commit
            ),
            baseline_language=(
                task.unverified_baseline.language
                if request.variant == PerformanceVariant.UNVERIFIED_BASELINE
                and task.unverified_baseline is not None
                else None
            ),
            series_experimental_condition=self.settings.qualifying_run.value.condition,
            series_property_level=self.settings.qualifying_run.value.property_level,
            image_manifest_digest=request.image_manifest_digest,
            build_settings=variant_settings.build if variant_settings else None,
            hardware_id=hardware_id,
            host_attributes=host,
            cpuset=tuple(sorted(cpuset)) if cpuset is not None else None,
            measured_repetition_count=self.settings.measured_repetitions,
            warmup_repetition_count=self.settings.warmup_repetitions,
            per_repetition_time_limit_ms=self.settings.per_repetition_time_limit.root,
            runtime_measure=self.settings.runtime_measure,
            runtime_unit=self.settings.unit,
            workload_hash=task.content_hash,
            workload_input_count=len(task.workload.inputs),
            status=PerformanceStatus.REFUSED,
            reasons=reasons,
        )
        return self.results.append(
            RecordType.PERFORMANCE,
            PERFORMANCE_RECORD_SCHEMA_VERSION,
            record,
            idempotency_key=f"performance:{request.request_id}",
        )

    def prepare(
        self,
        request: PerformanceRequest,
        *,
        task: TaskVersion,
        hardware_id: str,
        host_attributes: HostAttributes,
        effective_cpuset: frozenset[int] | None,
        worker_identity: str | None = None,
        worker_architecture: str | None = None,
        hardware_class_id: str | None = None,
        virtualization_mode: str | None = None,
        emulation_mode: str | None = None,
        worker_comparability: WorkerComparability | None = None,
        undetermined_comparability_facts: tuple[str, ...] = (),
        provider_name: str | None = None,
        provider_version: str | None = None,
        controller_macos_release: str | None = None,
        controller_architecture: str | None = None,
        track7_expressible_for_both: bool = False,
    ) -> CoordinationResult:
        reasons: list[PerformanceFailure] = []
        variant_settings = self._variant_settings(request.variant)
        in_scope = task.track in {Track.SHARED_ALGORITHMS, Track.OWNERSHIP_AND_MUTABLE_BORROWS,
                                  Track.MACHINE_ARITHMETIC_AND_CRYPTO, Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE}
        if task.track == Track.CONCURRENCY_COVERAGE:
            in_scope = track7_expressible_for_both
        if not in_scope:
            reasons.append(PerformanceFailure(code="task-out-of-scope", message="Task is not eligible for performance measurement"))
        if not task.workload.inputs:
            reasons.append(PerformanceFailure(code="workload-missing", message="Task version has no Workload inputs"))
        if task.unverified_baseline is None:
            reasons.append(PerformanceFailure(code="baseline-missing", message="Task version has no Unverified_Baseline"))
        if variant_settings is None:
            reasons.append(PerformanceFailure(code="variant-settings-missing", message=f"no compiler settings are configured for {request.variant.value}"))
        if request.variant == PerformanceVariant.UNVERIFIED_BASELINE:
            expected_hash = task.unverified_baseline.source.content_hash if task.unverified_baseline else None
            if request.baseline_source_hash is None:
                reasons.append(PerformanceFailure(code="baseline-source-missing", message="baseline source hash is required"))
            elif expected_hash is not None and request.baseline_source_hash != expected_hash:
                reasons.append(PerformanceFailure(code="baseline-source-mismatch", message="requested baseline source differs from the Task version"))
            qualifying = None
        else:
            if request.solution_commit is None:
                reasons.append(PerformanceFailure(code="solution-commit-missing", message="verified variants require a Solution commit"))
            qualifying = self._qualifying_run(request)
            if qualifying is None:
                reasons.append(PerformanceFailure(code="commit-not-qualified", message="commit has no fully verified, Headline-Eligible Run under the configured condition and Property_Level"))
        qualifying_worker = qualifying.run.worker if qualifying is not None else None
        if worker_identity is None and qualifying_worker is not None:
            identity = qualifying_worker.authenticated_identity
            worker_identity = identity.value if identity.state == "value" else None
        worker_identity = worker_identity or hardware_id
        if worker_architecture is None and qualifying_worker is not None:
            architecture = qualifying_worker.architecture
            worker_architecture = architecture.value if architecture.state == "value" else None
        worker_architecture = worker_architecture or host_attributes.cpu_architecture
        hardware_class_id = hardware_class_id or (
            qualifying_worker.hardware_class_id if qualifying_worker is not None else None
        )
        virtualization_mode = virtualization_mode or (
            qualifying_worker.virtualization_mode if qualifying_worker is not None else None
        )
        emulation_mode = emulation_mode or (
            qualifying_worker.emulation_mode if qualifying_worker is not None else None
        )
        if worker_comparability is None:
            worker_comparability = (
                qualifying_worker.comparability
                if qualifying_worker is not None
                else WorkerComparability.UNKNOWN
            )
        if not undetermined_comparability_facts and qualifying_worker is not None:
            undetermined_comparability_facts = qualifying_worker.undetermined_comparability_facts
        provider_name = provider_name or (
            qualifying_worker.provider_name if qualifying_worker is not None else None
        )
        provider_version = provider_version or (
            qualifying_worker.provider_version if qualifying_worker is not None else None
        )
        for mismatch in host_mismatches(self.hardware_class, host_attributes):
            reasons.append(PerformanceFailure(code="hardware-class-mismatch", message=mismatch))
        if effective_cpuset != self.hardware_class.cpuset:
            reasons.append(PerformanceFailure(code="cpuset-mismatch", message=f"expected cpuset {sorted(self.hardware_class.cpuset) if self.hardware_class.cpuset is not None else None}, found {sorted(effective_cpuset) if effective_cpuset is not None else None}"))
        prior = self._prior_records(request.task_version)
        prior_hosts = {item.hardware_id for item in prior}
        if prior_hosts and prior_hosts != {hardware_id}:
            reasons.append(PerformanceFailure(code="hardware-id-mismatch", message=f"Task-version series is pinned to {sorted(prior_hosts)}, not {hardware_id!r}"))
        if request.variant in {PerformanceVariant.SPARK_CHECKS_ENABLED, PerformanceVariant.SPARK_CHECKS_SUPPRESSED}:
            spark_commits = {
                item.source_revision for item in prior
                if item.variant in {PerformanceVariant.SPARK_CHECKS_ENABLED, PerformanceVariant.SPARK_CHECKS_SUPPRESSED}
            }
            if spark_commits and request.solution_commit not in spark_commits:
                reasons.append(PerformanceFailure(code="spark-commit-mismatch", message="both SPARK variants must use the same Solution commit"))
        reservation = None
        if not reasons:
            try:
                reservation = self.operations.reserve_performance_series(
                    task_id=request.task_version.task_id,
                    task_version=request.task_version.version,
                    hardware_id=hardware_id,
                    cpuset=effective_cpuset,
                )
            except ReservationConflict as error:
                reasons.append(PerformanceFailure(code="host-reservation-mismatch", message=str(error)))
        if reasons:
            return CoordinationResult(refused_record=self._refuse(
                request, tuple(reasons), task=task, host=host_attributes,
                hardware_id=hardware_id, cpuset=effective_cpuset,
                variant_settings=variant_settings,
            ))
        assert variant_settings is not None and reservation is not None
        return CoordinationResult(preparation=PerformancePreparation(
            request=request,
            task=task,
            variant_settings=variant_settings,
            qualifying_run=qualifying,
            hardware_id=hardware_id,
            host_attributes=host_attributes,
            cpuset=effective_cpuset,
            worker_identity=worker_identity,
            worker_architecture=worker_architecture,
            hardware_class_id=hardware_class_id,
            virtualization_mode=virtualization_mode,
            emulation_mode=emulation_mode,
            worker_comparability=worker_comparability,
            undetermined_comparability_facts=undetermined_comparability_facts,
            provider_name=provider_name,
            provider_version=provider_version,
            controller_macos_release=controller_macos_release,
            controller_architecture=controller_architecture,
            reservation=reservation,
        ))
