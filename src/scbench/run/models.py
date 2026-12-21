"""Strict Run request, planning, pre-start, and terminal record models."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import ConfigDict, Field, RootModel, field_serializer, model_validator

from scbench.config.models import ProofCertificateMode, ProverSettings, SolverIdentity
from scbench.core import (
    DetailObjectRef,
    EvidenceRef,
    ExclusionFlag,
    ExperimentalCondition,
    Hash,
    PropertyLevel,
    ProofCacheState,
    RunStatus,
    SourceLocation,
    StrictModel,
    TaskOutcome,
    Tool,
    UtcInstant,
    Unavailable,
    VersionedRuleRef,
    WorkerComparability,
    canonical_payload_bytes,
    content_hash,
)
from scbench.corpus.models import ConfigurationVersionReference, TaskVersionReference
from scbench.source.models import SourceAnalysisRecord

ASSIGNED_SETTINGS_HASH_DOMAIN = "assigned-settings-v1"
EXECUTION_PLAN_HASH_DOMAIN = "execution-plan-v1"


class RunKind(StrEnum):
    NORMAL = "normal"
    COLD_RUN = "cold-run"
    SOLVER_SWEEP = "solver-sweep"
    MUTATION = "mutation"
    CONTROL_REPLAY = "control-replay"
    REPRODUCTION = "reproduction"
    POST_CHANGE_VERIFICATION = "post-change-verification"


class RequesterKind(StrEnum):
    PARTICIPANT = "participant"
    EXPERIMENTER = "experimenter"


class RunRequester(StrictModel):
    kind: RequesterKind
    identifier: str = Field(min_length=1)


class RunRecordReference(StrictModel):
    record_id: UUID
    content_hash: Hash


class RecordedMutatedInput(StrictModel):
    """One deterministic mutation input required for reproduction."""

    input_id: str = Field(min_length=1)
    input_kind: Literal["source-tree", "solver-input"]
    base_content_hash: Hash
    recorded_content_hash: Hash


class MutationReference(StrictModel):
    mutation_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    settings_changes: dict[str, Any] = Field(default_factory=dict)
    mutation_seed: int | None = Field(default=None, ge=0)
    generator_version: str | None = None
    mutated_inputs: tuple[RecordedMutatedInput, ...] = ()


class RunRequest(StrictModel):
    """A request as received, including invalid values needed for refusal evidence.

    Supplied settings are never execution inputs. They are retained only so a
    pre-start check can compare and refuse them.
    """

    request_id: UUID
    task_version: TaskVersionReference | None = None
    tool: Tool | str | None = None
    solution_commit: str | None = None
    experimental_condition: (
        ExperimentalCondition | str | tuple[ExperimentalCondition | str, ...] | None
    ) = None
    property_level: PropertyLevel | str | None = None
    requester: RunRequester | None = None
    run_kind: RunKind = RunKind.NORMAL
    base_run: RunRecordReference | None = None
    mutation: MutationReference | None = None
    reproduction: RunRecordReference | None = None
    # Reproductions retain their own kind while replaying the original sweep.
    is_solver_sweep: bool = False
    change_request_id: str | None = None
    supplied_settings: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_kind_references(self) -> Self:
        # Missing references are refusal reasons rather than schema errors.
        if self.run_kind == RunKind.MUTATION and self.mutation is None:
            return self
        return self

    def condition_values(self) -> tuple[str, ...]:
        value = self.experimental_condition
        if value is None:
            return ()
        if isinstance(value, tuple):
            return tuple(item.value if isinstance(item, ExperimentalCondition) else item for item in value)
        return (value.value if isinstance(value, ExperimentalCondition) else value,)

    def valid_condition(self) -> ExperimentalCondition | None:
        values = self.condition_values()
        if len(values) != 1:
            return None
        try:
            return ExperimentalCondition(values[0])
        except ValueError:
            return None

    def valid_tool(self) -> Tool | None:
        try:
            return Tool(self.tool) if self.tool is not None else None
        except ValueError:
            return None

    def valid_property_level(self) -> PropertyLevel | None:
        try:
            return PropertyLevel(self.property_level) if self.property_level is not None else None
        except ValueError:
            return None


class SettingSourceKind(StrEnum):
    CONFIGURATION = "configuration"
    PINNED_DEFAULT = "pinned-default"
    BASE_RUN = "base-run"
    MUTATION = "mutation"
    CORRECTED_ORIGINAL_RUN = "corrected-original-run"


class SettingSource(StrictModel):
    kind: SettingSourceKind
    reference: str = Field(min_length=1)


class AssignedSettings(StrictModel):
    """Every proof-affecting value selected before process planning."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prover_settings: ProverSettings
    solver_identities: dict[str, SolverIdentity] = Field(default_factory=dict)
    controlled_strategy_mode: str | None = None
    controlled_strategy_fixture_hash: Hash | None = None
    proof_certificate_mode: ProofCertificateMode
    value_sources: dict[str, SettingSource]
    settings_hash: Hash

    @classmethod
    def create(
        cls,
        *,
        prover_settings: ProverSettings,
        solver_identities: dict[str, SolverIdentity] | None = None,
        controlled_strategy_mode: str | None,
        controlled_strategy_fixture_hash: Hash | None,
        proof_certificate_mode: ProofCertificateMode,
        value_sources: dict[str, SettingSource],
    ) -> AssignedSettings:
        values: dict[str, Any] = {
            "prover_settings": prover_settings,
            "solver_identities": solver_identities or {},
            "controlled_strategy_mode": controlled_strategy_mode,
            "controlled_strategy_fixture_hash": controlled_strategy_fixture_hash,
            "proof_certificate_mode": proof_certificate_mode,
            "value_sources": value_sources,
        }
        digest = Hash.from_hex(
            content_hash(ASSIGNED_SETTINGS_HASH_DOMAIN, canonical_payload_bytes(values))
        )
        return cls(**values, settings_hash=digest)

    def verify_hash(self) -> bool:
        recreated = self.create(
            prover_settings=self.prover_settings,
            solver_identities=self.solver_identities,
            controlled_strategy_mode=self.controlled_strategy_mode,
            controlled_strategy_fixture_hash=self.controlled_strategy_fixture_hash,
            proof_certificate_mode=self.proof_certificate_mode,
            value_sources=self.value_sources,
        )
        return recreated.settings_hash == self.settings_hash


