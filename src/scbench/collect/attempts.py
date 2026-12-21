"""Solver-attempt normalization and proved-goal attribution."""

from __future__ import annotations

from pydantic import Field

from scbench.adapters.evidence import NormalizedRun, SolverAttemptNode
from scbench.core import AttemptResult, GoalOutcome, StrictModel, Unavailable
from scbench.collect.goal_identity import iter_attempt_node_keys
from scbench.collect.goals import GoalCollection


class SolverAttemptRecord(StrictModel):
    attempt_id: str = Field(min_length=1)
    root_goal_id: str = Field(min_length=1)
    attempt_node_id: str = Field(min_length=1)
    adapter_attempt_node_id: str = Field(min_length=1)
    solver: str = Field(min_length=1)
    solver_version: str = Field(min_length=1)
    solver_binary_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    raw_result: str
    normalized_result: Unavailable[AttemptResult]
    time_link: str = Field(min_length=1)
    resource_count: Unavailable[int]
    resource_measure: str | None = None
    sweep_attempt: bool


class GoalAttribution(StrictModel):
    root_goal_id: str = Field(min_length=1)
    proving_solvers: Unavailable[frozenset[str]]
    non_solver_means: tuple[str, ...]


class AttemptCollection(StrictModel):
    attempts: tuple[SolverAttemptRecord, ...]
    attributions: tuple[GoalAttribution, ...]
    is_solver_sweep: bool
    node_ids: dict[str, str]


def collect_attempts(
    run: NormalizedRun,
    goals: GoalCollection,
    *,
    is_solver_sweep: bool,
) -> AttemptCollection:
    stable_by_adapter = {root.adapter_goal_id: root.goal_id for root in goals.roots}
    records: list[SolverAttemptRecord] = []
    attributions: list[GoalAttribution] = []
    node_ids: dict[str, str] = {}
    for adapter_goal in run.root_goals:
        stable_goal_id = stable_by_adapter[adapter_goal.goal_id]
        proving_solvers: set[str] = set()
        for node, _key, stable_node_id, _parent in iter_attempt_node_keys(
            stable_goal_id, adapter_goal.attempt_tree
        ):
            node_ids[node.node_id] = stable_node_id
            if not isinstance(node, SolverAttemptNode):
                continue
            attempt = node.attempt
            normalized = attempt.normalized_result.value
            if normalized.state == "value" and normalized.value == AttemptResult.PROVED:
                proving_solvers.add(attempt.solver.name)
            resources = [item for item in attempt.resource_values if item.value.state == "value"]
            if resources:
                resource_count = Unavailable.with_value(resources[0].value.value)
                resource_measure = resources[0].measure
            else:
                reason = (
                    attempt.resource_values[0].value.reason_code
                    if attempt.resource_values
                    else "not-reported"
                )
                resource_count = Unavailable.unavailable(reason or "not-reported")
                resource_measure = attempt.resource_values[0].measure if attempt.resource_values else None
            records.append(SolverAttemptRecord(
                attempt_id=attempt.attempt_id,
                root_goal_id=stable_goal_id,
                attempt_node_id=stable_node_id,
                adapter_attempt_node_id=node.node_id,
                solver=attempt.solver.name,
                solver_version=attempt.solver.reported_version,
                solver_binary_hash=attempt.solver.executable_hash.hex,
                raw_result=attempt.raw_result,
                normalized_result=normalized,
                time_link=f"solver-attempt:{attempt.attempt_id}:cpu-time",
                resource_count=resource_count,
                resource_measure=resource_measure,
                sweep_attempt=is_solver_sweep,
            ))

        collected_root = next(root for root in goals.roots if root.adapter_goal_id == adapter_goal.goal_id)
        if collected_root.outcome.state != "value" or collected_root.outcome.value != GoalOutcome.PROVED:
            continue
        means = tuple(
            f"{means.kind}:{means.detail}"
            for means in adapter_goal.proof_means
            if means.kind != "solver"
        )
        if proving_solvers:
            solver_value = Unavailable.with_value(frozenset(proving_solvers))
        elif means:
            solver_value = Unavailable.with_value(frozenset())
        else:
            solver_value = Unavailable.unavailable(
                "proving-attribution-undetermined",
                "no proving Solver attempt or Tool-reported non-Solver means",
            )
        attributions.append(GoalAttribution(
            root_goal_id=stable_goal_id,
            proving_solvers=solver_value,
            non_solver_means=means,
        ))
    return AttemptCollection(
        attempts=tuple(records),
        attributions=tuple(attributions),
        is_solver_sweep=is_solver_sweep,
        node_ids=node_ids,
    )
