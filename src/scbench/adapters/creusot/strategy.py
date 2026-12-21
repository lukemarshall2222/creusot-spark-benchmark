"""Creusot Controlled strategy planning and Why3find calibration evidence."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING

from scbench.adapters.protocol import (
    Capability,
    CapabilityReport,
    ControlledStrategyModeKind,
    ControlledStrategyPlan,
    ProcessStagePlan,
)
from scbench.core import Hash


class StrategyCapabilityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Why3findCalibration:
    calibration_hash: Hash
    local_velocity: Decimal
    reference_velocity: Decimal

    def effective_seconds(self, reference_seconds: Decimal) -> Decimal:
        if self.local_velocity <= 0 or self.reference_velocity <= 0 or reference_seconds <= 0:
            raise ValueError("calibration velocities and reference limit must be positive")
        return (reference_seconds * self.local_velocity / self.reference_velocity).quantize(
            Decimal("0.001"), rounding=ROUND_CEILING
        )


@dataclass(frozen=True, slots=True)
class ControlledCreusotSettings:
    solver: str
    time_seconds: Decimal
    jobs: int = 1
    proof_mode: str = "fresh"
    calibration_velocity: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        if not self.solver:
            raise ValueError("Controlled Creusot requires one Solver")
        if self.time_seconds <= 0:
            raise ValueError("Controlled Creusot time limit must be positive")
        if self.jobs != 1:
            raise ValueError("Controlled Creusot requires one proving job")
        if self.calibration_velocity <= 0:
            raise ValueError("calibration velocity must be positive")
        if self.proof_mode not in {"fresh", "update", "replay"}:
            raise ValueError("unknown proof.json mode")


def constrained_why3find_argv(settings: ControlledCreusotSettings) -> tuple[str, ...]:
    mode = {"fresh": "-f", "update": "-u", "replay": "-r"}[settings.proof_mode]
    return (
        "cargo", "creusot", "--only=prove", "--", mode, "--no-cache",
        "-j", "1", "-t", format(settings.time_seconds, "f"),
    )


def harness_driven_why3_argv(settings: ControlledCreusotSettings) -> tuple[str, ...]:
    return (
        "scbench-creusot-why3-driver", "--coma", "/scbench/coma",
        "--solver", settings.solver, "--limit", format(settings.time_seconds, "f"),
        "--no-transform", "--jobs", "1",
    )


def plan_controlled_strategy(
    mode: ControlledStrategyModeKind,
    settings: ControlledCreusotSettings,
    capabilities: CapabilityReport,
    *,
    pilot_run: bool = False,
) -> ControlledStrategyPlan:
    evidence = capabilities.fixture_evidence.get(Capability.CONTROLLED_STRATEGY)
    proven = mode in capabilities.controlled_strategy_modes and capabilities.effective_limits and evidence is not None
    if not proven and not pilot_run:
        raise StrategyCapabilityError(f"{mode.value} is unproven for the pinned Creusot image")
    fixture = evidence or Hash.from_hex("0" * 64)
    if mode == ControlledStrategyModeKind.CONSTRAINED_WHY3FIND:
        if settings.calibration_velocity != Decimal(1):
            raise ValueError("Controlled constrained Why3find requires calibration velocity 1")
        stages = (ProcessStagePlan(
            stage_id="proof", argv=constrained_why3find_argv(settings),
            environment={
                "WHY3FIND_CONFIG": "/scbench/config/one-round-no-transform.json",
                "WHY3FIND_CALIBRATION": "/scbench/config/velocity-one.json",
                "SCBENCH_WHY3FIND_SOLVER": settings.solver,
                "SCBENCH_WHY3FIND_ROUNDS": "1",
                "SCBENCH_WHY3FIND_TACTICS": "disabled",
                "SCBENCH_WHY3FIND_SPLITTING": "disabled",
            },
            read_only_inputs=("coma-output", "why3-config", "calibration", "solution-proof-state"),
            writable_outputs=("proof-output", "solver-inputs", "why3find-cache"),
        ),)
    elif mode == ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3:
        stages = (
            ProcessStagePlan(
                stage_id="frontend", argv=("cargo", "creusot", "--only=coma"),
                environment={"CARGO_NET_OFFLINE": "true"},
                read_only_inputs=("source", "vendor", "lockfile"), writable_outputs=("coma-output", "frontend-log"),
            ),
            ProcessStagePlan(
                stage_id="proof", argv=harness_driven_why3_argv(settings),
                read_only_inputs=("coma-output", "why3-config"), writable_outputs=("proof-output", "solver-inputs"),
            ),
        )
    else:
        raise ValueError(f"unsupported Creusot strategy mode: {mode.value}")
    return ControlledStrategyPlan(
        plan_id=f"creusot-{mode.value}", stages=stages,
        expected_artifact_kinds=("Coma", "proof.json", "Solver_Input", "calibration"),
        mode=mode, transformations_enabled=False, splitting_enabled=False,
        capability_fixture_hash=fixture,
    )
