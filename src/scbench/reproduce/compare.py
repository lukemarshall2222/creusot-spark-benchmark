"""Exact reproduction record comparison and immutable finalization."""

from __future__ import annotations

from decimal import Decimal
from typing import Mapping
from uuid import UUID

from scbench.archive.detail import DetailRole, read_detail_object
from scbench.archive.fs import ArtifactArchive
from scbench.config.models import ApprovalStatus, ExperimentConfiguration, Tolerance
from scbench.core import ExclusionFlag, ExclusionFlagReason, ProofCacheState, RunStatus
from scbench.run.models import (
    EligibilitySnapshot,
    HostAttributeDifference,
    ReproductionComparison,
    ReproductionMetadata,
    ReproductionOutcome,
    RootGoalDifference,
    RunRecord,
    TimingDifference,
    TimingToleranceSnapshot,
)
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore
from scbench.worker.comparability import WorkerTimingIdentity, timing_pairing


def root_goal_outcomes(record: RunRecord, archive: ArtifactArchive) -> dict[str, str]:
    reference = record.detail_objects.get(DetailRole.ROOT_GOALS.value)
    if reference is None:
        return {}
    frame = read_detail_object(archive, reference)
    return {
        str(row["goal_id"]): str(row["outcome"])
        for row in frame.select("goal_id", "outcome").to_dicts()
        if row["outcome"] is not None
    }


def _outcome(record: RunRecord) -> ReproductionOutcome:
    if record.run_status == RunStatus.COMPLETED and record.task_outcome is not None:
        return ReproductionOutcome(kind="task-outcome", value=record.task_outcome.value)
    return ReproductionOutcome(kind="run-status", value=record.run_status.value)


def _timing(record: RunRecord, key: str) -> int | None:
    timings = record.collection_summary.get("timings", {})
    measurement = timings.get(key, {}) if isinstance(timings, dict) else {}
    milliseconds = measurement.get("milliseconds", {}) if isinstance(measurement, dict) else {}
    if isinstance(milliseconds, dict) and milliseconds.get("state") == "value":
        value = milliseconds.get("value")
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    if key == "wall_clock":
        return record.execution_evidence.end_epoch_ms - record.execution_evidence.start_epoch_ms
    return None


def _snapshot(tolerance: Tolerance | None) -> TimingToleranceSnapshot | None:
    if tolerance is None:
        return None
    return TimingToleranceSnapshot(
        absolute_ms=tolerance.absolute.root,
        relative=tolerance.relative.root,
    )


def _within_tolerance(recorded: int, difference: int, tolerance: Tolerance) -> bool:
    absolute = Decimal(tolerance.absolute.root)
    relative = Decimal(tolerance.relative.root) * abs(Decimal(recorded))
    threshold = max(absolute, relative)
    return abs(Decimal(difference)) <= threshold


def _host_differences(
    recorded: RunRecord, reproduced: RunRecord
) -> tuple[HostAttributeDifference, ...]:
    left = recorded.environment.hardware_attributes if recorded.environment is not None else {}
    right = reproduced.environment.hardware_attributes if reproduced.environment is not None else {}
    differences: list[HostAttributeDifference] = []
    for name in sorted(set(left) | set(right)):
        recorded_value = left.get(name)
        measured_value = right.get(name)
        recorded_plain = (
            recorded_value.value if recorded_value is not None and recorded_value.state == "value" else None
        )
        measured_plain = (
            measured_value.value if measured_value is not None and measured_value.state == "value" else None
        )
        if recorded_plain != measured_plain:
            differences.append(
                HostAttributeDifference(
                    attribute=name,
                    recorded=recorded_plain,
                    measured=measured_plain,
                )
            )
    return tuple(differences)


def _plain_unavailable(value: object) -> object:
    return getattr(value, "value", None) if getattr(value, "state", None) == "value" else None