class WorkerExecutionId(RootModel[UUID]):
    """Stable dispatch identity used for recovery and replay binding."""

    @field_serializer("root")
    def serialize_id(self, value: UUID) -> str:
        return str(value)

    def __str__(self) -> str:
        return str(self.root)


class InputObjectRef(StrictModel):
    """A content-addressed object the worker must verify before launch."""

    object_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    content_hash: Hash


class MountPlan(StrictModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    read_only: bool


class ExecutionStage(StrictModel):
    stage_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str] = Field(default_factory=dict)
    mounts: tuple[MountPlan, ...] = ()


class ExecutionPlan(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: UUID
    request: RunRequest | None = None
    worker_execution_id: WorkerExecutionId
    assigned_worker_identity: str = Field(min_length=1)
    configuration: ConfigurationVersionReference
    platform: str = Field(min_length=1)
    image_manifest_digest: Hash
    image_index_digest: Hash | None = None
    input_objects: tuple[InputObjectRef, ...] = ()
    stages: tuple[ExecutionStage, ...] = Field(min_length=1)
    cpuset: frozenset[int] | None = None
    tracer: str = Field(min_length=1)
    network_allowed: bool = False
    environment_allowlist: frozenset[str] = Field(default_factory=frozenset)
    plan_hash: Hash

    @staticmethod
    def _identity_values(values: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(values)
        normalized.pop("plan_hash", None)
        for set_field in ("cpuset", "environment_allowlist"):
            if isinstance(normalized.get(set_field), (set, frozenset)):
                normalized[set_field] = sorted(normalized[set_field])
        return normalized

    @classmethod
    def create(cls, **values: Any) -> ExecutionPlan:
        values = dict(values)
        values.pop("plan_hash", None)
        # Validate first so omitted defaults and input coercions become part of
        # the same canonical document a receiver reconstructs.
        provisional = cls(**values, plan_hash=Hash.from_hex("0" * 64))
        payload = provisional.canonical_bytes()
        digest = Hash.from_hex(content_hash(EXECUTION_PLAN_HASH_DOMAIN, payload))
        return provisional.model_copy(update={"plan_hash": digest})

    def canonical_bytes(self) -> bytes:
        """Return the exact immutable bytes persisted and sent to every worker."""

        values = self.model_dump(mode="python", exclude={"plan_hash"})
        return canonical_payload_bytes(self._identity_values(values))

    def verify_hash(self) -> bool:
        return self.plan_hash == Hash.from_hex(
            content_hash(EXECUTION_PLAN_HASH_DOMAIN, self.canonical_bytes())
        )

    @classmethod
    def from_canonical_bytes(cls, payload: bytes, plan_hash: Hash) -> ExecutionPlan:
        """Parse an exact canonical plan document and fail closed on any change."""

        import json

        try:
            decoded = json.loads(payload)
        except (UnicodeDecodeError, ValueError) as error:
            raise ValueError("Execution Plan is not valid UTF-8 canonical JSON") from error
        if canonical_payload_bytes(decoded) != payload:
            raise ValueError("Execution Plan bytes are not canonical JSON")
        plan = cls.model_validate({**decoded, "plan_hash": plan_hash.model_dump(mode="json")})
        if not plan.verify_hash():
            raise ValueError("Execution Plan hash mismatch")
        return plan


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_EVALUATED = "not_evaluated"


class CheckFailure(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    location: SourceLocation | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class CheckResult(StrictModel):
    check_name: str = Field(min_length=1)
    status: CheckStatus
    reasons: tuple[CheckFailure, ...] = ()
    evidence_refs: tuple[EvidenceRef, ...] = ()
    failed_prerequisites: tuple[str, ...] = ()
    started_at: UtcInstant
    ended_at: UtcInstant

    @model_validator(mode="after")
    def validate_state(self) -> Self:
        if self.status == CheckStatus.PASSED and (self.reasons or self.failed_prerequisites):
            raise ValueError("passed checks cannot carry reasons or failed prerequisites")
        if self.status == CheckStatus.FAILED and not self.reasons:
            raise ValueError("failed checks require at least one reason")
        if self.status == CheckStatus.NOT_EVALUATED and not self.failed_prerequisites:
            raise ValueError("not_evaluated checks require a failed prerequisite")
        return self


class SolverEnvironment(StrictModel):
    name: str = Field(min_length=1)
    reported_version: Unavailable[str]
    executable_hash: Unavailable[Hash]


class WorkerRecord(StrictModel):
    """Secret-free worker identity and timing classification on a Run."""

    worker_execution_id: WorkerExecutionId | None = None
    authenticated_identity: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    assigned_identity: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    architecture: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    hardware_class_id: str | None = None
    provider_name: str | None = None
    provider_version: str | None = None
    virtualization_mode: str | None = None
    emulation_mode: str | None = None
    native_architecture: str | None = None
    image_architecture: str | None = None
    comparability: WorkerComparability = WorkerComparability.UNKNOWN
    undetermined_comparability_facts: tuple[str, ...] = ("worker_observation",)
    preflight_results: tuple[dict[str, Any], ...] = ()


class EnvironmentRecord(StrictModel):
    tool_version: Unavailable[str]
    why3_version: Unavailable[str]
    why3find_version: Unavailable[str]
    gnat_compiler_version: Unavailable[str]
    rust_toolchain_version: Unavailable[str]
    solvers: tuple[SolverEnvironment, ...]
    image_manifest_digest: Unavailable[Hash]
    image_index_digest: Unavailable[Hash]
    hardware_id: Unavailable[str]
    hardware_attributes: dict[str, Unavailable[str | int | bool]]
    assigned_settings: AssignedSettings
    solution_commit: str = Field(min_length=40, max_length=40)
    system_version: str = Field(min_length=1)
    corpus_version: str = Field(min_length=1)
    configuration_version: str = Field(min_length=1)
    controller_macos_release: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].not_applicable("non-local-worker")
    )
    controller_architecture: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].not_applicable("non-local-worker")
    )
    authenticated_worker_identity: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    worker_linux_kernel: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    worker_architecture: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    provider_name: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].not_applicable("non-local-worker")
    )
    provider_version: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].not_applicable("non-local-worker")
    )
    virtualization_mode: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    emulation_mode: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].unavailable("not-recorded")
    )
    allocated_cpu_count: Unavailable[int] = Field(
        default_factory=lambda: Unavailable[int].unavailable("not-recorded")
    )
    allocated_memory_bytes: Unavailable[int] = Field(
        default_factory=lambda: Unavailable[int].unavailable("not-recorded")
    )
    shared_filesystem_mode: Unavailable[str] = Field(
        default_factory=lambda: Unavailable[str].not_applicable("non-local-worker")
    )
    supported_image_platforms: tuple[str, ...] = ()
    worker_comparability: WorkerComparability = WorkerComparability.UNKNOWN
    undetermined_comparability_facts: tuple[str, ...] = ("worker_observation",)


