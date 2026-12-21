"""Versioned, correction-aware derived metric records.

Metric functions build these records without mutating the Results Store.  The
small persistence helper only appends completed records, keeping computation
separate from storage and scheduling.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from scbench.core import EvidenceRef, Hash, StrictModel, Unavailable, UtcInstant
from scbench.store import EffectiveRecord, RecordEnvelope, RecordType, ResultsStore

DERIVED_METRIC_SCHEMA_VERSION = "derived-metric-record-v1"


class MetricFraction(StrictModel):
    """A ratio that always retains its numerator and denominator."""

    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    value: Unavailable[Decimal]

    @model_validator(mode="after")
    def denominator_controls_availability(self) -> "MetricFraction":
        if self.denominator == 0 and self.value.state == "value":
            raise ValueError("a zero-denominator metric cannot have a value")
        if self.denominator > 0 and self.value.state != "value":
            # Missing configuration can make a nonzero population unavailable,
            # so only reject the specific zero-denominator reason here.
            if self.value.reason_code == "zero-denominator":
                raise ValueError("zero-denominator requires denominator zero")
        return self


class DerivedMetricRecord(StrictModel):
    """Common immutable payload for every derived metric namespace."""

    metric_name: str = Field(min_length=1)
    function_name: str = Field(min_length=1)
    function_version: str = Field(min_length=1)
    dimensions: dict[str, str | int | bool | None]
    value: Any
    unit: str = Field(min_length=1)
    denominator: int | None = Field(default=None, ge=0)
    unavailable_counts: dict[str, int] = Field(default_factory=dict)
    source_record_ids: tuple[UUID, ...]
    applied_correction_ids: tuple[UUID, ...]
    configuration_version: str = Field(min_length=1)
    configuration_hash: Hash
    selection_predicate: str = Field(min_length=1)
    unit_of_observation: str = Field(min_length=1)
    generated_at_utc: UtcInstant
    artifact_evidence: tuple[EvidenceRef, ...] = ()

    @model_validator(mode="after")
    def validate_metric_payload(self) -> "DerivedMetricRecord":
        if len(self.source_record_ids) != len(set(self.source_record_ids)):
            raise ValueError("source record IDs must be unique")
        if len(self.applied_correction_ids) != len(set(self.applied_correction_ids)):
            raise ValueError("applied Correction IDs must be unique")
        if any(count < 0 for count in self.unavailable_counts.values()):
            raise ValueError("unavailable counts cannot be negative")
        _reject_non_finite(self.value)
        return self


def _reject_non_finite(value: Any) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("derived metrics cannot contain NaN or infinity")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError("derived metrics cannot contain NaN or infinity")
    if isinstance(value, StrictModel):
        _reject_non_finite(value.model_dump(mode="python"))
    elif isinstance(value, Mapping):
        for item in value.values():
            _reject_non_finite(item)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _reject_non_finite(item)


def _contains_available_numeric_value(value: Any) -> bool:
    if isinstance(value, StrictModel):
        value = value.model_dump(mode="python")
    if isinstance(value, Mapping):
        if value.get("state") == "value" and isinstance(value.get("value"), (int, float, Decimal)):
            return True
        return any(_contains_available_numeric_value(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_available_numeric_value(item) for item in value)
    return False


def safe_fraction(
    numerator: int,
    denominator: int,
    *,
    scale: int = 1,
    zero_reason: str = "zero-denominator",
) -> MetricFraction:
    """Return an exact finite ratio, or an explicit unavailable value."""

    if numerator < 0 or denominator < 0 or scale < 1:
        raise ValueError("metric counts must be nonnegative and scale must be positive")
    if denominator == 0:
        value = Unavailable[Decimal].unavailable(zero_reason)
    else:
        value = Unavailable.with_value(Decimal(numerator * scale) / Decimal(denominator))
    return MetricFraction(numerator=numerator, denominator=denominator, value=value)


def metric_provenance(
    effective_records: Iterable[EffectiveRecord],
) -> tuple[tuple[UUID, ...], tuple[UUID, ...]]:
    """Collect stable source and applied-correction identities in input order."""

    sources: list[UUID] = []
    corrections: list[UUID] = []
    for record in effective_records:
        if record.original_record_id not in sources:
            sources.append(record.original_record_id)
        for correction_id in record.correction_ids:
            if correction_id not in corrections:
                corrections.append(correction_id)
    return tuple(sources), tuple(corrections)


def append_derived_metrics(
    store: ResultsStore,
    records: Iterable[DerivedMetricRecord],
    *,
    recalculation_id: UUID | str | None = None,
) -> tuple[RecordEnvelope[Any], ...]:
    """Append one immutable generation; repeated recalculations never overwrite."""

    generation = str(recalculation_id or uuid4())
    return tuple(
        store.append(
            RecordType.DERIVED_METRIC,
            DERIVED_METRIC_SCHEMA_VERSION,
            record,
            idempotency_key=f"derived:{generation}:{index}",
        )
        for index, record in enumerate(records)
    )


def derived_metric_is_stale(
    record: DerivedMetricRecord,
    effective_sources: Iterable[EffectiveRecord],
    *,
    configuration_version: str,
    configuration_hash: Hash,
) -> bool:
    """Detect a metric superseded by Corrections or a configuration lock."""

    source_ids, correction_ids = metric_provenance(effective_sources)
    return (
        record.source_record_ids != source_ids
        or record.applied_correction_ids != correction_ids
        or record.configuration_version != configuration_version
        or record.configuration_hash != configuration_hash
    )
