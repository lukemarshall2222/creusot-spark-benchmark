"""Specification, participant, Pilot, and Reproduction protocol gates."""

from __future__ import annotations

from scbench.core import EvidenceRef, ExclusionFlag, ExclusionFlagReason
from scbench.gates.engine import GateContext, GateIncomplete, GateRegistry
from scbench.run.models import RequesterKind, RunKind


def _optional_record_ref(value, name: str):  # type: ignore[no-untyped-def]
    identifier = getattr(value, name, None)
    return (identifier,) if identifier is not None else ()


def register_protocol_gates(registry: GateRegistry) -> None:
    @registry.register("sign-off", "Requirement 30.5")
    def sign_off(context: GateContext):
        condition = context.sign_off_condition
        unscored = (
            getattr(condition, "unscored", False)
            if condition is not None
            else context.run.frozen_sign_off_id is None
        )
        if not unscored:
            return ()
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.UNSCORED,
                gate="sign-off",
                criterion="Requirement 30.5",
                evidence={
                    "task_id": context.run.task_version.task_id,
                    "task_version": context.run.task_version.version,
                    "complete_approving_sign_off_at_request": False,
                },
                record_refs=_optional_record_ref(condition, "complete_sign_off_id"),
            ),
        )

    @registry.register("frozen-specification", "Requirements 31.4 and 31.5")
    def frozen_specification(context: GateContext):
        analysis = context.run.source_analysis
        flags: list[ExclusionFlag] = []
        if analysis is None or analysis.specification.specification_hash.state != "value":
            evidence = {
                "missing_reasons": (
                    analysis.specification.missing_reasons if analysis is not None else ("source analysis absent",)
                )
            }
            flags.append(
                ExclusionFlag(
                    reason_code=ExclusionFlagReason.INVALID_SPECIFICATION,
                    gate="frozen-specification",
                    criterion="Requirement 31.4",
                    evidence=evidence,
                    artifact_refs=(EvidenceRef(json_pointer="/source_analysis/specification"),),
                )
            )
        check = context.frozen_check
        if check is not None and getattr(check, "exclusion_reason", None) == ExclusionFlagReason.INVALID_SPECIFICATION:
            payload = check.model_dump(mode="json") if hasattr(check, "model_dump") else dict(check)
            flags.append(
                ExclusionFlag(
                    reason_code=ExclusionFlagReason.INVALID_SPECIFICATION,
                    gate="frozen-specification",
                    criterion="Requirement 31.5",
                    evidence=payload,
                    record_refs=_optional_record_ref(check, "associated_frozen_specification_id"),
                    artifact_refs=(EvidenceRef(json_pointer="/source_analysis/specification"),),
                )
            )
        return tuple(flags)

    @registry.register("training", "Requirement 36.4")
    def training(context: GateContext):
        requester = context.run.request.requester
        if requester is None or requester.kind != RequesterKind.PARTICIPANT:
            return ()
        evidence = context.unequal_training
        if evidence is None:
            raise GateIncomplete(
                "Participant_Metadata or corrected training evidence is unavailable"
            )
        if not getattr(evidence, "unequal", False):
            return ()
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.UNEQUAL_TRAINING,
                gate="training",
                criterion="Requirement 36.4",
                evidence=evidence.model_dump(mode="json"),
            ),
        )

    @registry.register("assignment", "Requirement 37.2")
    def assignment(context: GateContext):
        requester = context.run.request.requester
        if requester is None or requester.kind != RequesterKind.PARTICIPANT:
            return ()
        evidence = context.assignment_condition
        if evidence is None:
            raise GateIncomplete("corrected Assignment_Record evidence is unavailable")
        if not getattr(evidence, "unassigned", False):
            return ()
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.UNASSIGNED_PARTICIPANT,
                gate="assignment",
                criterion="Requirement 37.2",
                evidence=evidence.model_dump(mode="json"),
            ),
        )

    @registry.register("pilot", "Requirement 38.2")
    def pilot(context: GateContext):
        membership = context.pilot_membership
        is_pilot = (
            getattr(membership, "is_pilot", False)
            if membership is not None
            else context.run.pilot
        )
        if not is_pilot:
            return ()
        evidence = (
            membership.model_dump(mode="json")
            if membership is not None
            else {
                "run_id": str(context.run.execution_id),
                "configuration_version": context.run.configuration.version,
                "is_pilot": True,
            }
        )
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.PILOT,
                gate="pilot",
                criterion="Requirement 38.2",
                evidence=evidence,
            ),
        )

    @registry.register("reproduction", "Requirement 48.11")
    def reproduction(context: GateContext):
        if context.run.request.run_kind != RunKind.REPRODUCTION:
            return ()
        original = context.run.request.reproduction
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.REPRODUCTION,
                gate="reproduction",
                criterion="Requirement 48.11",
                evidence={
                    "original_run_record_id": str(original.record_id) if original is not None else None
                },
                record_refs=(original.record_id,) if original is not None else (),
            ),
        )
