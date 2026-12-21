"""Tool-native GNATprove Solver Sweep planning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from scbench.adapters.gnatprove.parsers import ParsedSolverInput
from scbench.adapters.gnatprove.solvers import reject_home_why3_configuration
from scbench.adapters.protocol import ProcessPlan, ProcessStagePlan


class GnatproveSweepPlanningError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class GnatproveExplicitLimits:
    timeout_seconds: int
    steps: int
    memlimit_mb: int
    jobs: int

    def __post_init__(self) -> None:
        if self.timeout_seconds < 0 or self.steps < 0 or self.memlimit_mb < 0:
            raise GnatproveSweepPlanningError("timeout, steps, and memory limits must be nonnegative")
        if self.jobs < 1:
            raise GnatproveSweepPlanningError("parallelism must be at least one")


def controlled_argv(
    *,
    project_file: str,
    prover: str,
    limits: GnatproveExplicitLimits,
    why3_conf: str,
    cache_dir: str,
) -> tuple[str, ...]:
    reject_home_why3_configuration(why3_conf)
    argv = (
        "gnatprove", "-P", project_file,
        "--mode=prove",
        "--proof=per_check",
        f"--prover={prover}",
        f"--timeout={limits.timeout_seconds}",
        f"--steps={limits.steps}",
        f"--memlimit={limits.memlimit_mb}",
        "-j", str(limits.jobs),
        f"--why3-conf={why3_conf}",
        f"--memcached-server=file:{cache_dir}",
        "--debug-save-vcs",
        "--report=statistics",
    )
    if any(argument == "--level" or argument.startswith("--level=") for argument in argv):
        raise AssertionError("Controlled GNATprove must not use a level preset")
    return argv


def plan_solver_sweep(
    solvers: Sequence[str],
    *,
    project_file: str,
    limits: GnatproveExplicitLimits,
    why3_conf: str,
    cache_root: str = "/scbench/cache",
) -> tuple[ProcessPlan, ...]:
    if not solvers:
        raise GnatproveSweepPlanningError("a GNATprove Solver Sweep requires at least one Solver")
    if len(solvers) != len(set(solvers)):
        raise GnatproveSweepPlanningError("GNATprove Solver Sweep Solver names must be unique")
    plans: list[ProcessPlan] = []
    for index, solver in enumerate(solvers):
        safe_solver = solver.replace("/", "_").replace("..", "_")
        cache_dir = f"{cache_root}/{index:03d}-{safe_solver}"
        output_dir = f"proof-{index:03d}-{safe_solver}"
        plans.append(ProcessPlan(
            plan_id=f"gnatprove-sweep-{index:03d}-{safe_solver}",
            stages=(ProcessStagePlan(
                stage_id="gnatprove",
                argv=controlled_argv(
                    project_file=project_file,
                    prover=solver,
                    limits=limits,
                    why3_conf=why3_conf,
                    cache_dir=cache_dir,
                ),
                environment={"HOME": "/scbench/empty-home", "XDG_CONFIG_HOME": "/scbench/empty-xdg"},
                read_only_inputs=("source", "why3-config", "solution-proof-state"),
                writable_outputs=(output_dir, cache_dir),
            ),),
            expected_artifact_kinds=("tool-log", "gnatprove.out", "Why3-session", "Solver_Input", "why3-config"),
        ))
    return tuple(plans)


def verify_archived_inputs_were_sent(inputs: Sequence[ParsedSolverInput]) -> tuple[str, ...]:
    """Validate fixture telemetry linking saved files to actual Solver launches."""

    failures: list[str] = []
    if not inputs:
        return ("fixture produced no saved Solver Inputs",)
    for item in inputs:
        if item.native_goal_id is None or item.solver is None:
            failures.append(f"{item.path}: missing goal/Solver association")
        if item.sent_to_solver is not True:
            failures.append(f"{item.path}: fixture did not prove this archived input was sent")
    return tuple(failures)
