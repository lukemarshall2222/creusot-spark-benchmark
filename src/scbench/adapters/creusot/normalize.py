"""Normalize parsed Creusot evidence into the shared adapter model."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, Sequence

from scbench.adapters.creusot.common import contract_hash, provenance
from scbench.adapters.creusot.parsers import ParsedCreusotArtifacts
from scbench.adapters.evidence import (
    ClockType,
    DeclaredLimit,
    EffectiveLimit,
    EffectiveSettingsEvidence,
    EvidenceValue,
    ExtractedSpecification,
    InteractiveProofEvidence,
    LimitMeasure,
    LimitScope,
    NormalizationIssue,
    NormalizedRun,
    PhaseTimings,
    ProcessResult,
    ProcessTelemetrySummary,
    ProofCacheEvidence,
    ProofCacheLocationEvidence,
    ProofMeans,
    ResolvedSolver,
    RootGoal,
    SolverAttempt,
    SolverAttemptNode,
    SolverInputReference,
    TimingSource,
    TimingValue,
    TransformationEvidence,
)
from scbench.core import (
    EvidenceRef,
    Hash,
    InteractiveLabel,
    ProofCacheState,
    RunStatus,
    TaskOutcome,
    Tool,
    Unavailable,
)


@dataclass(frozen=True, slots=True)
class CreusotNormalizationContext:
    tool_version: str
    process_exit_status: int
    normal_exit_statuses: frozenset[int]
    resolved_solvers: Sequence[ResolvedSolver] = ()
    cache_path: str = "/scbench/cache/.why3find"
    cache_had_content_at_start: bool = False


def _timing(value: int | None, path: str, phases: tuple[str, ...], *, clock: ClockType = ClockType.CPU) -> TimingValue:
    return TimingValue(
        milliseconds=Unavailable.with_value(value) if value is not None else Unavailable.unavailable("not-reported"),
        resolution_ms=1, source=TimingSource.TOOL_REPORTED, clock_type=clock,
        covered_phases=phases, **provenance(path, "normalizer"),
    )


def normalize_parsed(parsed: ParsedCreusotArtifacts, context: CreusotNormalizationContext, *, evidence_path: str = "proof.json") -> NormalizedRun:
    solvers: Mapping[str, ResolvedSolver] = {solver.name: solver for solver in context.resolved_solvers}
    issues = [NormalizationIssue(code=item.code, detail=item.detail, affected_id=item.affected_id, **provenance(item.artifact, "normalizer")) for item in parsed.issues]
    roots: list[RootGoal] = []
    calibration_hash = None
    if parsed.calibration and parsed.calibration.calibration_hash:
        try:
            calibration_hash = Hash.from_hex(parsed.calibration.calibration_hash)
        except ValueError:
            issues.append(NormalizationIssue(code="malformed-calibration-hash", detail=parsed.calibration.calibration_hash, **provenance(evidence_path, "normalizer")))
    for goal in parsed.goals:
        nodes: list[SolverAttemptNode] = []
        means: list[ProofMeans] = []
        for sequence, attempt in enumerate(goal.attempts):
            solver = solvers.get(attempt.solver or "")
            if solver is None:
                issues.append(NormalizationIssue(code="unresolved-attempt-solver", detail=f"attempt names unresolved Solver {attempt.solver!r}", affected_id=attempt.attempt_id, **provenance(goal.source_artifacts[0], "normalizer")))
                continue
            input_value = Unavailable.unavailable("missing-solver-input")
            if attempt.solver_input is not None and attempt.solver_input.sent_to_solver is True:
                item = attempt.solver_input
                ref = EvidenceRef(artifact_path=item.path, artifact_hash=Hash.from_hex(item.sha256))
                input_value = Unavailable.with_value(SolverInputReference(
                    artifact=ref, language=item.language, byte_size=item.byte_size,
                    content_hash=Hash.from_hex(item.sha256), **provenance(item.path, "solver-input"),
                ))
            declared = () if attempt.declared_limit_ms is None else (DeclaredLimit(
                value=Decimal(attempt.declared_limit_ms), measure=LimitMeasure.WALL_CLOCK,
                scope=LimitScope.SOLVER_CALL, unit="ms", **provenance(goal.source_artifacts[0], "normalizer"),
            ),)
            effective = () if attempt.effective_limit_ms is None else (EffectiveLimit(
                value=Decimal(attempt.effective_limit_ms), measure=LimitMeasure.WALL_CLOCK,
                scope=LimitScope.SOLVER_CALL, unit="ms", evidence_source="proof.json round",
                **provenance(goal.source_artifacts[0], "normalizer"),
            ),)
            normalized = SolverAttempt(
                attempt_id=attempt.attempt_id, root_goal_id=goal.goal_id,
                attempt_node_id=f"node-{attempt.attempt_id}", solver=solver, sequence=sequence,
                raw_result=attempt.raw_status,
                normalized_result=EvidenceValue(
                    value=Unavailable.with_value(attempt.result) if attempt.result is not None else Unavailable.unavailable("unknown-attempt-status", attempt.raw_status),
                    **provenance(goal.source_artifacts[0], "normalizer"),
                ),
                process_result=ProcessResult(exit_status=0, **provenance(goal.source_artifacts[0], "normalizer")),
                declared_limits=declared, effective_limits=effective,
                calibration_data_hash=EvidenceValue(
                    value=Unavailable.with_value(calibration_hash) if calibration_hash is not None else Unavailable.unavailable("calibration-not-recorded"),
                    **provenance(goal.source_artifacts[0], "normalizer"),
                ),
                cpu_time=_timing(attempt.time_ms, goal.source_artifacts[0], ("solver",)),
                wall_time=_timing(None, goal.source_artifacts[0], ("solver",), clock=ClockType.WALL_CLOCK),
                resource_values=(), solver_input=input_value,
                proving=attempt.result is not None and attempt.result.value == "proved",
                **provenance(goal.source_artifacts[0], "normalizer"),
            )
            nodes.append(SolverAttemptNode(node_id=normalized.attempt_node_id, attempt=normalized, **provenance(goal.source_artifacts[0], "normalizer")))
            if normalized.proving:
                means.append(ProofMeans(kind="solver", detail=solver.name, **provenance(goal.source_artifacts[0], "normalizer")))
        outcome = Unavailable.with_value(goal.outcome) if goal.outcome is not None else Unavailable.unavailable("missing-or-unmapped-status")
        roots.append(RootGoal(
            goal_id=goal.goal_id, native_id=goal.goal_id,
            source_location=EvidenceValue(value=goal.location, **provenance(goal.source_artifacts[0], "normalizer")),
            frontend_label=EvidenceValue(value=goal.label, **provenance(goal.source_artifacts[0], "normalizer")),
            category=EvidenceValue(value=goal.category, **provenance(goal.source_artifacts[0], "normalizer")),
            outcome=EvidenceValue(value=outcome, **provenance(goal.source_artifacts[0], "normalizer")),
            cache_origin=EvidenceValue(value=goal.cache_origin, **provenance(goal.source_artifacts[0], "normalizer")),
            normalized_root_fingerprint=contract_hash(f"{goal.goal_id}:{goal.location.model_dump_json()}:{goal.label}"),
            proof_means=tuple(means), attempt_tree=tuple(nodes), **provenance(goal.source_artifacts[0], "normalizer"),
        ))
    if not roots:
        issues.append(NormalizationIssue(code="zero-root-goals", detail="Creusot evidence contains zero root goals", **provenance(evidence_path, "normalizer")))
    run_status = RunStatus.COMPLETED if context.process_exit_status in context.normal_exit_statuses else RunStatus.TOOL_ERROR
    complete = run_status == RunStatus.COMPLETED and roots and not issues and all(goal.outcome.value.state == "value" for goal in roots)
    if complete:
        task = Unavailable.with_value(TaskOutcome.FULLY_VERIFIED if all(goal.outcome.value.value.value == "proved" for goal in roots) else TaskOutcome.PARTIALLY_VERIFIED)
    else:
        task = Unavailable.unavailable("collection-incomplete-or-abnormal-run")
    cache_available = context.cache_had_content_at_start or parsed.cache_used is True or any(goal.cache_origin == "cache" for goal in parsed.goals)
    transformations = tuple(TransformationEvidence(
        root_goal_id=item.goal_id, name=item.name,
        origin=item.origin if item.origin in {"automatic-strategy", "participant", "unclassified"} else "unclassified",
        applications=1, **provenance(evidence_path, "proof-json-transformations"),
    ) for item in parsed.transformations)
    missing = _timing(None, evidence_path, ("unavailable",))
    return NormalizedRun(
        tool=Tool.CREUSOT, tool_version=context.tool_version,
        run_status=EvidenceValue(value=run_status, **provenance(evidence_path, "normalizer")),
        task_outcome=EvidenceValue(value=task, **provenance(evidence_path, "normalizer")),
        root_goals=tuple(roots), flow_initialization_checks=(),
        proof_cache=ProofCacheEvidence(
            state=EvidenceValue(value=ProofCacheState.AVAILABLE if cache_available else ProofCacheState.NOT_AVAILABLE, **provenance(evidence_path, "normalizer")),
            locations=(ProofCacheLocationEvidence(
                location_id="why3find-cache", path=context.cache_path, inspected=True,
                had_content_at_start=Unavailable.with_value(context.cache_had_content_at_start),
                **provenance(evidence_path, "normalizer"),
            ),), isolation_actions=(), **provenance(evidence_path, "normalizer"),
        ),
        resolved_solvers=tuple(context.resolved_solvers),
        phase_timings=PhaseTimings(
            frontend=missing, why3_generation=missing, total_solver_cpu=missing,
            limited_or_interrupted_solver_cpu=missing, total_cpu=missing,
            wall_clock=_timing(None, evidence_path, ("run",), clock=ClockType.WALL_CLOCK),
            **provenance(evidence_path, "normalizer"),
        ),
        effective_settings=EffectiveSettingsEvidence(settings=(), **provenance(evidence_path, "normalizer")),
        process_telemetry=ProcessTelemetrySummary(
            tracer="artifact-only-incomplete", complete=False, launches=(), maximum_parallel_processes=0,
            total_cpu_time=missing, run_wall_time=_timing(None, evidence_path, ("run",), clock=ClockType.WALL_CLOCK),
            **provenance(evidence_path, "normalizer"),
        ),
        construct_spans=(),
        specification=ExtractedSpecification(
            elements=(), unresolved_dependencies=(),
            specification_hash=Unavailable[Hash].unavailable("source-analysis-not-supplied"),
            extraction_mode="name-resolved", **provenance(evidence_path, "normalizer"),
        ),
        escape_hatches=(), tool_reported_trusted_items=(),
        interactive_proof=InteractiveProofEvidence(
            label=EvidenceValue(
                value=InteractiveLabel.INTERACTIVE if any(item.origin != "automatic-strategy" for item in transformations) else InteractiveLabel.FULLY_AUTOMATIC,
                **provenance(evidence_path, "normalizer"),
            ),
            transformations=transformations, scripts=(), **provenance(evidence_path, "normalizer"),
        ),
        issues=tuple(issues), **provenance(evidence_path, "normalizer"),
    )
