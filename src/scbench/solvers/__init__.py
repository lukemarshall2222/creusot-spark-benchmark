"""Controlled Solver resolution, driver hashing, and identity checks."""

from scbench.solvers.drivers import (
    DriverBundleResolution,
    DriverFile,
    hash_driver_graph,
    parse_driver_imports,
    resolve_driver_bundle,
)
from scbench.solvers.identity import (
    ControlledSolverIdentityEvidence,
    SolverProbeCollection,
    ToolSolverIdentityEvidence,
    collect_solver_identities,
    compare_solver_identities,
    register_solver_identity_check,
    select_expected_identities,
    solver_identity_failures,
)
from scbench.solvers.resolve import (
    BinaryResolutionError,
    BinaryResolutionReason,
    ResolvedBinary,
    VersionQueryResult,
    resolve_binary_in_namespace,
    runtime_closure_hash,
    validate_runtime_closure,
)

__all__ = [
    "BinaryResolutionError",
    "BinaryResolutionReason",
    "ControlledSolverIdentityEvidence",
    "DriverBundleResolution",
    "DriverFile",
    "ResolvedBinary",
    "SolverProbeCollection",
    "ToolSolverIdentityEvidence",
    "VersionQueryResult",
    "collect_solver_identities",
    "compare_solver_identities",
    "hash_driver_graph",
    "parse_driver_imports",
    "register_solver_identity_check",
    "resolve_binary_in_namespace",
    "resolve_driver_bundle",
    "runtime_closure_hash",
    "select_expected_identities",
    "solver_identity_failures",
    "validate_runtime_closure",
]
