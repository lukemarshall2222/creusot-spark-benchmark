"""GNATprove single-invocation child-phase mount layout."""

from __future__ import annotations

from dataclasses import dataclass

from scbench.adapters.protocol import Capability, CapabilityReport, ProcessPlan, ProcessStagePlan


class StageCapabilityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ChildPhaseOutput:
    child_phase: str
    mount: str
    accepted_artifact_kinds: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GnatproveStageDecision:
    plan: ProcessPlan
    child_outputs: tuple[ChildPhaseOutput, ...]
    pilot_only: bool
    capability_evidence: str | None


def plan_stage_layout(
    argv: tuple[str, ...],
    capabilities: CapabilityReport,
    *,
    pilot_run: bool,
) -> GnatproveStageDecision:
    """Plan one GNATprove process with disjoint child-phase output mounts.

    GNATprove itself remains one complete invocation.  The pinned image is
    responsible for routing gnat2why and gnatwhy3/prover child writes to these
    mounts.  Without fixture evidence, scored use is refused and Pilot use is
    explicitly marked.
    """

    evidence = capabilities.fixture_evidence.get(Capability.STAGE_SEPARATION)
    proven = capabilities.stage_separation and evidence is not None
    if not proven and not pilot_run:
        raise StageCapabilityError(
            "GNATprove child-phase output separation is unproven for this pinned version; only Pilot capability Runs are allowed"
        )
    child_outputs = (
        ChildPhaseOutput("gnat2why", "/scbench/output/translation", ("spark", "translation-log")),
        ChildPhaseOutput("gnatwhy3-and-provers", "/scbench/output/proof", ("gnatprove.out", "SARIF", "Why3-session", "Solver_Input", "proof-log")),
    )
    plan = ProcessPlan(
        plan_id="gnatprove-single-invocation-separated-child-output",
        stages=(ProcessStagePlan(
            stage_id="gnatprove",
            argv=argv,
            environment={
                "HOME": "/scbench/empty-home",
                "XDG_CONFIG_HOME": "/scbench/empty-xdg",
                "SCBENCH_GNAT2WHY_OUTPUT": child_outputs[0].mount,
                "SCBENCH_GNATWHY3_OUTPUT": child_outputs[1].mount,
            },
            read_only_inputs=("source", "why3-config", "solution-proof-state"),
            writable_outputs=tuple(item.mount for item in child_outputs),
        ),),
        expected_artifact_kinds=("tool-log", "gnatprove.out", "Why3-session", "Solver_Input", "why3-config"),
    )
    return GnatproveStageDecision(
        plan=plan,
        child_outputs=child_outputs,
        pilot_only=not proven,
        capability_evidence=evidence.hex if evidence else None,
    )
