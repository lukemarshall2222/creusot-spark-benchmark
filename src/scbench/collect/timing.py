"""Verification timing collection and cross-Tool comparability."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from scbench.adapters.evidence import ClockType, NormalizedRun, TimingSource, TimingValue
from scbench.core import AttemptResult, StrictModel, Unavailable
from scbench.strategy.limits import solver_attempts


class TimeMeasurement(StrictModel):
    milliseconds: Unavailable[int]
    resolution_ms: int = Field(ge=0)
    source: Literal["cgroup", "tool-report", "solver-report", "tracer"]
    clock_type: ClockType
    covered_phases: tuple[str, ...]


class TimingCollection(StrictModel):
    frontend: TimeMeasurement
    why3_generation: TimeMeasurement
    total_solver_cpu: TimeMeasurement
    limited_or_stopped_solver_cpu: TimeMeasurement
    total_cpu: TimeMeasurement
    wall_clock: TimeMeasurement
    solver_attempt_times: dict[str, TimeMeasurement]


def _source(value: TimingValue, *, aggregate: str) -> str:
    if value.source == TimingSource.TOOL_REPORTED:
        return "tool-report"
    if value.source == TimingSource.SOLVER_REPORTED:
        return "solver-report"
    return "cgroup" if aggregate in {"total_cpu", "total_solver_cpu"} else "tracer"


def _measurement(value: TimingValue, aggregate: str) -> TimeMeasurement:
    return TimeMeasurement(
        milliseconds=value.milliseconds,
        resolution_ms=value.resolution_ms,
        source=_source(value, aggregate=aggregate),
        clock_type=value.clock_type,
        covered_phases=value.covered_phases,
    )


def collect_timings(run: NormalizedRun) -> TimingCollection:
    timings = run.phase_timings
    attempt_times = {
        attempt.attempt_id: _measurement(attempt.cpu_time, "solver-attempt")
        for attempt in solver_attempts(run)
    }
    # Adapter phase totals remain authoritative because cgroup/tracer accounting
    # includes short-lived processes that a result parser might not enumerate.
    return TimingCollection(
        frontend=_measurement(timings.frontend, "frontend"),
        why3_generation=_measurement(timings.why3_generation, "why3_generation"),
        total_solver_cpu=_measurement(timings.total_solver_cpu, "total_solver_cpu"),
        limited_or_stopped_solver_cpu=_measurement(
            timings.limited_or_interrupted_solver_cpu, "limited_solver_cpu"
        ),
        total_cpu=_measurement(timings.total_cpu, "total_cpu"),
        wall_clock=_measurement(timings.wall_clock, "wall_clock"),
        solver_attempt_times=attempt_times,
    )


class TimingComparability(StrictModel):
    comparable: bool
    reasons: tuple[str, ...]


def timing_comparability(left: TimeMeasurement, right: TimeMeasurement) -> TimingComparability:
    reasons: list[str] = []
    if left.clock_type != right.clock_type:
        reasons.append(
            f"clock type differs: {left.clock_type.value} versus {right.clock_type.value}"
        )
    # Phase coverage is a set. Adapter serialization order is not a semantic
    # timing difference and must not make otherwise equal values incomparable.
    if frozenset(left.covered_phases) != frozenset(right.covered_phases):
        reasons.append(
            f"covered phases differ: {left.covered_phases!r} versus {right.covered_phases!r}"
        )
    if left.milliseconds.state != "value" or right.milliseconds.state != "value":
        reasons.append("one or both timing values are unavailable")
    return TimingComparability(comparable=not reasons, reasons=tuple(reasons))
