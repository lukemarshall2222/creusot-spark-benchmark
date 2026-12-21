"""Performance sample statistics, baseline ratios, and noise classification."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from pydantic import Field

from scbench.core import Hash, StrictModel, Unavailable, UtcInstant, WorkerComparability
from scbench.metrics.framework import DerivedMetricRecord
from scbench.metrics.statistics import configured_quantile, sample_variation
from scbench.worker.comparability import WorkerTimingIdentity, timing_pairing
from scbench.performance.models import (
    PerformanceFailure,
    PerformanceRecord,
    PerformanceStatus,
    PerformanceVariant,
)


class PerformanceStatistics(StrictModel):
    sample_count: int = Field(ge=0)
    quartile_method: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    minimum: Unavailable[Decimal]
    first_quartile: Unavailable[Decimal]
    median: Unavailable[Decimal]
    third_quartile: Unavailable[Decimal]
    interquartile_range: Unavailable[Decimal]
    maximum: Unavailable[Decimal]
    coefficient_of_variation: Unavailable[Decimal]
    noisy: bool


class PerformanceRatio(StrictModel):
    value: Unavailable[Decimal]
    baseline_record_id: UUID | None = None
    noisy: bool = False


class InvalidPerformanceResult(StrictModel):
    record_id: UUID
    variant: PerformanceVariant
    reasons: tuple[PerformanceFailure, ...]


class PerformanceRecordEntry(StrictModel):
    record_id: UUID
    record: PerformanceRecord


class PerformanceMetricRow(StrictModel):
    record_id: UUID
    variant: PerformanceVariant
    worker_comparability: WorkerComparability
    worker_architecture: str
    statistics: PerformanceStatistics
    ratio_to_baseline: PerformanceRatio


class PerformanceOmissionCount(StrictModel):
    worker_comparability: WorkerComparability
    worker_architecture: str
    omitted_repetitions: int = Field(ge=0)


class PerformanceMetricResults(StrictModel):
    rows: tuple[PerformanceMetricRow, ...]
    invalid_records: tuple[InvalidPerformanceResult, ...]
    omitted_counts: tuple[PerformanceOmissionCount, ...] = ()


def _unavailable_statistics(count: int, quartile_method: str, unit: str) -> PerformanceStatistics:
    value = Unavailable[Decimal].unavailable("no-valid-measured-samples")
    cv = Unavailable[Decimal].unavailable(
        "fewer-than-two-samples" if count == 1 else "no-valid-measured-samples"
    )
    return PerformanceStatistics(
        sample_count=count,
        quartile_method=quartile_method,
        unit=unit,
        minimum=value,
        first_quartile=value,
        median=value,
        third_quartile=value,
        interquartile_range=value,
        maximum=value,
        coefficient_of_variation=cv,
        noisy=False,
    )


def calculate_performance_statistics(
    samples: tuple[int | Decimal, ...] | list[int | Decimal],
    *,
    quartile_method: str,
    unit: str,
    noise_threshold: Decimal,
) -> PerformanceStatistics:
    """Calculate statistics from exactly the supplied valid measured sample."""

    if noise_threshold < 0:
        raise ValueError("noise threshold cannot be negative")
    values = tuple(sorted(Decimal(item) for item in samples))
    if any(item < 0 for item in values):
        raise ValueError("performance samples cannot be negative")
    if not values:
        return _unavailable_statistics(0, quartile_method, unit)
    q1 = configured_quantile(values, Decimal("0.25"), method=quartile_method)
    med = configured_quantile(values, Decimal("0.5"), method=quartile_method)
    q3 = configured_quantile(values, Decimal("0.75"), method=quartile_method)
    variation = sample_variation(values)
    if variation.coefficient_of_variation.state != "value":
        cv = variation.coefficient_of_variation
        noisy = False
    else:
        cv = variation.coefficient_of_variation
        noisy = cv.value > noise_threshold
    return PerformanceStatistics(
        sample_count=len(values),
        quartile_method=quartile_method,
        unit=unit,
        minimum=Unavailable.with_value(values[0]),
        first_quartile=Unavailable.with_value(q1),
        median=Unavailable.with_value(med),
        third_quartile=Unavailable.with_value(q3),
        interquartile_range=Unavailable.with_value(q3 - q1),
        maximum=Unavailable.with_value(values[-1]),
        coefficient_of_variation=cv,
        noisy=noisy,
    )


def _worker_architecture(record: PerformanceRecord) -> str:
    if record.worker_architecture:
        return record.worker_architecture
    if record.host_attributes is not None:
        return record.host_attributes.cpu_architecture
    return "unknown"


def _timing_identity(record: PerformanceRecord) -> WorkerTimingIdentity:
    return WorkerTimingIdentity(
        worker_identity=record.worker_identity or record.hardware_id or "unknown",
        hardware_class_id=record.hardware_class_id,
        architecture=_worker_architecture(record),
        comparability=record.worker_comparability,
    )


def _same_series(
    record: PerformanceRecord,
    baseline: PerformanceRecord,
    *,
    equivalent_worker_groups: tuple[frozenset[str], ...] = (),
) -> bool:
    return (
        baseline.variant == PerformanceVariant.UNVERIFIED_BASELINE
        and baseline.task_version == record.task_version
        and baseline.series_experimental_condition == record.series_experimental_condition
        and baseline.series_property_level == record.series_property_level
        and timing_pairing(
            _timing_identity(record),
            _timing_identity(baseline),
            equivalent_worker_groups=equivalent_worker_groups,
        ).comparable
    )


def derive_performance_metrics(
    entries: tuple[PerformanceRecordEntry, ...],
    *,
    quartile_method: str,
    unit: str,
    noise_threshold: Decimal,
    equivalent_worker_groups: tuple[frozenset[str], ...] = (),
) -> PerformanceMetricResults:
    """Derive rows without pooling variants or invalid Performance_Records."""

    invalid = tuple(
        InvalidPerformanceResult(
            record_id=entry.record_id,
            variant=entry.record.variant,
            reasons=entry.record.reasons,
        )
        for entry in entries
        if entry.record.status == PerformanceStatus.INVALID
    )
    statistics = {
        entry.record_id: (
            calculate_performance_statistics(
                tuple(
                    Decimal(value) / {
                        "nanoseconds": Decimal(1),
                        "microseconds": Decimal(1_000),
                        "milliseconds": Decimal(1_000_000),
                    }[unit]
                    for value in entry.record.measured_times_ns()
                ),
                quartile_method=quartile_method,
                unit=unit,
                noise_threshold=noise_threshold,
            )
            if entry.record.worker_comparability.timing_comparable
            else PerformanceStatistics(
                sample_count=0,
                quartile_method=quartile_method,
                unit=unit,
                minimum=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                first_quartile=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                median=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                third_quartile=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                interquartile_range=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                maximum=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                coefficient_of_variation=Unavailable[Decimal].unavailable("worker-not-timing-comparable"),
                noisy=False,
            )
        )
        for entry in entries
        if entry.record.status == PerformanceStatus.VALID
    }
    rows: list[PerformanceMetricRow] = []
    for entry in entries:
        record = entry.record
        if record.status != PerformanceStatus.VALID:
            continue
        stats = statistics[entry.record_id]
        if record.variant == PerformanceVariant.UNVERIFIED_BASELINE:
            ratio = PerformanceRatio(value=Unavailable.not_applicable("baseline-is-denominator"), noisy=stats.noisy)
        elif not record.worker_comparability.timing_comparable:
            ratio = PerformanceRatio(value=Unavailable.unavailable("worker-not-timing-comparable"))
        else:
            candidates = tuple(
                item
                for item in entries
                if _same_series(
                    record,
                    item.record,
                    equivalent_worker_groups=equivalent_worker_groups,
                )
            )
            valid = tuple(item for item in candidates if item.record.status == PerformanceStatus.VALID)
            if not valid:
                reason = "baseline-invalid" if any(item.record.status == PerformanceStatus.INVALID for item in candidates) else "baseline-missing"
                ratio = PerformanceRatio(value=Unavailable.unavailable(reason))
            else:
                baseline = valid[-1]
                baseline_stats = statistics[baseline.record_id]
                baseline_median = baseline_stats.median.value if baseline_stats.median.state == "value" else None
                variant_median = stats.median.value if stats.median.state == "value" else None
                if baseline_median is None:
                    ratio = PerformanceRatio(
                        value=Unavailable.unavailable("baseline-has-no-valid-samples"),
                        baseline_record_id=baseline.record_id,
                        noisy=stats.noisy or baseline_stats.noisy,
                    )
                elif baseline_median <= 0:
                    ratio = PerformanceRatio(
                        value=Unavailable.unavailable("non-positive-baseline-median"),
                        baseline_record_id=baseline.record_id,
                        noisy=stats.noisy or baseline_stats.noisy,
                    )
                elif variant_median is None:
                    ratio = PerformanceRatio(
                        value=Unavailable.unavailable("variant-has-no-valid-samples"),
                        baseline_record_id=baseline.record_id,
                        noisy=stats.noisy or baseline_stats.noisy,
                    )
                else:
                    ratio = PerformanceRatio(
                        value=Unavailable.with_value(variant_median / baseline_median),
                        baseline_record_id=baseline.record_id,
                        noisy=stats.noisy or baseline_stats.noisy,
                    )
        rows.append(PerformanceMetricRow(
            record_id=entry.record_id,
            variant=record.variant,
            worker_comparability=record.worker_comparability,
            worker_architecture=_worker_architecture(record),
            statistics=stats,
            ratio_to_baseline=ratio,
        ))
    omitted: dict[tuple[WorkerComparability, str], int] = {}
    for entry in entries:
        record = entry.record
        if record.status != PerformanceStatus.VALID or record.worker_comparability.timing_comparable:
            continue
        key = (record.worker_comparability, _worker_architecture(record))
        omitted[key] = omitted.get(key, 0) + len(record.measured_times_ns())
    return PerformanceMetricResults(
        rows=tuple(rows),
        invalid_records=invalid,
        omitted_counts=tuple(
            PerformanceOmissionCount(
                worker_comparability=comparability,
                worker_architecture=architecture,
                omitted_repetitions=count,
            )
            for (comparability, architecture), count in sorted(
                omitted.items(), key=lambda item: (item[0][0].value, item[0][1])
            )
        ),
    )


def performance_derived_metric_records(
    results: PerformanceMetricResults,
    *,
    configuration_version: str,
    configuration_hash: Hash,
    generated_at_utc: UtcInstant,
) -> tuple[DerivedMetricRecord, ...]:
    """Wrap performance rows in the common append-only metric envelope."""

    return tuple(
        DerivedMetricRecord(
            metric_name="performance-statistics-and-ratio",
            function_name="derive_performance_metrics",
            function_version="1",
            dimensions={
                "variant": row.variant.value,
                "worker_comparability": row.worker_comparability.value,
                "worker_architecture": row.worker_architecture,
            },
            value=row,
            unit=row.statistics.unit,
            denominator=row.statistics.sample_count,
            source_record_ids=tuple(
                identifier for identifier in (row.record_id, row.ratio_to_baseline.baseline_record_id)
                if identifier is not None
            ),
            applied_correction_ids=(),
            configuration_version=configuration_version,
            configuration_hash=configuration_hash,
            selection_predicate="valid Performance_Record in one Task-version/Hardware_ID/condition/property series",
            unit_of_observation="measured repetition",
            generated_at_utc=generated_at_utc,
        )
        for row in results.rows
    )