class EligibilitySnapshot(StrictModel):
    """Informational only; effective eligibility must be recomputed with Corrections."""

    determined_at: UtcInstant
    headline_eligible: bool
    exclusion_reason_codes: tuple[str, ...] = ()


class RunExecutionEvidence(StrictModel):
    """Terminal process, cache, test, artifact, and host-overlap evidence."""

    started_at: UtcInstant
    ended_at: UtcInstant
    start_epoch_ms: int = Field(ge=0)
    end_epoch_ms: int = Field(ge=0)
    exit_status: int | None = None
    termination_signal: int | None = None
    source_tree_hash: Hash
    artifact_manifest_ref: EvidenceRef | None = None
    proof_cache_state: ProofCacheState
    proof_cache_locations: tuple[dict[str, Any], ...] = ()
    root_goal_cache_origins: dict[str, str] = Field(default_factory=dict)
    test_vector_results: tuple[dict[str, Any], ...] = ()
    compiler_version: str | None = None
    compiler_flags: tuple[str, ...] = ()
    runtime_checks_enabled: bool | None = None
    effective_parallelism: int | None = Field(default=None, ge=0)
    overlapping_run_count: int = Field(default=0, ge=0)
    overlapping_performance_record_count: int = Field(default=0, ge=0)
    peak_concurrency: int = Field(default=0, ge=0)
    interruption_reason: str | None = None

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        if self.end_epoch_ms < self.start_epoch_ms:
            raise ValueError("Run end cannot precede Run start")
        return self


