"""Solver Sweep completeness and exact per-Solver attribution."""

from __future__ import annotations

from pydantic import Field

from scbench.adapters.evidence import NormalizedRun
from scbench.core import AttemptResult, GoalOutcome, StrictModel, Unavailable
from scbench.strategy.limits import solver_attempts


class MissingSweepPair(StrictModel):
    root_goal_id: str = Field(min_length=1)
    solver: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class UniqueSolverCounts(StrictModel):
    """All sweep counts share one availability decision.

    ``solver_counts`` preserves the Solver order from Prover_Settings. Roots
    proved without a Solver are outside the attempt matrix, as required by
    Requirement 17.3.
    """

    solver_counts: dict[str, Unavailable[int]]
    internally_proved_without_solver: Unavailable[int]
    not_proved_by_any_solver: Unavailable[int]
    missing_pairs: tuple[MissingSweepPair, ...] = ()
    applicable_root_goal_count: int = Field(ge=0)

    @property
    def available(self) -> bool:
        values = (
            *self.solver_counts.values(),
            self.internally_proved_without_solver,
            self.not_proved_by_any_solver,
        )
        return all(value.state == "value" for value in values)


def _unavailable_counts(
    solvers: tuple[str, ...],
    reason: str,
    detail: str,
    *,
    missing: tuple[MissingSweepPair, ...] = (),
    applicable_roots: int = 0,
) -> UniqueSolverCounts:
    value = lambda: Unavailable[int].unavailable(reason, detail)
    return UniqueSolverCounts(
        solver_counts={solver: value() for solver in solvers},
        internally_proved_without_solver=value(),
        not_proved_by_any_solver=value(),
        missing_pairs=missing,
        applicable_root_goal_count=applicable_roots,
    )


def derive_unique_solver_counts(
    run: NormalizedRun,
    solvers: tuple[str, ...] | list[str],
    *,
    is_solver_sweep: bool,
) -> UniqueSolverCounts:
    """Derive Requirement 17.4 counts from the complete attempt matrix."""

    ordered_solvers = tuple(solvers)
    if not ordered_solvers or len(set(ordered_solvers)) != len(ordered_solvers):
        raise ValueError("Solver Sweep requires a nonempty, duplicate-free Solver list")
    if not is_solver_sweep:
        return _unavailable_counts(
            ordered_solvers,
            "not-solver-sweep",
            "Unique Solver Counts are available only for Solver_Sweep Runs",
        )

    attempts_by_pair: dict[tuple[str, str], list[AttemptResult]] = {}
    for attempt in solver_attempts(run):
        normalized = attempt.normalized_result.value
        if normalized.state == "value" and normalized.value is not None:
            attempts_by_pair.setdefault((attempt.root_goal_id, attempt.solver.name), []).append(
                normalized.value
            )

    internal_roots: set[str] = set()
    applicable_roots: list[str] = []
    for root in run.root_goals:
        outcome = root.outcome.value
        proved = outcome.state == "value" and outcome.value == GoalOutcome.PROVED
        non_solver_means = tuple(means for means in root.proof_means if means.kind != "solver")
        has_proved_attempt = any(
            AttemptResult.PROVED in attempts_by_pair.get((root.goal_id, solver), ())
            for solver in ordered_solvers
        )
        if proved and non_solver_means and not has_proved_attempt:
            internal_roots.add(root.goal_id)
        else:
            applicable_roots.append(root.goal_id)

    missing: list[MissingSweepPair] = []
    for root_goal_id in applicable_roots:
        for solver in ordered_solvers:
            results = attempts_by_pair.get((root_goal_id, solver), ())
            if not any(result != AttemptResult.INTERRUPTED for result in results):
                missing.append(
                    MissingSweepPair(
                        root_goal_id=root_goal_id,
                        solver=solver,
                        reason=(
                            "only-interrupted-attempts"
                            if results
                            else "missing-non-interrupted-attempt"
                        ),
                    )
                )
    if missing:
        ordered_missing = tuple(
            sorted(missing, key=lambda item: (applicable_roots.index(item.root_goal_id), ordered_solvers.index(item.solver)))
        )
        detail = "; ".join(
            f"{item.root_goal_id}/{item.solver}:{item.reason}" for item in ordered_missing
        )
        return _unavailable_counts(
            ordered_solvers,
            "incomplete-solver-sweep",
            detail,
            missing=ordered_missing,
            applicable_roots=len(applicable_roots),
        )

    proved_by_solver: dict[str, set[str]] = {solver: set() for solver in ordered_solvers}
    for root_goal_id in applicable_roots:
        for solver in ordered_solvers:
            if AttemptResult.PROVED in attempts_by_pair[(root_goal_id, solver)]:
                proved_by_solver[solver].add(root_goal_id)

    unique = {
        solver: len(
            proved_by_solver[solver]
            - set().union(*(proved_by_solver[other] for other in ordered_solvers if other != solver))
        )
        for solver in ordered_solvers
    }
    no_solver_proved = {
        root_goal_id
        for root_goal_id in applicable_roots
        if not any(root_goal_id in proved_by_solver[solver] for solver in ordered_solvers)
    }
    outcome_by_root = {root.goal_id: root.outcome.value for root in run.root_goals}
    internally_proved = sum(
        outcome_by_root[root_goal_id].state == "value"
        and outcome_by_root[root_goal_id].value == GoalOutcome.PROVED
        for root_goal_id in no_solver_proved
    )
    not_proved = len(no_solver_proved) - internally_proved
    return UniqueSolverCounts(
        solver_counts={solver: Unavailable.with_value(unique[solver]) for solver in ordered_solvers},
        internally_proved_without_solver=Unavailable.with_value(
            len(internal_roots) + internally_proved
        ),
        not_proved_by_any_solver=Unavailable.with_value(not_proved),
        applicable_root_goal_count=len(applicable_roots),
    )
