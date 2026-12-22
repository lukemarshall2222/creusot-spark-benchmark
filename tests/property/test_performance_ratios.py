from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.metrics import PerformanceRecordEntry, derive_performance_metrics
from scbench.performance import PerformanceVariant
from tests.unit.test_performance import metric_record


# Feature: spark-creusot-controlled-benchmark, Property 41: Performance ratios and noisy flags are mathematically consistent
@given(
    variant_samples=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=2, max_size=15),
    baseline_samples=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=2, max_size=15),
    threshold=st.decimals(min_value=Decimal("0"), max_value=Decimal("5"), allow_nan=False, allow_infinity=False, places=6),
    include_baseline=st.booleans(),
)
def test_property_41_performance_ratios_and_noisy_flags_are_mathematically_consistent(
    variant_samples, baseline_samples, threshold, include_baseline
) -> None:
    """Property 41: Performance ratios and noisy flags are mathematically consistent.

    **Validates: Requirements 44.2, 44.3, 44.4, 44.6, 44.7**
    """

    variant = PerformanceRecordEntry(
        record_id=uuid4(),
        record=metric_record(PerformanceVariant.CREUSOT_RELEASE, tuple(variant_samples)),
    )
    entries = [variant]
    baseline = None
    if include_baseline:
        baseline = PerformanceRecordEntry(
            record_id=uuid4(),
            record=metric_record(PerformanceVariant.UNVERIFIED_BASELINE, tuple(baseline_samples)),
        )
        entries.append(baseline)
    results = derive_performance_metrics(
        tuple(entries), quartile_method="linear", unit="nanoseconds", noise_threshold=threshold
    )
    row = results.rows[0]
    coefficient = row.statistics.coefficient_of_variation.value
    assert row.statistics.noisy == (coefficient > threshold)
    if baseline is None:
        assert row.ratio_to_baseline.value.state == "unavailable"
        assert row.ratio_to_baseline.value.reason_code == "baseline-missing"
    else:
        baseline_row = results.rows[1]
        expected = row.statistics.median.value / baseline_row.statistics.median.value
        assert row.ratio_to_baseline.value.value == expected
        assert row.ratio_to_baseline.baseline_record_id == baseline.record_id
        assert row.ratio_to_baseline.noisy == (row.statistics.noisy or baseline_row.statistics.noisy)