class ReproductionOutcome(StrictModel):
    kind: Literal["task-outcome", "run-status"]
    value: str = Field(min_length=1)


class RootGoalDifference(StrictModel):
    goal_id: str = Field(min_length=1)
    recorded_outcome: str | None = None
    reproduced_outcome: str | None = None


class TimingToleranceSnapshot(StrictModel):
    absolute_ms: str | None = None
    relative: str | None = None


class TimingDifference(StrictModel):
    recorded_ms: int | None = None
    reproduced_ms: int | None = None
    difference_ms: int | None = None
    tolerance: TimingToleranceSnapshot | None = None
    within_tolerance: bool | None = None
    comparable: bool
    not_comparable_reasons: tuple[str, ...] = ()


class HostAttributeDifference(StrictModel):
    attribute: str = Field(min_length=1)
    recorded: Any
    measured: Any


class ReproductionComparison(StrictModel):
    recorded_outcome: ReproductionOutcome
    reproduced_outcome: ReproductionOutcome
    outcome_matches: bool
    differing_root_goals: tuple[RootGoalDifference, ...] = ()
    recorded_only_root_goals: tuple[RootGoalDifference, ...] = ()
    reproduced_only_root_goals: tuple[RootGoalDifference, ...] = ()
    wall_clock: TimingDifference
    total_solver_cpu: TimingDifference
    host_attribute_differences: tuple[HostAttributeDifference, ...] = ()
    worker_differences: tuple[HostAttributeDifference, ...] = ()

    @property
    def matches(self) -> bool:
        return (
            self.outcome_matches
            and not self.differing_root_goals
            and not self.recorded_only_root_goals
            and not self.reproduced_only_root_goals
        )


class ReproductionMetadata(StrictModel):
    original_run_record_id: UUID
    requester: RunRequester
    applied_correction_ids: tuple[UUID, ...] = ()
    comparison: ReproductionComparison


class RunRecord(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: UUID
    request: RunRequest
    task_version: TaskVersionReference
    tool: Tool
    property_level: PropertyLevel
    experimental_condition: ExperimentalCondition
    configuration: ConfigurationVersionReference
    assigned_settings: AssignedSettings
    execution_plan_hash: Hash
    solution_commit: str = Field(min_length=40, max_length=64)
    solution_committer_timestamp_utc: UtcInstant | None = None
    run_level_budget_ms: int = Field(ge=0)
    is_solver_sweep: bool = False
    run_status: RunStatus
    task_outcome: TaskOutcome | None = None
    environment: EnvironmentRecord | None = None
    worker: WorkerRecord = Field(default_factory=WorkerRecord)
    execution_evidence: RunExecutionEvidence
    detail_objects: dict[str, DetailObjectRef] = Field(default_factory=dict)
    source_analysis: SourceAnalysisRecord | None = None
    frozen_specification_id: UUID | None = None
    frozen_sign_off_id: UUID | None = None
    pilot: bool = False
    collection_summary: dict[str, Any] = Field(default_factory=dict)
    collection_diagnostics: tuple[dict[str, Any], ...] = ()
    mapping_versions: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    pre_start_checks: tuple[CheckResult, ...] = ()
    exclusion_flags: tuple[ExclusionFlag, ...] = ()
    reproduction_metadata: ReproductionMetadata | None = None
    eligibility_snapshot_at_finalization: EligibilitySnapshot


class RefusedRunRecord(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request: RunRequest
    refused_at: UtcInstant
    configuration: ConfigurationVersionReference | None
    failed_checks: tuple[CheckResult, ...]
    blocked_checks: tuple[CheckResult, ...]
    valid_experimental_condition: ExperimentalCondition | None
    no_verification_process_started: Literal[True] = True

    @model_validator(mode="after")
    def require_failure(self) -> Self:
        if not self.failed_checks:
            raise ValueError("a refused Run requires at least one failed check")
        return self
