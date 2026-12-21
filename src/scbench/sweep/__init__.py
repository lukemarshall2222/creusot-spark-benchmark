"""Solver Sweep planning, execution, merging, and attribution."""

from scbench.sweep.direct import (
    DirectExecutionError,
    DirectExecutionPurpose,
    DirectSolverExecutor,
    DirectSolverPlan,
    DirectSolverRequest,
    DirectSolverResult,
)
from scbench.sweep.native import (
    NativeSweepInvocation,
    NativeSweepInvocationResult,
    NativeSweepPlan,
    SweepMergeError,
    SweepPlanningError,
    merge_native_solver_sweep,
    plan_native_solver_sweep,
)
from scbench.sweep.unique import (
    MissingSweepPair,
    UniqueSolverCounts,
    derive_unique_solver_counts,
)

__all__ = [
    "DirectExecutionError",
    "DirectExecutionPurpose",
    "DirectSolverExecutor",
    "DirectSolverPlan",
    "DirectSolverRequest",
    "DirectSolverResult",
    "MissingSweepPair",
    "NativeSweepInvocation",
    "NativeSweepInvocationResult",
    "NativeSweepPlan",
    "SweepMergeError",
    "SweepPlanningError",
    "UniqueSolverCounts",
    "derive_unique_solver_counts",
    "merge_native_solver_sweep",
    "plan_native_solver_sweep",
]
