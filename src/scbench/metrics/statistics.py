"""Shared configured quantiles, distributions, and sample variation statistics."""

from __future__ import annotations

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN
from typing import Iterable

from pydantic import Field

from scbench.core import StrictModel, Unavailable

SUPPORTED_QUANTILE_METHODS = frozenset({"linear", "lower", "higher", "midpoint", "nearest"})


class NumericDistribution(StrictModel):
    """A finite distribution over exactly the available observations."""

    count: int = Field(ge=0)
    omitted_count: int = Field(ge=0)
    quantile_method: str
    unit: str = Field(min_length=1)
    unit_of_observation: str = Field(min_length=1)
    minimum: Unavailable[Decimal]
    first_quartile: Unavailable[Decimal]
    median: Unavailable[Decimal]
    third_quartile: Unavailable[Decimal]
    maximum: Unavailable[Decimal]
    mean: Unavailable[Decimal]


class SampleVariation(StrictModel):
    sample_count: int = Field(ge=0)
    mean: Unavailable[Decimal]
    sample_standard_deviation: Unavailable[Decimal]
    coefficient_of_variation: Unavailable[Decimal]


def decimal_values(values: Iterable[int | float | Decimal]) -> tuple[Decimal, ...]:
    """Convert finite numeric inputs without introducing binary-float arithmetic."""

    converted = tuple(Decimal(str(value)) for value in values)
    if any(not value.is_finite() for value in converted):
        raise ValueError("statistics require finite values")
    return converted


def configured_quantile(
    values: Iterable[int | float | Decimal], probability: Decimal | str | float, *, method: str
) -> Decimal:
    """Calculate one quantile using the configured method shared by all metrics."""

    if method not in SUPPORTED_QUANTILE_METHODS:
        raise ValueError(f"unsupported configured quantile method {method!r}")
    ordered = tuple(sorted(decimal_values(values)))
    if not ordered:
        raise ValueError("a quantile requires at least one value")
    p = Decimal(str(probability))
    if not Decimal(0) <= p <= Decimal(1):
        raise ValueError("quantile probability must be between zero and one")
    if len(ordered) == 1:
        return ordered[0]
    position = Decimal(len(ordered) - 1) * p
    lower = int(position.to_integral_value(rounding=ROUND_FLOOR))
    upper = int(position.to_integral_value(rounding=ROUND_CEILING))
    if method == "linear":
        fraction = position - Decimal(lower)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction
    if method == "lower":
        return ordered[lower]
    if method == "higher":
        return ordered[upper]
    if method == "midpoint":
        return (ordered[lower] + ordered[upper]) / Decimal(2)
    return ordered[int(position.to_integral_value(rounding=ROUND_HALF_EVEN))]


def sample_variation(values: Iterable[int | float | Decimal]) -> SampleVariation:
    """Use sample standard deviation (n - 1) and CV = sample SD / mean."""

    sample = decimal_values(values)
    count = len(sample)
    if not sample:
        unavailable = Unavailable[Decimal].unavailable("no-samples")
        return SampleVariation(
            sample_count=0,
            mean=unavailable,
            sample_standard_deviation=unavailable,
            coefficient_of_variation=unavailable,
        )
    mean_value = sum(sample) / Decimal(count)
    mean = Unavailable.with_value(mean_value)
    if count < 2:
        unavailable = Unavailable[Decimal].unavailable("fewer-than-two-samples", "sample_count=1")
        return SampleVariation(
            sample_count=count,
            mean=mean,
            sample_standard_deviation=unavailable,
            coefficient_of_variation=unavailable,
        )
    variance = sum((value - mean_value) ** 2 for value in sample) / Decimal(count - 1)
    standard_deviation = variance.sqrt()
    coefficient = (
        Unavailable[Decimal].unavailable("zero-mean")
        if mean_value == 0
        else Unavailable.with_value(standard_deviation / mean_value)
    )
    return SampleVariation(
        sample_count=count,
        mean=mean,
        sample_standard_deviation=Unavailable.with_value(standard_deviation),
        coefficient_of_variation=coefficient,
    )


def numeric_distribution(
    values: Iterable[int | float | Decimal],
    *,
    omitted_count: int = 0,
    quantile_method: str,
    unit: str,
    unit_of_observation: str,
) -> NumericDistribution:
    """Build the report distribution, preserving unavailable observation count."""

    if omitted_count < 0:
        raise ValueError("omitted_count cannot be negative")
    sample = tuple(sorted(decimal_values(values)))
    if not sample:
        unavailable = Unavailable[Decimal].unavailable("no-observations")
        return NumericDistribution(
            count=0,
            omitted_count=omitted_count,
            quantile_method=quantile_method,
            unit=unit,
            unit_of_observation=unit_of_observation,
            minimum=unavailable,
            first_quartile=unavailable,
            median=unavailable,
            third_quartile=unavailable,
            maximum=unavailable,
            mean=unavailable,
        )
    q1 = configured_quantile(sample, Decimal("0.25"), method=quantile_method)
    median = configured_quantile(sample, Decimal("0.5"), method=quantile_method)
    q3 = configured_quantile(sample, Decimal("0.75"), method=quantile_method)
    return NumericDistribution(
        count=len(sample),
        omitted_count=omitted_count,
        quantile_method=quantile_method,
        unit=unit,
        unit_of_observation=unit_of_observation,
        minimum=Unavailable.with_value(sample[0]),
        first_quartile=Unavailable.with_value(q1),
        median=Unavailable.with_value(median),
        third_quartile=Unavailable.with_value(q3),
        maximum=Unavailable.with_value(sample[-1]),
        mean=Unavailable.with_value(sum(sample) / Decimal(len(sample))),
    )
