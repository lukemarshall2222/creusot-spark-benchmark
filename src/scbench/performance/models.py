"""Strict records shared by performance coordination, execution, and metrics."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from scbench.config.models import CompilerSettings
from scbench.core import (
    ExperimentalCondition,
    Hash,
    PropertyLevel,
    StrictModel,
    Unavailable,
    WorkerComparability,
)
from scbench.corpus.models import BaselineLanguage, DataFixture, TaskVersionReference
from scbench.execution.test_vectors import TestVectorResult

PERFORMANCE_RECORD_SCHEMA_VERSION = "performance-record-v1"


class PerformanceVariant(StrEnum):
    SPARK_CHECKS_ENABLED = "spark-checks-enabled"
    SPARK_CHECKS_SUPPRESSED = "spark-checks-suppressed"
    CREUSOT_RELEASE = "creusot-release"
    UNVERIFIED_BASELINE = "unverified-baseline"


class PerformanceStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    REFUSED = "refused"


class RepetitionKind(StrEnum):
    WARMUP = "warmup"
    MEASURED = "measured"


class InputExecutionStatus(StrEnum):
    PASSED = "passed"
    OUTPUT_MISMATCH = "output-mismatch"
    EARLY_TERMINATION = "early-termination"
    TIME_LIMIT = "time-limit"
    NOT_EXECUTED = "not-executed"


class HostAttributes(StrictModel):
    cpu_architecture: str = Field(min_length=1)
    cpu_model: str = Field(min_length=1)
    physical_cores: int = Field(ge=1)
    logical_cores: int = Field(ge=1)
    memory_bytes: int = Field(ge=1)
    kernel: str = Field(min_length=1)
    oci_runtime: str = Field(min_length=1)
    machine_type: Literal["bare-metal", "virtual-machine"]
    frequency_governor: str = Field(min_length=1)
    turbo_boost: Literal["enabled", "disabled"]
    smt: Literal["enabled", "disabled"]


class ConcurrentActivity(StrictModel):
    other_run_count: int = Field(ge=0)
    other_performance_record_count: int = Field(ge=0)
    peak_concurrent_measurements: int = Field(ge=0)


class PerformanceFailure(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    repetition_kind: RepetitionKind | None = None
    repetition_number: int | None = Field(default=None, ge=1)
    workload_input_index: int | None = Field(default=None, ge=0)
    expected: DataFixture | None = None
    observed: DataFixture | None = None


class WorkloadInputExecution(StrictModel):
    workload_input_index: int = Field(ge=0)
    status: InputExecutionStatus
    expected: DataFixture
    observed: DataFixture | None = None
    detail: str | None = None


class PerformanceRepetition(StrictModel):
    kind: RepetitionKind
    number: int = Field(ge=1)
    inputs: tuple[WorkloadInputExecution, ...]
    wall_time_ns: Unavailable[int]


class PerformanceRecord(StrictModel):
    """Immutable payload for one variant measurement or refusal."""

    request_id: UUID
    task_version: TaskVersionReference
    variant: PerformanceVariant
    source_revision: str | None = None
    baseline_language: BaselineLanguage | None = None
    qualifying_run_id: UUID | None = None
    qualifying_experimental_condition: ExperimentalCondition | None = None
    qualifying_property_level: PropertyLevel | None = None
    series_experimental_condition: ExperimentalCondition
    series_property_level: PropertyLevel
    image_manifest_digest: Hash | None = None
    build_settings: CompilerSettings | None = None
    hardware_id: str | None = None
    host_attributes: HostAttributes | None = None
    worker_identity: str | None = None
    worker_architecture: str | None = None
    hardware_class_id: str | None = None
    virtualization_mode: str | None = None
    emulation_mode: str | None = None
    worker_comparability: WorkerComparability = WorkerComparability.UNKNOWN
    undetermined_comparability_facts: tuple[str, ...] = ("worker_observation",)
    controller_macos_release: str | None = None
    controller_architecture: str | None = None
    provider_name: str | None = None
    provider_version: str | None = None
    cpuset: tuple[int, ...] | None = None
    measured_repetition_count: int | None = Field(default=None, ge=1)
    warmup_repetition_count: int | None = Field(default=None, ge=0)
    per_repetition_time_limit_ms: int | None = Field(default=None, ge=0)
    runtime_measure: str | None = None
    runtime_unit: str | None = None
    workload_hash: Hash | None = None
    workload_input_count: int | None = Field(default=None, ge=0)
    repetitions: tuple[PerformanceRepetition, ...] = ()
    baseline_test_results: tuple[TestVectorResult, ...] = ()
    build_output_paths: tuple[str, ...] = ()
    concurrent_activity: ConcurrentActivity | None = None
    status: PerformanceStatus
    reasons: tuple[PerformanceFailure, ...] = ()

    @model_validator(mode="after")
    def validate_status_and_sample(self) -> Self:
        if self.variant == PerformanceVariant.UNVERIFIED_BASELINE:
            if self.baseline_language is None and self.status != PerformanceStatus.REFUSED:
                raise ValueError("baseline measurements require the baseline language")
            if self.qualifying_run_id is not None:
                raise ValueError("the unverified baseline cannot reference a qualifying Run")
        elif self.status != PerformanceStatus.REFUSED:
            if (
                self.qualifying_run_id is None
                or self.qualifying_experimental_condition is None
                or self.qualifying_property_level is None
            ):
                raise ValueError("verified variants require a qualifying Run and its condition/property")
        if self.status == PerformanceStatus.VALID and self.reasons:
            raise ValueError("a valid Performance_Record cannot carry failure reasons")
        if self.status != PerformanceStatus.VALID and not self.reasons:
            raise ValueError("an invalid or refused Performance_Record requires a reason")
        if self.status == PerformanceStatus.REFUSED:
            if self.repetitions:
                raise ValueError("a refused measurement cannot contain repetitions")
            return self
        required = (
            self.source_revision,
            self.build_settings,
            self.hardware_id,
            self.host_attributes,
            self.measured_repetition_count,
            self.warmup_repetition_count,
            self.per_repetition_time_limit_ms,
            self.workload_hash,
            self.workload_input_count,
            self.concurrent_activity,
        )
        if any(value is None for value in required):
            raise ValueError("started measurements require complete source, build, host, workload, and activity evidence")
        warmups = tuple(item for item in self.repetitions if item.kind == RepetitionKind.WARMUP)
        measured = tuple(item for item in self.repetitions if item.kind == RepetitionKind.MEASURED)
        if len(warmups) != self.warmup_repetition_count or len(measured) != self.measured_repetition_count:
            raise ValueError("repetitions must contain the configured warm-up and measured counts")
        for expected_kind, population in (
            (RepetitionKind.WARMUP, warmups),
            (RepetitionKind.MEASURED, measured),
        ):
            if tuple(item.number for item in population) != tuple(range(1, len(population) + 1)):
                raise ValueError(f"{expected_kind.value} repetition numbers must be contiguous")
            for repetition in population:
                indexes = tuple(item.workload_input_index for item in repetition.inputs)
                if indexes != tuple(range(self.workload_input_count)):
                    raise ValueError("every repetition must contain every Workload input exactly once")
        if self.status == PerformanceStatus.VALID:
            if any(
                item.status != InputExecutionStatus.PASSED
                for repetition in self.repetitions
                for item in repetition.inputs
            ):
                raise ValueError("valid measurements may contain only passing input executions")
            if any(item.wall_time_ns.state != "value" for item in measured):
                raise ValueError("every valid measured repetition requires wall-clock time")
        return self

    def measured_times_ns(self) -> tuple[int, ...]:
        if self.status != PerformanceStatus.VALID:
            return ()
        return tuple(
            repetition.wall_time_ns.value
            for repetition in self.repetitions
            if repetition.kind == RepetitionKind.MEASURED
            and repetition.wall_time_ns.state == "value"
        )
