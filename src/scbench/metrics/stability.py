"""Track 5 stability rates, per-root fractions, and seed-time spreads."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from enum import StrEnum
from statistics import median, stdev

from pydantic import Field

from scbench.core import (
    AttemptResult,
    GoalOutcome,
    MutationDisposition,
    MutationKind,
    StrictModel,
    TaskOutcome,
    Unavailable,
    VersionedRuleRef,
)
from scbench.metrics.framework import MetricFraction, safe_fraction


class MutationGoalObservation(StrictModel):
    base_goal_id: str
    solver: str | None = None
    mutation_goal_id: str | None = None
    outcome: GoalOutcome | None = None
    comparable: bool = True
    match_method: str | None = None
    match_score: Decimal | None = Field(default=None, ge=0, le=1)


class MutationRunObservation(StrictModel):
    mutation_id: str
    kind: MutationKind
    disposition: MutationDisposition
    task_outcome: TaskOutcome | None = None
    exclusion_reason_codes: tuple[str, ...] = ()
    query_level: bool = False
    goals: tuple[MutationGoalObservation, ...] = ()
    unmatched_mutation_goal_count: int = Field(default=0, ge=0)
    matching_rule: VersionedRuleRef | None = None


class MutationCounts(StrictModel):
    configured: int = Field(ge=0)
    valid: int = Field(ge=0)
    invalid: int = Field(ge=0)
    not_applicable: int = Field(ge=0)
    not_comparable: int = Field(ge=0)
    excluded_by_reason: dict[str, int]


class PerGoalStability(StrictModel):
    base_goal_id: str
    proved_fraction: MetricFraction
    matching_rule: VersionedRuleRef | None
    unmatched_base_count: int = Field(ge=0)
    unmatched_mutation_goal_count: int = Field(ge=0)
    match_methods: dict[str, int] = Field(default_factory=dict)


class UnmatchedGoalCounts(StrictModel):
    mutation_id: str
    unmatched_base_goal_count: int = Field(ge=0)
    unmatched_mutation_goal_count: int = Field(ge=0)


class StabilityMetrics(StrictModel):
    kind: MutationKind
    stability_rate: MetricFraction
    counts: MutationCounts
    per_goal: tuple[PerGoalStability, ...]
    unmatched_by_mutation: tuple[UnmatchedGoalCounts, ...]


class SeedAttemptObservation(StrictModel):
    mutation_id: str
    root_goal_id: str
    solver: str
    result: AttemptResult
    solver_time_ms: int | None = Field(default=None, ge=0)
    valid_mutation: bool = True
    comparable: bool = True


class SeedTimeSpread(StrictModel):
    root_goal_id: str
    solver: str
    quartile_method: str = "linear"
    sample_count: int = Field(ge=0)
    unproved_count: int = Field(ge=0)
    minimum_ms: Unavailable[Decimal]
    maximum_ms: Unavailable[Decimal]
    median_ms: Unavailable[Decimal]
    interquartile_range_ms: Unavailable[Decimal]
    coefficient_of_variation: Unavailable[Decimal]


def _eligible(run: MutationRunObservation) -> bool:
    return (
        run.kind != MutationKind.CONTROL
        and run.disposition == MutationDisposition.VALID
        and not run.exclusion_reason_codes
    )


def _query_comparable_goals(run: MutationRunObservation) -> tuple[MutationGoalObservation, ...]:
    return tuple(goal for goal in run.goals if goal.comparable)


def _query_run_verified(run: MutationRunObservation) -> bool:
    goals = _query_comparable_goals(run)
    return bool(goals) and all(goal.outcome == GoalOutcome.PROVED for goal in goals)


def derive_stability_metrics(
    kind: MutationKind,
    runs: tuple[MutationRunObservation, ...],
    *,
    base_proved_goal_ids: tuple[str, ...],
) -> StabilityMetrics:
    selected = tuple(run for run in runs if run.kind == kind and kind != MutationKind.CONTROL)
    invalid = sum(run.disposition == MutationDisposition.INVALID for run in selected)
    not_applicable = sum(
        run.disposition == MutationDisposition.NOT_APPLICABLE for run in selected
    )
    exclusions = Counter(
        reason
        for run in selected
        for reason in run.exclusion_reason_codes
    )
    valid = tuple(run for run in selected if _eligible(run))
    comparable_runs = tuple(
        run
        for run in valid
        if not run.query_level or _query_comparable_goals(run)
    )
    not_comparable = len(valid) - len(comparable_runs)
    verified = sum(
        _query_run_verified(run)
        if run.query_level
        else run.task_outcome == TaskOutcome.FULLY_VERIFIED
        for run in comparable_runs
    )
    stability_rate = safe_fraction(verified, len(comparable_runs))

    per_goal: list[PerGoalStability] = []
    for goal_id in base_proved_goal_ids:
        numerator = 0
        denominator = 0
        unmatched = 0
        unmatched_mutation = 0
        methods: Counter[str] = Counter()
        rule: VersionedRuleRef | None = None
        for run in valid:
            if run.matching_rule is not None:
                if rule is not None and rule != run.matching_rule:
                    raise ValueError("one per-goal fraction cannot mix matcher versions")
                rule = run.matching_rule
            matches = tuple(goal for goal in run.goals if goal.base_goal_id == goal_id)
            comparable = tuple(goal for goal in matches if goal.comparable)
            if not comparable or comparable[0].mutation_goal_id is None:
                unmatched += 1
                unmatched_mutation += run.unmatched_mutation_goal_count
                continue
            if len(comparable) != 1:
                raise ValueError("a mutation may contain at most one match per Base goal")
            observation = comparable[0]
            denominator += 1
            numerator += observation.outcome == GoalOutcome.PROVED
            unmatched_mutation += run.unmatched_mutation_goal_count
            if observation.match_method is not None:
                methods[observation.match_method] += 1
        per_goal.append(
            PerGoalStability(
                base_goal_id=goal_id,
                proved_fraction=safe_fraction(numerator, denominator),
                matching_rule=rule,
                unmatched_base_count=unmatched,
                unmatched_mutation_goal_count=unmatched_mutation,
                match_methods=dict(sorted(methods.items())),
            )
        )
    return StabilityMetrics(
        kind=kind,
        stability_rate=stability_rate,
        counts=MutationCounts(
            configured=len(selected),
            valid=len(valid),
            invalid=invalid,
            not_applicable=not_applicable,
            not_comparable=not_comparable,
            excluded_by_reason=dict(sorted(exclusions.items())),
        ),
        per_goal=tuple(per_goal),
        unmatched_by_mutation=tuple(
            UnmatchedGoalCounts(
                mutation_id=run.mutation_id,
                unmatched_base_goal_count=sum(
                    not any(
                        goal.base_goal_id == base_goal_id
                        and goal.comparable
                        and goal.mutation_goal_id is not None
                        for goal in run.goals
                    )
                    for base_goal_id in base_proved_goal_ids
                ),
                unmatched_mutation_goal_count=run.unmatched_mutation_goal_count,
            )
            for run in valid
        ),
    )


def _quantile(values: list[Decimal], probability: Decimal) -> Decimal:
    if len(values) == 1:
        return values[0]
    position = Decimal(len(values) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    fraction = position - lower
    return values[lower] + (values[upper] - values[lower]) * fraction


def derive_seed_time_spreads(
    attempts: tuple[SeedAttemptObservation, ...],
    *,
    quartile_method: str = "linear",
) -> tuple[SeedTimeSpread, ...]:
    if quartile_method != "linear":
        raise ValueError(f"unsupported configured quartile method {quartile_method!r}")
    keys = sorted({(item.root_goal_id, item.solver) for item in attempts})
    values: list[SeedTimeSpread] = []
    for root_goal_id, solver in keys:
        population = tuple(
            item
            for item in attempts
            if item.root_goal_id == root_goal_id
            and item.solver == solver
            and item.valid_mutation
            and item.comparable
        )
        proved_times = sorted(
            Decimal(item.solver_time_ms)
            for item in population
            if item.result == AttemptResult.PROVED and item.solver_time_ms is not None
        )
        unproved = sum(item.result != AttemptResult.PROVED for item in population)
        if len(proved_times) < 2:
            unavailable = Unavailable[Decimal].unavailable(
                "fewer-than-two-samples", f"sample_count={len(proved_times)}"
            )
            values.append(
                SeedTimeSpread(
                    root_goal_id=root_goal_id,
                    solver=solver,
                    quartile_method=quartile_method,
                    sample_count=len(proved_times),
                    unproved_count=unproved,
                    minimum_ms=unavailable,
                    maximum_ms=unavailable,
                    median_ms=unavailable,
                    interquartile_range_ms=unavailable,
                    coefficient_of_variation=unavailable,
                )
            )
            continue
        mean = sum(proved_times) / Decimal(len(proved_times))
        cv = (
            Unavailable[Decimal].unavailable("zero-mean")
            if mean == 0
            else Unavailable.with_value(
                Decimal(str(stdev([float(item) for item in proved_times]))) / mean
            )
        )
        q1 = _quantile(proved_times, Decimal("0.25"))
        q3 = _quantile(proved_times, Decimal("0.75"))
        values.append(
            SeedTimeSpread(
                root_goal_id=root_goal_id,
                solver=solver,
                sample_count=len(proved_times),
                unproved_count=unproved,
                minimum_ms=Unavailable.with_value(proved_times[0]),
                maximum_ms=Unavailable.with_value(proved_times[-1]),
                median_ms=Unavailable.with_value(Decimal(str(median(proved_times)))),
                interquartile_range_ms=Unavailable.with_value(q3 - q1),
                coefficient_of_variation=cv,
            )
        )
    return tuple(values)
