"""Conversion from parsed GNATprove evidence to tool-neutral models."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from scbench.adapters.evidence import (
    ClockType,
    EffectiveSettingsEvidence,
    EvidenceValue,
    ExtractedSpecification,
    FlowInitializationCheck,
    InteractiveProofEvidence,
    NormalizationIssue,
    NormalizedRun,
    PhaseTimings,
    ProcessResult,
    ProcessTelemetrySummary,
    ProofCacheEvidence,
    ProofCacheLocationEvidence,
    ProofMeans,
    ResolvedSolver,
    ResourceValue,
    RootGoal,
    SolverAttempt,
    SolverAttemptNode,
    SolverInputReference,
    TimingSource,
    TimingValue,
    ToolReportedTrustedItem,
    TransformationEvidence,
)
from scbench.adapters.gnatprove.common import contract_hash, provenance
from scbench.adapters.gnatprove.parsers import ParsedGnatproveArtifacts
from scbench.core import (
    EvidenceRef,
    GoalOutcome,
    Hash,
    InteractiveLabel,
    ProofCacheState,
    RunStatus,
    TaskOutcome,
    Tool,
    Unavailable,
)


@dataclass(frozen=True, slots=True)
class GnatproveNormalizationContext:
    tool_version: str
    process_exit_status: int
    normal_exit_statuses: frozenset[int]
    resolved_solvers: Sequence[ResolvedSolver] = ()
    file_cache_path: str = "/scbench/cache"
    file_cache_had_content_at_start: bool = False


def _timing(value: int | None, path: str, phases: tuple[str, ...], *, clock: ClockType = ClockType.CPU) -> TimingValue:
    milliseconds = Unavailable.with_value(value) if value is not None else Unavailable.unavailable("not-reported")
    return TimingValue(
        milliseconds=milliseconds,
        resolution_ms=1,
        source=TimingSource.TOOL_REPORTED,
        clock_type=clock,
        covered_phases=phases,
        **provenance(path, "normalizer"),
    )


def normalize_parsed(
    parsed: ParsedGnatproveArtifacts,
    context: GnatproveNormalizationContext,
    *,
    evidence_path: str = "gnatprove.out",
) -> NormalizedRun:
    solvers: Mapping[str, ResolvedSolver] = {solver.name: solver for solver in context.resolved_solvers}
    issues = [
        NormalizationIssue(
            code=issue.code,
            detail=issue.detail,
            affected_id=issue.affected_id,
            **provenance(issue.artifact, "normalizer"),
        )
        for issue in parsed.issues
    ]
    roots: list[RootGoal] = []
    for goal in parsed.goals:
        nodes: list[SolverAttemptNode] = []
        means: list[ProofMeans] = []
        for sequence, attempt in enumerate(goal.attempts):
            solver = solvers.get(attempt.solver or "")
            if solver is None:
                issues.append(NormalizationIssue(
                    code="unresolved-attempt-solver",
                    detail=f"attempt names unresolved Solver {attempt.solver!r}",
                    affected_id=attempt.attempt_id,
                    **provenance(goal.source_artifacts[0], "normalizer"),
                ))
                continue
            input_value = Unavailable.unavailable("missing-solver-input")
            if attempt.solver_input is not None:
                item = attempt.solver_input
                artifact = EvidenceRef(artifact_hash=Hash.from_hex(item.sha256), artifact_path=item.path)
                input_value = Unavailable.with_value(SolverInputReference(
                    artifact=artifact,
                    language=item.language,
                    byte_size=item.byte_size,
                    content_hash=Hash.from_hex(item.sha256),
                    **provenance(item.path, "saved-solver-input"),
                ))
            raw_result = attempt.raw_status or "missing"
            normalized_result = (
                Unavailable.with_value(attempt.result)
                if attempt.result is not None
                else Unavailable.unavailable("unknown-attempt-status", raw_result)
            )
            resource_values = () if attempt.steps is None else (
                ResourceValue(
                    value=Unavailable.with_value(attempt.steps),
                    measure="steps", unit="GNATprove-reported steps",
                    **provenance(goal.source_artifacts[0], "normalizer"),
                ),
            )
            normalized_attempt = SolverAttempt(
                attempt_id=attempt.attempt_id,
                root_goal_id=goal.goal_id,
                attempt_node_id=f"node-{attempt.attempt_id}",
                solver=solver,
                sequence=sequence,
                raw_result=raw_result,
                normalized_result=EvidenceValue(value=normalized_result, **provenance(goal.source_artifacts[0], "normalizer")),
                process_result=ProcessResult(exit_status=0, **provenance(goal.source_artifacts[0], "normalizer")),
                declared_limits=(), effective_limits=(),
                calibration_data_hash=EvidenceValue(
                    value=Unavailable[Hash].not_applicable("gnatprove-no-calibration"),
                    **provenance(goal.source_artifacts[0], "normalizer"),
                ),
                cpu_time=_timing(attempt.time_ms, goal.source_artifacts[0], ("solver",)),
                wall_time=_timing(None, goal.source_artifacts[0], ("solver",), clock=ClockType.WALL_CLOCK),
                resource_values=resource_values,
                solver_input=input_value,
                proving=attempt.result is not None and attempt.result.value == "proved",
                **provenance(goal.source_artifacts[0], "normalizer"),
            )
            nodes.append(SolverAttemptNode(
                node_id=normalized_attempt.attempt_node_id,
                attempt=normalized_attempt,
                **provenance(goal.source_artifacts[0], "normalizer"),
            ))
            if normalized_attempt.proving:
                means.append(ProofMeans(kind="solver", detail=solver.name, **provenance(goal.source_artifacts[0], "normalizer")))
        if goal.outcome == GoalOutcome.PROVED and not means:
            means.append(ProofMeans(
                kind="front-end" if goal.justified else "unknown",
                detail="Justified" if goal.justified else "GNATprove reported proof without a resolved Solver attempt",
                **provenance(goal.source_artifacts[0], "normalizer"),
            ))
        outcome = Unavailable.with_value(goal.outcome) if goal.outcome else Unavailable.unavailable("missing-or-unmapped-status")
        roots.append(RootGoal(
            goal_id=goal.goal_id,
            native_id=goal.native_id,
            source_location=EvidenceValue(value=goal.location, **provenance(goal.source_artifacts[0], "normalizer")),
            frontend_label=EvidenceValue(value=goal.label, **provenance(goal.source_artifacts[0], "normalizer")),
            category=EvidenceValue(value=goal.category, **provenance(goal.source_artifacts[0], "normalizer")),
            outcome=EvidenceValue(value=outcome, **provenance(goal.source_artifacts[0], "normalizer")),
            cache_origin=EvidenceValue(value=goal.cache_origin, **provenance(goal.source_artifacts[0], "normalizer")),
            normalized_root_fingerprint=contract_hash(f"{goal.location.model_dump_json()}:{goal.label}"),
            proof_means=tuple(means), attempt_tree=tuple(nodes),
            **provenance(goal.source_artifacts[0], "normalizer"),
        ))
    checks = tuple(
        FlowInitializationCheck(
            check_id=check.check_id,
            source_location=EvidenceValue(value=check.location, **provenance(check.source_artifacts[0], "normalizer")),
            category=EvidenceValue(value=check.category, **provenance(check.source_artifacts[0], "normalizer")),
            raw_result=check.raw_status or "missing",
            result=EvidenceValue(
                value=Unavailable.with_value(check.result) if check.result else Unavailable.unavailable("missing-or-unmapped-status"),
                **provenance(check.source_artifacts[0], "normalizer"),
            ),
            **provenance(check.source_artifacts[0], "normalizer"),
        )
        for check in parsed.flow_checks
    )
    if not roots:
        issues.append(NormalizationIssue(code="zero-root-goals", detail="GNATprove evidence contains zero root goals", **provenance(evidence_path, "normalizer")))
    run_status = RunStatus.COMPLETED if context.process_exit_status in context.normal_exit_statuses else RunStatus.TOOL_ERROR
    complete = run_status == RunStatus.COMPLETED and not issues and roots and all(goal.outcome.value.state == "value" for goal in roots)
    if complete:
        all_proved = (
            all(goal.outcome.value.value == GoalOutcome.PROVED for goal in roots)
            and not any(goal.justified for goal in parsed.goals)
            and not any(check.justified for check in parsed.flow_checks)
            and not parsed.justifications
            and (parsed.summary_justified_checks or 0) == 0
            and (parsed.summary_unproved_checks or 0) == 0
        )
        all_checks = all(check.result.value.value == "passed" for check in checks)
        task_value = Unavailable.with_value(TaskOutcome.FULLY_VERIFIED if all_proved and all_checks else TaskOutcome.PARTIALLY_VERIFIED)
    else:
        task_value = Unavailable.unavailable("collection-incomplete-or-abnormal-run")
    cache_available = context.file_cache_had_content_at_start or any(goal.cache_origin == "cache" for goal in parsed.goals)
    cache_state = ProofCacheState.AVAILABLE if cache_available else ProofCacheState.NOT_AVAILABLE
    transformations = tuple(
        TransformationEvidence(
            root_goal_id=item.native_goal_id,
            name=item.name,
            origin=item.origin if item.origin in {"automatic-strategy", "participant", "unclassified"} else "unclassified",
            applications=item.applications,
            **provenance(evidence_path, "why3-session"),
        )
        for item in parsed.transformations
    )
    interactive = any(item.origin != "automatic-strategy" for item in transformations)
    trusted = tuple(
        ToolReportedTrustedItem(
            reported_kind="justification",
            raw_kind=item.raw_kind,
            location=item.location,
            aggregate_only=item.aggregate_only,
            **provenance(item.source_artifact, "gnatprove-out"),
        )
        for item in parsed.justifications
    )
    missing = _timing(None, evidence_path, ("unavailable",))
    return NormalizedRun(
        tool=Tool.GNATPROVE,
        tool_version=context.tool_version,
        run_status=EvidenceValue(value=run_status, **provenance(evidence_path, "normalizer")),
        task_outcome=EvidenceValue(value=task_value, **provenance(evidence_path, "normalizer")),
        root_goals=tuple(roots), flow_initialization_checks=checks,
        proof_cache=ProofCacheEvidence(
            state=EvidenceValue(value=cache_state, **provenance(evidence_path, "normalizer")),
            locations=(ProofCacheLocationEvidence(
                location_id="file-memcached-cache", path=context.file_cache_path,
                inspected=True, had_content_at_start=Unavailable.with_value(context.file_cache_had_content_at_start),
                **provenance(evidence_path, "normalizer"),
            ),),
            isolation_actions=(), **provenance(evidence_path, "normalizer"),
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
            total_cpu_time=missing,
            run_wall_time=_timing(None, evidence_path, ("run",), clock=ClockType.WALL_CLOCK),
            **provenance(evidence_path, "normalizer"),
        ),
        construct_spans=(),
        specification=ExtractedSpecification(
            elements=(), unresolved_dependencies=(),
            specification_hash=Unavailable[Hash].unavailable("source-analysis-not-supplied"),
            extraction_mode="name-resolved", **provenance(evidence_path, "normalizer"),
        ),
        escape_hatches=(),
        tool_reported_trusted_items=trusted,
        interactive_proof=InteractiveProofEvidence(
            label=EvidenceValue(value=InteractiveLabel.INTERACTIVE if interactive else InteractiveLabel.FULLY_AUTOMATIC, **provenance(evidence_path, "normalizer")),
            transformations=transformations, scripts=(), **provenance(evidence_path, "normalizer"),
        ),
        issues=tuple(issues),
        **provenance(evidence_path, "normalizer"),
    )