def _worker_differences(
    recorded: RunRecord, reproduced: RunRecord
) -> tuple[HostAttributeDifference, ...]:
    left = recorded.worker
    right = reproduced.worker
    values = {
        "worker_identity": (
            _plain_unavailable(left.authenticated_identity),
            _plain_unavailable(right.authenticated_identity),
        ),
        "hardware_class": (left.hardware_class_id, right.hardware_class_id),
        "architecture": (
            _plain_unavailable(left.architecture),
            _plain_unavailable(right.architecture),
        ),
        "virtualization_mode": (left.virtualization_mode, right.virtualization_mode),
        "emulation_mode": (left.emulation_mode, right.emulation_mode),
        "worker_comparability": (left.comparability.value, right.comparability.value),
    }
    return tuple(
        HostAttributeDifference(attribute=name, recorded=old, measured=new)
        for name, (old, new) in values.items()
        if old != new
    )


def _worker_timing_identity(record: RunRecord) -> WorkerTimingIdentity:
    identity = _plain_unavailable(record.worker.authenticated_identity)
    architecture = _plain_unavailable(record.worker.architecture)
    return WorkerTimingIdentity(
        worker_identity=str(identity or "unknown"),
        hardware_class_id=record.worker.hardware_class_id,
        architecture=str(architecture or "unknown"),
        comparability=record.worker.comparability,
    )


def _timing_difference(
    recorded: int | None,
    reproduced: int | None,
    tolerance: Tolerance | None,
    reasons: tuple[str, ...],
) -> TimingDifference:
    difference = reproduced - recorded if recorded is not None and reproduced is not None else None
    unavailable_reasons = reasons
    if difference is None:
        unavailable_reasons = (*unavailable_reasons, "one-or-both-timing-values-unavailable")
    comparable = not unavailable_reasons
    within = None
    if comparable and difference is not None and tolerance is not None:
        within = _within_tolerance(recorded, difference, tolerance)
    return TimingDifference(
        recorded_ms=recorded,
        reproduced_ms=reproduced,
        difference_ms=difference,
        tolerance=_snapshot(tolerance),
        within_tolerance=within,
        comparable=comparable,
        not_comparable_reasons=unavailable_reasons,
    )


def compare_run_records(
    recorded: RunRecord,
    reproduced: RunRecord,
    *,
    recorded_root_goals: Mapping[str, str],
    reproduced_root_goals: Mapping[str, str],
    wall_clock_tolerance: Tolerance | None,
    solver_cpu_tolerance: Tolerance | None,
    equivalent_worker_groups: tuple[frozenset[str], ...] = (),
) -> ReproductionComparison:
    """Compute the exact outcome, root-goal, host, and timing diff."""

    recorded_outcome = _outcome(recorded)
    reproduced_outcome = _outcome(reproduced)
    shared = sorted(set(recorded_root_goals) & set(reproduced_root_goals))
    differing = tuple(
        RootGoalDifference(
            goal_id=goal,
            recorded_outcome=recorded_root_goals[goal],
            reproduced_outcome=reproduced_root_goals[goal],
        )
        for goal in shared
        if recorded_root_goals[goal] != reproduced_root_goals[goal]
    )
    recorded_only = tuple(
        RootGoalDifference(goal_id=goal, recorded_outcome=recorded_root_goals[goal])
        for goal in sorted(set(recorded_root_goals) - set(reproduced_root_goals))
    )
    reproduced_only = tuple(
        RootGoalDifference(goal_id=goal, reproduced_outcome=reproduced_root_goals[goal])
        for goal in sorted(set(reproduced_root_goals) - set(recorded_root_goals))
    )
    host = _host_differences(recorded, reproduced)
    worker = _worker_differences(recorded, reproduced)
    pairing = timing_pairing(
        _worker_timing_identity(recorded),
        _worker_timing_identity(reproduced),
        equivalent_worker_groups=equivalent_worker_groups,
    )
    reasons: list[str] = []
    if host:
        reasons.append("hardware-class-attribute-mismatch")
    reasons.extend(pairing.differences)
    if recorded.execution_evidence.proof_cache_state == ProofCacheState.AVAILABLE:
        reasons.append("original-proof-cache-available")
    common_reasons = tuple(reasons)
    return ReproductionComparison(
        recorded_outcome=recorded_outcome,
        reproduced_outcome=reproduced_outcome,
        outcome_matches=recorded_outcome == reproduced_outcome,
        differing_root_goals=differing,
        recorded_only_root_goals=recorded_only,
        reproduced_only_root_goals=reproduced_only,
        wall_clock=_timing_difference(
            _timing(recorded, "wall_clock"),
            _timing(reproduced, "wall_clock"),
            wall_clock_tolerance,
            common_reasons,
        ),
        total_solver_cpu=_timing_difference(
            _timing(recorded, "total_solver_cpu"),
            _timing(reproduced, "total_solver_cpu"),
            solver_cpu_tolerance,
            common_reasons,
        ),
        host_attribute_differences=host,
        worker_differences=worker,
    )


