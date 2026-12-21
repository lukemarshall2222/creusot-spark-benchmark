"""Tool-native Solver Sweep planning and root-ID merging."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import Field, model_validator

from scbench.adapters.evidence import (
    AttemptTreeNode,
    NormalizationIssue,
    NormalizedRun,
    PhaseTimings,
    RootGoal,
    SolverAttemptNode,
    TimingValue,
)
from scbench.adapters.protocol import ProcessPlan, ToolAdapter
from scbench.core import AttemptResult, EvidenceRef, GoalOutcome, RunStatus, StrictModel, Unavailable
from scbench.execution.cache import ColdProofPlan
from scbench.run.models import AssignedSettings, RunRequest


class SweepPlanningError(ValueError):
    pass


class SweepMergeError(ValueError):
    pass


class NativeSweepInvocation(StrictModel):
    ordinal: int = Field(ge=0)
    solver: str = Field(min_length=1)
    process_plan: ProcessPlan


class NativeSweepPlan(StrictModel):
    solvers: tuple[str, ...] = Field(min_length=1)
    invocations: tuple[NativeSweepInvocation, ...] = Field(min_length=1)
    cold_proof_plan: ColdProofPlan
    declared_settings_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def exact_invocation_matrix(self) -> "NativeSweepPlan":
        if tuple(item.solver for item in self.invocations) != self.solvers:
            raise ValueError("native sweep invocations must preserve configured Solver order")
        if tuple(item.ordinal for item in self.invocations) != tuple(range(len(self.solvers))):
            raise ValueError("native sweep ordinals must be consecutive")
        plan_ids = [item.process_plan.plan_id for item in self.invocations]
        if len(plan_ids) != len(set(plan_ids)):
            raise ValueError("each Solver invocation requires a distinct ProcessPlan")
        return self


class NativeSweepInvocationResult(StrictModel):
    solver: str = Field(min_length=1)
    normalized_run: NormalizedRun | None = None
    artifact_refs: tuple[EvidenceRef, ...] = ()
    failure: str | None = None

    @model_validator(mode="after")
    def exactly_one_result(self) -> "NativeSweepInvocationResult":
        if (self.normalized_run is None) == (self.failure is None):
            raise ValueError("sweep invocation requires exactly one of normalized_run or failure")
        return self


def plan_native_solver_sweep(
    adapter: ToolAdapter,
    request: RunRequest,
    assigned_settings: AssignedSettings,
    cold_proof_plan: ColdProofPlan,
) -> NativeSweepPlan:
    """Ask the adapter for exactly one isolated invocation per configured Solver."""

    solvers = tuple(assigned_settings.prover_settings.solvers)
    if not solvers or len(set(solvers)) != len(solvers):
        raise SweepPlanningError("Solver Sweep requires a nonempty, duplicate-free Solver list")
    capability = adapter.manifest.capabilities
    if not capability.tool_native_sweep:
        raise SweepPlanningError("adapter lacks a passed Tool-native sweep capability fixture")
    if not (
        cold_proof_plan.required
        and cold_proof_plan.empty_home
        and cold_proof_plan.empty_xdg
        and not cold_proof_plan.network_cache_allowed
    ):
        raise SweepPlanningError("every native Solver invocation requires exact Cold proof isolation")
    cache_actions = [
        action for action in cold_proof_plan.mount_actions if "cache" in action.location_id.lower()
    ]
    if any("empty-isolated" not in action.action for action in cache_actions):
        raise SweepPlanningError("Cold sweep cache locations must be shadowed independently")

    process_plans = tuple(adapter.plan_solver_sweep(request, assigned_settings))
    if len(process_plans) != len(solvers):
        raise SweepPlanningError(
            f"adapter planned {len(process_plans)} invocations for {len(solvers)} Solvers"
        )
    return NativeSweepPlan(
        solvers=solvers,
        invocations=tuple(
            NativeSweepInvocation(ordinal=index, solver=solver, process_plan=process_plans[index])
            for index, solver in enumerate(solvers)
        ),
        cold_proof_plan=cold_proof_plan,
        declared_settings_hash=assigned_settings.settings_hash.hex,
    )


def _dedupe_refs(refs: Sequence[EvidenceRef]) -> tuple[EvidenceRef, ...]:
    seen: set[tuple[str, str, str, str]] = set()
    values: list[EvidenceRef] = []
    for ref in refs:
        key = (
            str(ref.record_id or ""),
            ref.artifact_hash.hex if ref.artifact_hash is not None else "",
            ref.artifact_path or "",
            ref.json_pointer or "",
        )
        if key not in seen:
            seen.add(key)
            values.append(ref)
    return tuple(values)


def _prefix_nodes(
    nodes: tuple[AttemptTreeNode, ...],
    *,
    prefix: str,
    solver: str,
    root_goal_id: str,
) -> tuple[AttemptTreeNode, ...]:
    values: list[AttemptTreeNode] = []
    for node in nodes:
        node_id = f"{prefix}:{node.node_id}"
        if isinstance(node, SolverAttemptNode):
            attempt = node.attempt
            if attempt.solver.name != solver:
                raise SweepMergeError(
                    f"invocation for {solver!r} contains an attempt by {attempt.solver.name!r}"
                )
            copied_attempt = attempt.model_copy(
                update={
                    "attempt_id": f"{prefix}:{attempt.attempt_id}",
                    "root_goal_id": root_goal_id,
                    "attempt_node_id": node_id,
                }
            )
            values.append(node.model_copy(update={"node_id": node_id, "attempt": copied_attempt}))
        else:
            values.append(
                node.model_copy(
                    update={
                        "node_id": node_id,
                        "children": _prefix_nodes(
                            node.children,
                            prefix=prefix,
                            solver=solver,
                            root_goal_id=root_goal_id,
                        ),
                    }
                )
            )
    return tuple(values)


def _root_signature(root: RootGoal) -> tuple[Any, ...]:
    location = root.source_location.value
    return (
        root.native_id,
        location.repo_path,
        location.line,
        location.column,
        root.enclosing_item,
        root.category.value,
        root.normalized_root_fingerprint,
    )


def _merged_outcome(roots: Sequence[RootGoal]) -> Unavailable[GoalOutcome]:
    attempts = [attempt for root in roots for attempt in _attempts(root.attempt_tree)]
    if any(
        attempt.normalized_result.value.state == "value"
        and attempt.normalized_result.value.value == AttemptResult.PROVED
        for attempt in attempts
    ):
        return Unavailable.with_value(GoalOutcome.PROVED)
    if any(
        root.outcome.value.state == "value"
        and root.outcome.value.value == GoalOutcome.PROVED
        and any(means.kind != "solver" for means in root.proof_means)
        for root in roots
    ):
        return Unavailable.with_value(GoalOutcome.PROVED)
    available = [root.outcome.value.value for root in roots if root.outcome.value.state == "value"]
    for candidate in (GoalOutcome.UNPROVED, GoalOutcome.TIMEOUT, GoalOutcome.ERROR):
        if candidate in available:
            return Unavailable.with_value(candidate)
    return Unavailable.unavailable("sweep-goal-outcome-unavailable")


def _attempts(nodes: tuple[AttemptTreeNode, ...]) -> list[Any]:
    values: list[Any] = []
    for node in nodes:
        if isinstance(node, SolverAttemptNode):
            values.append(node.attempt)
        else:
            values.extend(_attempts(node.children))
    return values


def _merge_timing(values: Sequence[TimingValue], *, complete: bool) -> TimingValue:
    template = values[0]
    milliseconds = [value.milliseconds for value in values]
    if complete and all(value.state == "value" for value in milliseconds):
        merged = Unavailable.with_value(sum(value.value or 0 for value in milliseconds))
    else:
        merged = Unavailable.unavailable(
            "incomplete-solver-sweep-timing",
            "one or more Solver invocations lack complete timing evidence",
        )
    return template.model_copy(
        update={
            "milliseconds": merged,
            "artifact_refs": _dedupe_refs(
                tuple(ref for value in values for ref in value.artifact_refs)
            ),
        }
    )


def _merge_phase_timings(runs: Sequence[NormalizedRun], *, complete: bool) -> PhaseTimings:
    template = runs[0].phase_timings
    names = (
        "frontend",
        "why3_generation",
        "total_solver_cpu",
        "limited_or_interrupted_solver_cpu",
        "total_cpu",
        "wall_clock",
    )
    return template.model_copy(
        update={
            name: _merge_timing(
                [getattr(run.phase_timings, name) for run in runs], complete=complete
            )
            for name in names
        }
        | {
            "artifact_refs": _dedupe_refs(
                tuple(ref for run in runs for ref in run.phase_timings.artifact_refs)
            )
        }
    )


def merge_native_solver_sweep(
    results: Sequence[NativeSweepInvocationResult],
    solvers: Sequence[str],
) -> NormalizedRun:
    """Merge all completed native invocations by adapter root-goal ID.

    A failed invocation remains represented by a normalization issue and causes
    missing matrix pairs later; it never prevents another Solver invocation from
    contributing its artifacts and attempts.
    """

    ordered_solvers = tuple(solvers)
    if tuple(item.solver for item in results) != ordered_solvers:
        raise SweepMergeError("sweep results must contain every Solver once in configured order")
    if len(set(ordered_solvers)) != len(ordered_solvers):
        raise SweepMergeError("duplicate Solver invocation results are not allowed")
    successful = [item for item in results if item.normalized_run is not None]
    if not successful:
        raise SweepMergeError("no Solver invocation produced normalizable root-goal evidence")
    base = successful[0].normalized_run
    assert base is not None

    roots_by_id: dict[str, list[tuple[int, str, RootGoal]]] = {}
    expected_ids = tuple(root.goal_id for root in base.root_goals)
    issues = list(base.issues)
    all_refs: list[EvidenceRef] = []
    all_solvers = []
    checks_by_id = {}
    for index, result in enumerate(results):
        all_refs.extend(result.artifact_refs)
        run = result.normalized_run
        if run is None:
            issues.append(
                NormalizationIssue(
                    code="solver-sweep-invocation-failed",
                    detail=f"{result.solver}: {result.failure}",
                    affected_id=result.solver,
                    artifact_refs=base.artifact_refs,
                    producer=base.producer,
                )
            )
            continue
        all_refs.extend(run.artifact_refs)
        if run.tool != base.tool or run.tool_version != base.tool_version:
            raise SweepMergeError("sweep invocations came from different Tool identities")
        current_ids = tuple(root.goal_id for root in run.root_goals)
        if current_ids != expected_ids:
            issues.append(
                NormalizationIssue(
                    code="solver-sweep-root-set-mismatch",
                    detail=f"{result.solver} roots {current_ids!r} differ from {expected_ids!r}",
                    affected_id=result.solver,
                    artifact_refs=run.artifact_refs,
                    producer=run.producer,
                )
            )
        for root in run.root_goals:
            roots_by_id.setdefault(root.goal_id, []).append((index, result.solver, root))
        all_solvers.extend(run.resolved_solvers)
        for check in run.flow_initialization_checks:
            previous = checks_by_id.get(check.check_id)
            if previous is not None and (
                previous.source_location.value != check.source_location.value
                or previous.category.value != check.category.value
            ):
                raise SweepMergeError(
                    f"flow/initialization check {check.check_id!r} has mismatched identity metadata"
                )
            checks_by_id.setdefault(check.check_id, check)
        if run is not base:
            issues.extend(run.issues)

    merged_roots: list[RootGoal] = []
    root_order = list(expected_ids)
    root_order.extend(sorted(set(roots_by_id) - set(root_order)))
    for root_goal_id in root_order:
        entries = roots_by_id[root_goal_id]
        template = entries[0][2]
        for _index, solver, root in entries[1:]:
            if _root_signature(root) != _root_signature(template):
                raise SweepMergeError(
                    f"root {root_goal_id!r} has mismatched identity metadata in {solver!r} invocation"
                )
        trees: list[AttemptTreeNode] = []
        means = []
        refs = []
        for index, solver, root in entries:
            trees.extend(
                _prefix_nodes(
                    root.attempt_tree,
                    prefix=f"sweep-{index}-{solver}",
                    solver=solver,
                    root_goal_id=root_goal_id,
                )
            )
            refs.extend(root.artifact_refs)
            for means_item in root.proof_means:
                if means_item not in means:
                    means.append(means_item)
        merged_roots.append(
            template.model_copy(
                update={
                    "outcome": template.outcome.model_copy(
                        update={"value": _merged_outcome([item[2] for item in entries])}
                    ),
                    "proof_means": tuple(means),
                    "attempt_tree": tuple(trees),
                    "artifact_refs": _dedupe_refs(refs),
                }
            )
        )

    resolved_by_name = {solver.name: solver for solver in all_solvers}
    ordered_resolved = tuple(
        resolved_by_name[solver] for solver in ordered_solvers if solver in resolved_by_name
    )
    statuses = [item.normalized_run.run_status.value for item in successful if item.normalized_run]
    completed = len(successful) == len(results) and all(
        status == RunStatus.COMPLETED for status in statuses
    )
    run_status = RunStatus.COMPLETED if completed else RunStatus.TOOL_ERROR
    return base.model_copy(
        update={
            "run_status": base.run_status.model_copy(update={"value": run_status}),
            "root_goals": tuple(merged_roots),
            "flow_initialization_checks": tuple(checks_by_id.values()),
            "resolved_solvers": ordered_resolved,
            "phase_timings": _merge_phase_timings(
                [item.normalized_run for item in successful if item.normalized_run is not None],
                complete=completed,
            ),
            "issues": tuple(issues),
            "artifact_refs": _dedupe_refs((*base.artifact_refs, *all_refs)),
        }
    )
