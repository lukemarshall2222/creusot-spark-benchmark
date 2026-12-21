"""Interactive-proof and Escape_Hatch exclusion gates."""

from __future__ import annotations

from scbench.core import (
    EvidenceRef,
    ExclusionFlag,
    ExclusionFlagReason,
    InteractiveLabel,
    Permission,
)
from scbench.gates.engine import GateContext, GateRegistry


def _detection_evidence(detection):  # type: ignore[no-untyped-def]
    return {
        "candidate_id": detection.candidate_id,
        "kind": detection.kind,
        "locations": tuple(location.model_dump(mode="json") for location in detection.locations),
        "declared": detection.declared,
        "declaration_ids": detection.declaration_ids,
    }


def register_proof_gates(registry: GateRegistry) -> None:
    @registry.register("interactive-proof", "Requirement 33.1", dependencies=("collection",))
    def interactive_proof(context: GateContext):
        source = context.run.source_analysis
        if source is None or source.interactive_proof.label != InteractiveLabel.INTERACTIVE:
            return ()
        if context.task.interactive_proof != Permission.NOT_ALLOWED:
            return ()
        affected = tuple(
            item.root_goal_id
            for item in source.interactive_proof.per_root_goal
            if item.participant_transformations > 0 or item.proof_script_lines > 0
        )
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.FORBIDDEN_INTERACTIVE_PROOF,
                gate="interactive-proof",
                criterion="Requirement 33.1",
                evidence={"root_goal_ids": affected},
                artifact_refs=(
                    EvidenceRef(json_pointer="/source_analysis/interactive_proof"),
                ),
            ),
        )

    @registry.register("escape-hatch", "Requirements 34.1 and 34.2", dependencies=("collection",))
    def escape_hatch(context: GateContext):
        source = context.run.source_analysis
        if source is None:
            return ()
        detections = source.escape_hatches.detections
        undeclared = tuple(
            _detection_evidence(item) for item in detections if not item.declared
        )
        flags: list[ExclusionFlag] = []
        if undeclared:
            flags.append(
                ExclusionFlag(
                    reason_code=ExclusionFlagReason.UNDECLARED_ESCAPE_HATCH,
                    gate="escape-hatch",
                    criterion="Requirement 34.1",
                    evidence={"escape_hatches": undeclared},
                    artifact_refs=(
                        EvidenceRef(json_pointer="/source_analysis/escape_hatches"),
                    ),
                )
            )
        if detections and context.task.escape_hatches == Permission.NOT_ALLOWED:
            flags.append(
                ExclusionFlag(
                    reason_code=ExclusionFlagReason.FORBIDDEN_ESCAPE_HATCH,
                    gate="escape-hatch",
                    criterion="Requirement 34.2",
                    evidence={
                        "escape_hatches": tuple(_detection_evidence(item) for item in detections)
                    },
                    artifact_refs=(
                        EvidenceRef(json_pointer="/source_analysis/escape_hatches"),
                    ),
                )
            )
        return tuple(flags)
