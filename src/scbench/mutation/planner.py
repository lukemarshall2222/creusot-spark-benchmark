"""Mutation selection, identity checks, and configured-count planning."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from pydantic import Field

from scbench.config.models import ProverSettings, SolverIdentity
from scbench.core import (
    ExperimentalCondition,
    Hash,
    MutationKind,
    ProofCacheState,
    PropertyLevel,
    StrictModel,
    TaskOutcome,
    Tool,
)

QUERY_MUTATION_KINDS = frozenset(
    {
        MutationKind.SOLVER_SYMBOL_RENAMING,
        MutationKind.SOLVER_ASSERTION_SHUFFLING,
        MutationKind.SOLVER_SEED_CHANGE,
        MutationKind.SOLVER_VERSION_CHANGE,
    }
)
SOURCE_MUTATION_KINDS = frozenset(
    {
        MutationKind.SOURCE_IDENTIFIER_RENAMING,
        MutationKind.SOURCE_DECLARATION_REORDERING,
    }
)
CONFIGURED_MUTATION_KINDS = SOURCE_MUTATION_KINDS | QUERY_MUTATION_KINDS


class BaseMutationSnapshot(StrictModel):
    base_run_id: str = Field(min_length=1)
    task_outcome: TaskOutcome | None
    exclusion_reason_codes: tuple[str, ...] = ()
    proof_cache_state: ProofCacheState
    condition: ExperimentalCondition
    property_level: PropertyLevel
    tool: Tool
    tool_version: str
    why3_version: str
    prover_settings: ProverSettings
    solver_identities: dict[str, SolverIdentity]


class RequestedMutationIdentity(StrictModel):
    condition: ExperimentalCondition
    property_level: PropertyLevel
    tool: Tool
    tool_version: str
    why3_version: str
    prover_settings: ProverSettings
    solver_identities: dict[str, SolverIdentity]


class MutationCheckFailure(StrictModel):
    field: str
    base_value: Any
    requested_value: Any
    reason: str


class MutationCheckResult(StrictModel):
    accepted: bool
    failures: tuple[MutationCheckFailure, ...]


class MutationPlanEntry(StrictModel):
    mutation_id: str = Field(min_length=1)
    base_run_id: str
    kind: MutationKind
    mutation_seed: int
    generator_version: str
    ordinal: int = Field(ge=0)
    mutated_source_hashes: tuple[Hash, ...] = ()
    mutated_solver_input_hashes: tuple[Hash, ...] = ()
    solver_seed_values: dict[str, int] = Field(default_factory=dict)


class MutationPlan(StrictModel):
    base_run_id: str
    entries: tuple[MutationPlanEntry, ...]
    configured_counts: dict[MutationKind, int]


class MutationPlanningRefused(ValueError):
    def __init__(self, result: MutationCheckResult) -> None:
        self.result = result
        super().__init__("; ".join(item.reason for item in result.failures))


def _identity_value(identity: SolverIdentity) -> tuple[str, str, str, str]:
    return (
        identity.name,
        identity.reported_version,
        identity.executable_hash.hex,
        identity.runtime_closure_hash.hex,
    )


def check_mutation_request(
    base: BaseMutationSnapshot,
    requested: RequestedMutationIdentity,
    *,
    kind: MutationKind,
    replaced_solver: str | None = None,
) -> MutationCheckResult:
    failures: list[MutationCheckFailure] = []

    def same(field: str, left: Any, right: Any) -> None:
        if left != right:
            failures.append(
                MutationCheckFailure(
                    field=field,
                    base_value=left,
                    requested_value=right,
                    reason=f"{field} differs from Base_Run",
                )
            )

    if base.task_outcome != TaskOutcome.FULLY_VERIFIED:
        failures.append(
            MutationCheckFailure(
                field="task_outcome",
                base_value=base.task_outcome,
                requested_value=TaskOutcome.FULLY_VERIFIED,
                reason="Base_Run is not fully verified",
            )
        )
    if base.exclusion_reason_codes:
        failures.append(
            MutationCheckFailure(
                field="headline_eligible",
                base_value=list(base.exclusion_reason_codes),
                requested_value=True,
                reason="Base_Run is not Headline_Eligible",
            )
        )
    if base.proof_cache_state != ProofCacheState.NOT_AVAILABLE:
        failures.append(
            MutationCheckFailure(
                field="proof_cache_state",
                base_value=base.proof_cache_state,
                requested_value=ProofCacheState.NOT_AVAILABLE,
                reason="Base_Run is not a Cold_Run",
            )
        )
    same("experimental_condition", base.condition, requested.condition)
    same("property_level", base.property_level, requested.property_level)
    same("tool", base.tool, requested.tool)
    same("tool_version", base.tool_version, requested.tool_version)
    same("why3_version", base.why3_version, requested.why3_version)
    same("prover_settings", base.prover_settings, requested.prover_settings)

    solver_names = sorted(set(base.solver_identities) | set(requested.solver_identities))
    for solver in solver_names:
        before = base.solver_identities.get(solver)
        after = requested.solver_identities.get(solver)
        if (
            kind == MutationKind.SOLVER_VERSION_CHANGE
            and solver == replaced_solver
            and before is not None
            and after is not None
            and before.name == after.name
        ):
            continue
        if before is None or after is None or _identity_value(before) != _identity_value(after):
            failures.append(
                MutationCheckFailure(
                    field=f"solver_identities.{solver}",
                    base_value=None if before is None else _identity_value(before),
                    requested_value=None if after is None else _identity_value(after),
                    reason=f"Solver identity for {solver} differs from Base_Run",
                )
            )
    return MutationCheckResult(accepted=not failures, failures=tuple(failures))


def plan_mutations(
    base: BaseMutationSnapshot,
    requested: RequestedMutationIdentity,
    *,
    configured_counts: Mapping[MutationKind, int],
    generator_versions: Mapping[MutationKind, str],
    seed_namespace: str,
    replaced_solver: str | None = None,
) -> MutationPlan:
    """Create every configured slot, including ones later invalid/not applicable."""

    for kind, count in configured_counts.items():
        if kind == MutationKind.CONTROL:
            if count:
                raise ValueError("control replay cannot be a configured Mutation count")
            continue
        if kind not in CONFIGURED_MUTATION_KINDS:
            raise ValueError(f"unsupported Mutation kind {kind.value}")
        if isinstance(count, bool) or count < 0:
            raise ValueError("configured Mutation counts must be nonnegative")
    # Check common identity once with a non-version kind. Version-specific
    # replacement checks are applied to version slots below.
    common_kind = next(
        (kind for kind, count in configured_counts.items() if count and kind != MutationKind.SOLVER_VERSION_CHANGE),
        MutationKind.SOLVER_VERSION_CHANGE,
    )
    checked = check_mutation_request(
        base, requested, kind=common_kind, replaced_solver=replaced_solver
    )
    if not checked.accepted:
        raise MutationPlanningRefused(checked)

    entries: list[MutationPlanEntry] = []
    normalized_counts: dict[MutationKind, int] = {}
    for kind in sorted(CONFIGURED_MUTATION_KINDS, key=lambda item: item.value):
        count = int(configured_counts.get(kind, 0))
        normalized_counts[kind] = count
        version = generator_versions.get(kind)
        if count and not version:
            raise ValueError(f"missing generator version for {kind.value}")
        if kind == MutationKind.SOLVER_VERSION_CHANGE and count:
            version_check = check_mutation_request(
                base,
                requested,
                kind=kind,
                replaced_solver=replaced_solver,
            )
            if not version_check.accepted:
                raise MutationPlanningRefused(version_check)
        for ordinal in range(count):
            payload = (
                f"{seed_namespace}\0{base.base_run_id}\0{kind.value}\0{ordinal}\0{version}"
            ).encode()
            seed = int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")
            mutation_id = hashlib.sha256(b"mutation-v1\0" + payload).hexdigest()
            entries.append(
                MutationPlanEntry(
                    mutation_id=mutation_id,
                    base_run_id=base.base_run_id,
                    kind=kind,
                    mutation_seed=seed,
                    generator_version=version or "unconfigured",
                    ordinal=ordinal,
                )
            )
    return MutationPlan(
        base_run_id=base.base_run_id,
        entries=tuple(entries),
        configured_counts=normalized_counts,
    )