def compare_archived_run_records(
    recorded: RunRecord,
    reproduced: RunRecord,
    *,
    archive: ArtifactArchive,
    configuration: ExperimentConfiguration,
) -> ReproductionComparison:
    return compare_run_records(
        recorded,
        reproduced,
        recorded_root_goals=root_goal_outcomes(recorded, archive),
        reproduced_root_goals=root_goal_outcomes(reproduced, archive),
        wall_clock_tolerance=configuration.reproduction.timing_tolerance,
        solver_cpu_tolerance=configuration.reproduction.solver_time_tolerance,
        equivalent_worker_groups=(
            tuple(
                item.equivalent_worker_identities
                for item in configuration.controller.virtualized_timing_hardware_classes.value
                if item.equivalent_worker_identities
            )
            if configuration.controller.virtualized_timing_hardware_classes.status
            == ApprovalStatus.APPROVED
            else ()
        ),
    )


def comparison_matches(comparison: ReproductionComparison) -> bool:
    timing_mismatch = any(
        timing.comparable and timing.within_tolerance is False
        for timing in (comparison.wall_clock, comparison.total_solver_cpu)
    )
    return comparison.matches and not timing_mismatch


def finalize_reproduction_record(
    reproduced: RunRecord,
    *,
    original_run_record_id: UUID,
    requester: object,
    applied_correction_ids: tuple[UUID, ...],
    comparison: ReproductionComparison,
) -> RunRecord:
    """Attach required reproduction evidence before the one Run_Record append."""

    from scbench.run.models import RunRequester

    typed_requester = RunRequester.model_validate(requester)
    existing = tuple(
        flag
        for flag in reproduced.exclusion_flags
        if flag.reason_code != ExclusionFlagReason.REPRODUCTION
    )
    reproduction_flag = ExclusionFlag(
        reason_code=ExclusionFlagReason.REPRODUCTION,
        gate="reproduction",
        criterion="Requirement 48.11",
        evidence={"original_run_record_id": str(original_run_record_id)},
        record_refs=(original_run_record_id,),
    )
    metadata = ReproductionMetadata(
        original_run_record_id=original_run_record_id,
        requester=typed_requester,
        applied_correction_ids=applied_correction_ids,
        comparison=comparison,
    )
    reasons = tuple(flag.reason_code.value for flag in (*existing, reproduction_flag))
    return reproduced.model_copy(
        update={
            "reproduction_metadata": metadata,
            "exclusion_flags": (*existing, reproduction_flag),
            "eligibility_snapshot_at_finalization": EligibilitySnapshot(
                determined_at=reproduced.execution_evidence.ended_at,
                headline_eligible=False,
                exclusion_reason_codes=reasons,
            ),
        }
    )


def append_reproduction_record(
    store: ResultsStore,
    record: RunRecord,
) -> RecordEnvelope[object]:
    if record.reproduction_metadata is None:
        raise ValueError("reproduction metadata and comparison are required before append")
    if record.request.run_kind.value != "reproduction":
        raise ValueError("only a Reproduction Run_Record may use this append function")
    return store.append(
        RecordType.RUN,
        "run-record-v1",
        record,
        idempotency_key=f"execution:{record.execution_id}",
    )
