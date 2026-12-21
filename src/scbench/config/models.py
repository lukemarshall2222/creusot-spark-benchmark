"""Versioned Experiment Configuration schema models.

The authoring model is deliberately explicit: unknown fields are forbidden by
``StrictModel`` and every policy choice that is still subject to approval is
wrapped in :class:`Approvable`.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Any, Generic, Literal, Self, TypeVar

from pydantic import Field, RootModel, field_validator, model_validator

from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    Hash,
    MutationKind,
    PropertyLevel,
    StrictModel,
    Tool,
    VersionedRuleRef,
)

CONFIGURATION_SCHEMA_VERSION = "experiment-configuration-schema-v1"
CONFIGURATION_HASH_DOMAIN = "experiment-configuration-v1"
IEEE_754_SAFE_INTEGER = (1 << 53) - 1

T = TypeVar("T")


class ApprovalStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"


class Approvable(StrictModel, Generic[T]):
    """A policy value whose study-use approval is explicit."""

    status: ApprovalStatus
    value: T


class DecimalString(RootModel[str]):
    """A finite decimal represented as a JSON/YAML string, never a number."""

    @model_validator(mode="before")
    @classmethod
    def validate_decimal_string(cls, value: Any) -> str:
        if isinstance(value, dict) and set(value) == {"root"}:
            value = value["root"]
        if not isinstance(value, str):
            raise ValueError("decimal values must be written as strings")
        try:
            number = Decimal(value)
        except InvalidOperation as error:
            raise ValueError("value must be a decimal string") from error
        if not number.is_finite():
            raise ValueError("decimal string must be finite")
        if number.is_zero():
            return "0"
        normalized = format(number, "f")
        if "." in normalized:
            normalized = normalized.rstrip("0").rstrip(".")
        return normalized


class LargeIntegerString(RootModel[str]):
    """An integer outside the exact IEEE-754 range represented as a string."""

    @model_validator(mode="before")
    @classmethod
    def validate_large_integer_string(cls, value: Any) -> str:
        if isinstance(value, dict) and set(value) == {"root"}:
            value = value["root"]
        if not isinstance(value, str) or re.fullmatch(r"-?(0|[1-9][0-9]*)", value) is None:
            raise ValueError("large integer values must be written as decimal strings")
        integer = int(value)
        if abs(integer) <= IEEE_754_SAFE_INTEGER:
            raise ValueError("LargeIntegerString is reserved for integers outside the safe range")
        return str(integer)


_DURATION_PATTERN = re.compile(r"^(0|[1-9][0-9]*)(ms|s|m|h)$")
_DURATION_MULTIPLIERS = {"ms": 1, "s": 1_000, "m": 60_000, "h": 3_600_000}


class ConfigDurationMs(RootModel[int]):
    """An authoring duration normalized to non-negative integer milliseconds."""

    @model_validator(mode="before")
    @classmethod
    def normalize_duration(cls, value: Any) -> int:
        if isinstance(value, dict) and set(value) == {"root"}:
            value = value["root"]
        if isinstance(value, bool):
            raise ValueError("duration must be milliseconds or a duration string")
        if isinstance(value, int):
            if value < 0:
                raise ValueError("duration cannot be negative")
            return value
        if isinstance(value, str):
            match = _DURATION_PATTERN.fullmatch(value)
            if match is None:
                raise ValueError("duration must use ms, s, m, or h")
            return int(match.group(1)) * _DURATION_MULTIPLIERS[match.group(2)]
        raise ValueError("duration must be milliseconds or a duration string")


class ExplicitSetting(StrictModel, Generic[T]):
    """A setting is either explicit or explicitly not applicable."""

    state: Literal["value", "not_applicable"]
    value: T | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def validate_state(self) -> Self:
        if self.state == "value":
            if self.value is None:
                raise ValueError("value state requires a value")
            if self.reason is not None:
                raise ValueError("value state cannot carry a reason")
        else:
            if self.value is not None:
                raise ValueError("not_applicable state cannot carry a value")
            if not self.reason:
                raise ValueError("not_applicable state requires a reason")
        return self


class PlatformImage(StrictModel):
    platform: str = Field(pattern=r"^[a-z0-9_]+/[a-z0-9_]+(?:/[a-z0-9_]+)?$")
    manifest_digest: Hash
    index_digest: Hash | None = None


class ToolPin(StrictModel):
    tool_version: str = Field(min_length=1)
    compiler_version: str = Field(min_length=1)
    why3_version: str = Field(min_length=1)
    why3find_version: str | None = None
    adapter_id: str = Field(min_length=1)
    images: list[PlatformImage] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_tool_specific_fields(self) -> Self:
        platforms = [image.platform for image in self.images]
        if len(platforms) != len(set(platforms)):
            raise ValueError("each image platform may be declared only once")
        return self


class AdapterPin(StrictModel):
    tool: Tool
    tool_version: str = Field(min_length=1)
    adapter_version: str = Field(min_length=1)
    package_hash: Hash
    fixture_suite_hash: Hash


class HardwareClass(StrictModel):
    cpu_architecture: str = Field(min_length=1)
    cpu_model: str = Field(min_length=1)
    physical_cores: int = Field(ge=1)
    logical_cores: int = Field(ge=1)
    memory_bytes: int = Field(ge=1, le=IEEE_754_SAFE_INTEGER)
    kernel: str = Field(min_length=1)
    oci_runtime: str = Field(min_length=1)
    machine_type: Literal["bare-metal", "virtual-machine"]
    frequency_governor: str = Field(min_length=1)
    turbo_boost: Literal["enabled", "disabled"]
    smt: Literal["enabled", "disabled"]
    cpuset: frozenset[int] | None = None

    @model_validator(mode="after")
    def validate_core_counts(self) -> Self:
        if self.logical_cores < self.physical_cores:
            raise ValueError("logical_cores cannot be less than physical_cores")
        if self.cpuset is not None and any(cpu >= self.logical_cores for cpu in self.cpuset):
            raise ValueError("cpuset entries must be less than logical_cores")
        return self


class TimeLimit(StrictModel):
    duration: ConfigDurationMs
    measure: Literal["cpu", "wall-clock"]
    scope: Literal["solver-call", "proof-goal"]


class SolverResourceLimit(StrictModel):
    solver: str = Field(min_length=1)
    units: str = Field(min_length=1)
    value: int = Field(ge=0, le=IEEE_754_SAFE_INTEGER)


class ProverSettings(StrictModel):
    solvers: list[str] = Field(default_factory=list)
    per_goal_time_limit: ExplicitSetting[TimeLimit]
    resource_limits: list[SolverResourceLimit] = Field(default_factory=list)
    proof_strategy: ExplicitSetting[str]
    goal_splitting: ExplicitSetting[str]
    parallelism: ExplicitSetting[int]
    proof_affecting_switch_values: dict[str, str | int | bool] = Field(default_factory=dict)

    @field_validator("parallelism")
    @classmethod
    def validate_parallelism(cls, setting: ExplicitSetting[int]) -> ExplicitSetting[int]:
        if setting.state == "value" and (isinstance(setting.value, bool) or setting.value < 1):
            raise ValueError("parallelism must be at least one")
        return setting


class AlignmentValue(StrictModel):
    gnatprove: str = Field(min_length=1)
    creusot: str = Field(min_length=1)
    aligned: bool
    reason: str | None = None

    @model_validator(mode="after")
    def require_unaligned_reason(self) -> Self:
        if not self.aligned and not self.reason:
            raise ValueError("a non-aligned strategy setting requires a reason")
        if self.aligned and self.reason is not None:
            raise ValueError("an aligned strategy setting cannot carry a reason")
        return self


class ProverStrategyAlignment(StrictModel):
    proof_strategy: AlignmentValue
    goal_splitting: AlignmentValue
    parallelism: AlignmentValue


class TaskConditionSettings(StrictModel):
    tool: Tool
    condition: ExperimentalCondition
    settings: ProverSettings
    strategy_alignment: ProverStrategyAlignment | None = None
    run_wall_clock_budget: ConfigDurationMs


class TaskSettings(StrictModel):
    task_id: str = Field(min_length=1)
    entries: list[TaskConditionSettings] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_entries(self) -> Self:
        keys = [(entry.tool, entry.condition) for entry in self.entries]
        if len(keys) != len(set(keys)):
            raise ValueError("task settings may contain one entry per Tool and condition")
        return self


class ControlledStrategyMode(StrictModel):
    name: str = Field(min_length=1)
    adapter_id: str = Field(min_length=1)
    command_template: list[str] = Field(min_length=1)
    effective_limit_evidence: str = Field(min_length=1)
    fixture_hash: Hash


class DefaultSource(StrictModel):
    kind: Literal["documentation", "shipped-configuration", "tool-output"]
    reference: str = Field(min_length=1)
    version: str = Field(min_length=1)


class Why3findCalibrationPolicy(StrictModel):
    mode: Literal["disabled", "fixed-velocity", "pinned-calibration"]
    velocity: DecimalString | None = None
    calibration_hash: Hash | None = None


class BundledSolver(StrictModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    source: DefaultSource


class OutOfBoxDefaults(StrictModel):
    tool: Tool
    settings: ProverSettings
    component_sources: dict[str, DefaultSource]
    bundled_solvers: list[BundledSolver] = Field(default_factory=list)
    calibration_policy: Why3findCalibrationPolicy | None = None


class ConditionConfiguration(StrictModel):
    controlled_enabled: bool = True
    out_of_box_enabled: bool = True
    prohibit_cross_condition_pooling: Literal[True] = True


class RuntimeClosureEntry(StrictModel):
    path: str = Field(min_length=1)
    content_hash: Hash


class SolverIdentity(StrictModel):
    name: str = Field(min_length=1)
    reported_version: str = Field(min_length=1)
    executable_hash: Hash
    runtime_closure_hash: Hash
    runtime_closure: list[RuntimeClosureEntry] = Field(default_factory=list)
    version_probe: list[str] = Field(min_length=1)
    version_probe_timeout: ConfigDurationMs


class LauncherPolicy(StrictModel):
    allow_launchers: bool
    require_complete_interpreter_chain: bool = True
    allowed_launcher_hashes: frozenset[str] = Field(default_factory=frozenset)


class SolverDriverReference(StrictModel):
    tool: Tool
    tool_version: str = Field(min_length=1)
    solver: str = Field(min_length=1)
    driver_name: str = Field(min_length=1)
    bundle_hash: Hash


class SolverConfiguration(StrictModel):
    shared_solver_set: Approvable[list[SolverIdentity]]
    launcher_policy: Approvable[LauncherPolicy]
    drivers: list[SolverDriverReference] = Field(default_factory=list)


class ProofAffectingSwitch(StrictModel):
    name: str = Field(min_length=1)
    default: str | int | bool
    read_locations: frozenset[str] = Field(min_length=1)
    precedence: int = Field(ge=0)


class ProofCacheLocation(StrictModel):
    id: str = Field(min_length=1)
    tool: Tool
    path: str = Field(min_length=1)
    proof_state_class: Literal[
        "external-cache",
        "solution-session",
        "solution-certificate",
        "manifest",
        "interactive-proof",
        "source",
    ]
    writable_during_run: bool


class ProofCertificateMode(StrictModel):
    creusot_mode: Literal["why3find-update", "why3find-force"]
    gnatprove_session_hints: Literal["allow", "ignore"]
    gnatprove_manifest_hints: Literal["allow", "ignore"]


class ProofPolicyConfiguration(StrictModel):
    affecting_switches: dict[Tool, list[ProofAffectingSwitch]] = Field(default_factory=dict)
    cache_locations: list[ProofCacheLocation] = Field(default_factory=list)
    certificate_mode: Approvable[ProofCertificateMode]


class CompilerSettings(StrictModel):
    compiler: str = Field(min_length=1)
    compiler_version: str = Field(min_length=1)
    flags: list[str] = Field(default_factory=list)
    optimization_level: str | None = None


class OutputComparisonRule(StrictModel):
    kind: Literal["exact-json", "exact-text", "binary", "numeric-tolerance"]
    absolute_tolerance: DecimalString | None = None
    relative_tolerance: DecimalString | None = None


class TestConfiguration(StrictModel):
    tool: Tool
    build: CompilerSettings
    runtime_checks_enabled: bool
    per_vector_time_limit: ConfigDurationMs
    output_comparison: OutputComparisonRule
    error_comparison_rule: str = Field(min_length=1)


class ArtifactDefinition(StrictModel):
    kind: str = Field(min_length=1)
    path_pattern: str = Field(min_length=1)
    required: bool = True


class ExpectedArtifactList(StrictModel):
    tool: Tool
    tool_version: str = Field(min_length=1)
    artifacts: list[ArtifactDefinition] = Field(default_factory=list)


class ExecutionConfiguration(StrictModel):
    test_configurations: list[TestConfiguration] = Field(default_factory=list)
    normal_completion_exit_statuses: dict[Tool, frozenset[int]] = Field(default_factory=dict)
    expected_artifact_lists: list[ExpectedArtifactList] = Field(default_factory=list)


class VendoredCrate(StrictModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    content_hash: Hash


class AdaProjectRestrictions(StrictModel):
    allow_external_commands: bool = False
    allowed_imported_projects: frozenset[str] = Field(default_factory=frozenset)
    allowed_tool_packages: frozenset[str] = Field(default_factory=frozenset)


class BuildCodePolicy(StrictModel):
    crate_allowlist: frozenset[str] = Field(default_factory=frozenset)
    vendored_crates: list[VendoredCrate] = Field(default_factory=list)
    procedural_macro_allowlist: frozenset[str] = Field(default_factory=frozenset)
    allow_build_rs: bool = False
    require_hashed_cargo_lock: bool = True
    ada: AdaProjectRestrictions = Field(default_factory=AdaProjectRestrictions)


class TracerPolicy(StrictModel):
    tracer: str = Field(min_length=1)
    approved_privileges: frozenset[str] = Field(default_factory=frozenset)
    executable_hash: Hash
    captures_exec_exit: bool = True


class VersionedVocabulary(StrictModel):
    version: str = Field(min_length=1)
    values: frozenset[str] = Field(default_factory=frozenset)


class VocabularyConfiguration(StrictModel):
    feature_tags: VersionedVocabulary = Field(default_factory=lambda: VersionedVocabulary(version="1"))
    expected_errors: VersionedVocabulary = Field(default_factory=lambda: VersionedVocabulary(version="1"))
    expressibility_rationales: VersionedVocabulary = Field(default_factory=lambda: VersionedVocabulary(version="1"))


class RuleConfiguration(StrictModel):
    goal_outcome_mappings: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    goal_category_mappings: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    goal_counting_stage: Literal["pre-split", "post-split"] = "pre-split"
    classification_rules: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    escape_hatch_catalogs: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    encoding_counting_rules: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    interactive_proof_rules: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    borrow_attribution_rules: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    aorte_goal_sets: dict[Tool, frozenset[GoalCategory]] = Field(default_factory=dict)
    specification_extraction_rules: dict[str, VersionedRuleRef] = Field(default_factory=dict)
    goal_matching_rules: VersionedRuleRef | None = None


class ExperienceScale(StrictModel):
    rule: VersionedRuleRef
    minimum: int
    maximum: int

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        if self.maximum < self.minimum:
            raise ValueError("experience scale maximum cannot be below minimum")
        return self


class CounterbalancingDesign(StrictModel):
    kind: Literal["latin-square", "balanced-latin-square", "custom"]
    novice_participants_per_position: int = Field(ge=1)
    design_ref: VersionedRuleRef


class EffortClockSettings(StrictModel):
    start_event: Literal["task-start", "first-verifier-invocation"]
    end_event: Literal["milestone-commit-time", "milestone-run-end"]
    count_refused_requests: bool = False
    time_counting_rule: VersionedRuleRef


class ParticipantSettings(StrictModel):
    participant_count: Approvable[int]
    experience_scale: ExperienceScale
    required_metadata: Approvable[frozenset[str]]
    counterbalancing: Approvable[CounterbalancingDesign]
    training_hour_tolerance: Approvable[DecimalString]
    effort_clock: Approvable[EffortClockSettings]
    pilot_participant_ids: frozenset[str] = Field(default_factory=frozenset)
    pilot_run_ids: frozenset[str] = Field(default_factory=frozenset)

    @field_validator("participant_count")
    @classmethod
    def positive_participant_count(cls, value: Approvable[int]) -> Approvable[int]:
        if isinstance(value.value, bool) or value.value < 1:
            raise ValueError("participant_count must be at least one")
        return value


class AlternativeSolver(StrictModel):
    solver: str = Field(min_length=1)
    version: str = Field(min_length=1)
    identity: SolverIdentity


class ControlReplayPolicy(StrictModel):
    required: bool
    exclude_control_from_mutation_counts: bool
    failed_control_action: Literal["exclude-not-comparable", "refuse-mutations"]


class MutationSettings(StrictModel):
    mutations_per_kind: Approvable[dict[MutationKind, int]]
    solver_accepts_random_seed: dict[str, bool] = Field(default_factory=dict)
    alternative_solvers: list[AlternativeSolver] = Field(default_factory=list)
    generator_versions: dict[MutationKind, str] = Field(default_factory=dict)
    control_replay: Approvable[ControlReplayPolicy]

    @field_validator("mutations_per_kind")
    @classmethod
    def nonnegative_mutation_counts(
        cls, value: Approvable[dict[MutationKind, int]]
    ) -> Approvable[dict[MutationKind, int]]:
        if any(isinstance(count, bool) or count < 0 for count in value.value.values()):
            raise ValueError("mutation counts cannot be negative")
        return value


class MaintenanceSettings(StrictModel):
    repair_time_budget: Approvable[ConfigDurationMs]
    source_tracks: Approvable[frozenset[int]]
    patch_authorship_policy: Approvable[str]
    stop_after_unrepaired: Approvable[bool]
    series_condition_policy: Approvable[str]


class PerformanceVariantSettings(StrictModel):
    variant: Literal[
        "spark-checks-enabled",
        "spark-checks-suppressed",
        "creusot-release",
        "unverified-baseline",
    ]
    build: CompilerSettings


class PerformanceQualification(StrictModel):
    condition: ExperimentalCondition
    property_level: PropertyLevel


class PerformanceSettings(StrictModel):
    measured_repetitions: int = Field(ge=1)
    warmup_repetitions: int = Field(ge=0)
    per_repetition_time_limit: ConfigDurationMs
    noise_threshold: DecimalString
    runtime_measure: Literal["elapsed-wall-clock"] = "elapsed-wall-clock"
    unit: Literal["milliseconds", "microseconds", "nanoseconds"]
    quartile_method: str = Field(min_length=1)
    variants: list[PerformanceVariantSettings] = Field(default_factory=list)
    qualifying_run: Approvable[PerformanceQualification]
    require_exclusive_host: Approvable[bool]

    @model_validator(mode="after")
    def validate_performance_settings(self) -> Self:
        variants = [item.variant for item in self.variants]
        if len(variants) != len(set(variants)):
            raise ValueError("each Performance_Variant may have one compiler setting")
        if Decimal(self.noise_threshold.root) < 0:
            raise ValueError("performance noise threshold cannot be negative")
        return self


class StatisticsSettings(StrictModel):
    verification_repetitions: Approvable[int]
    confidence_level: DecimalString
    correction_method: str = Field(min_length=1)
    headline_unit_rule: Approvable[str]
    split_mixed_configuration_versions: bool = True


class ExportSchemaReference(StrictModel):
    record_type: str = Field(min_length=1)
    format: Literal["CSV", "JSON"]
    schema_ref: VersionedRuleRef = Field(alias="schema", serialization_alias="schema")


class ExportSettings(StrictModel):
    schemas: list[ExportSchemaReference] = Field(default_factory=list)
    unavailable_marker: str = Field(min_length=1)
    not_applicable_marker: str = Field(min_length=1)
    deidentification_policy: Approvable[VersionedRuleRef]


class Tolerance(StrictModel):
    absolute: DecimalString
    relative: DecimalString


class ReproductionSettings(StrictModel):
    timing_tolerance: Tolerance
    goal_count_tolerance: Tolerance
    solver_time_tolerance: Tolerance
    allow_hardware_class_difference: Approvable[bool]


class MacArchitecture(StrEnum):
    ARM64 = "arm64"
    X86_64 = "x86_64"


class MacOSSupportPair(StrictModel):
    """One explicitly approved Controller Host release/architecture pair."""

    macos_release: str = Field(min_length=1)
    architecture: MacArchitecture


class UnicodeNormalizationForm(StrEnum):
    NFC = "NFC"
    NFD = "NFD"
    NFKC = "NFKC"
    NFKD = "NFKD"


class PathPortabilityRules(StrictModel):
    """Versioned, host-independent rules used only to compare path names."""

    rule_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    unicode_normalization: UnicodeNormalizationForm
    case_folding: Literal["unicode-default"] = "unicode-default"
    linux_incompatible_names: frozenset[str] = Field(default_factory=frozenset)
    maximum_segment_utf8_bytes: int = Field(default=255, ge=1)
    executable_designation: Literal["boolean"] = "boolean"


class ControllerDependency(StrictModel):
    dependency_id: str = Field(min_length=1)
    executable: str = Field(min_length=1)
    version_arguments: tuple[str, ...] = ("--version",)
    supported_version_pattern: str = Field(min_length=1)
    required_for_operations: frozenset[str] = Field(min_length=1)

    @field_validator("supported_version_pattern")
    @classmethod
    def valid_version_pattern(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError("supported_version_pattern must be a valid regular expression") from error
        return value


class ServiceType(StrEnum):
    RESULTS_STORE = "results-store"
    RAW_ARTIFACT_ARCHIVE = "raw-artifact-archive"
    EXECUTION_WORKER = "execution-worker"


class EndpointLocationKind(StrEnum):
    MACOS = "macos"
    LOCAL_LINUX_SERVICE = "local_linux_service"
    REMOTE = "remote"


class CredentialRotationReference(StrictModel):
    """An opaque reference to credential management, never credential material."""

    reference_id: str = Field(min_length=1)
    rotation_policy_ref: str | None = Field(default=None, min_length=1)


class ServiceEndpointDescriptor(StrictModel):
    """A secret-free service identity shared by all endpoint implementations."""

    endpoint_id: str = Field(min_length=1)
    service_type: ServiceType
    location_kind: EndpointLocationKind
    transport: str = Field(min_length=1)
    endpoint_identity: str = Field(min_length=1)
    authenticated_peer_identity: str = Field(min_length=1)
    credential_reference: CredentialRotationReference | None = None


class LocalWorkerProviderDeclaration(StrictModel):
    provider_id: str = Field(min_length=1)
    provider_version: str = Field(min_length=1)
    supported_controller_pairs: tuple[MacOSSupportPair, ...] = Field(min_length=1)


class TimingHardwareClassApproval(StrictModel):
    """Question 109 approval for one exact virtualized Hardware_Class."""

    hardware_class_id: str = Field(min_length=1)
    equivalent_worker_identities: frozenset[str] = Field(default_factory=frozenset)


class EmulatedPlatformPair(StrictModel):
    """Question 111 approval for functional instruction-set emulation."""

    controller_architecture: MacArchitecture
    worker_architecture: Literal["arm64", "x86_64"]
    image_architecture: Literal["arm64", "amd64"]
    emulation_mode: str = Field(min_length=1)


class LocalWorkerPlatformPolicy(StrictModel):
    native_image_platforms: frozenset[str] = Field(default_factory=frozenset)
    emulated_platform_pairs: tuple[EmulatedPlatformPair, ...] = ()

    @model_validator(mode="after")
    def unique_emulated_pairs(self) -> Self:
        keys = [
            (item.controller_architecture, item.worker_architecture, item.image_architecture)
            for item in self.emulated_platform_pairs
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("emulated platform pairs must be unique")
        return self


class DefaultDataServices(StrictModel):
    results_store_endpoint_id: str = Field(min_length=1)
    raw_artifact_archive_endpoint_id: str = Field(min_length=1)


class EvidenceTrustMode(StrEnum):
    SIGNATURE = "signature"
    CONTENT_HASH_ROOT = "content-hash-root"


class RequestReplayMode(StrEnum):
    SEQUENCE = "sequence"
    NONCE = "nonce"


class WorkerTrustPolicy(StrictModel):
    """Question 110 policy. Values are references and identities, never secrets."""

    approved_protocol_versions: frozenset[str] = Field(min_length=1)
    authorized_worker_identities: frozenset[str] = Field(min_length=1)
    authorized_controller_identities: frozenset[str] = Field(min_length=1)
    certificate_issuer_references: frozenset[str] = Field(min_length=1)
    certificate_rotation_reference: CredentialRotationReference
    revocation_policy_reference: str = Field(min_length=1)
    evidence_trust_mode: EvidenceTrustMode
    replay_mode: RequestReplayMode
    allow_authenticated_unix_socket: bool = False
    unix_uid_identities: dict[str, str] = Field(default_factory=dict)

    @field_validator("unix_uid_identities")
    @classmethod
    def valid_unix_uids(cls, value: dict[str, str]) -> dict[str, str]:
        for uid, identity in value.items():
            if not uid.isdecimal() or not identity.strip():
                raise ValueError("Unix peer identities require decimal UIDs and nonempty identities")
        return value


class WorkerDiagnosticDescriptor(StrictModel):
    """Transport-neutral worker expectations used by Controller diagnostics.

    Task 32 supplies the authenticated transport.  Task 31 only declares the
    compatibility facts a diagnostic probe must return.
    """

    worker_id: str = Field(min_length=1)
    endpoint_id: str = Field(min_length=1)
    authenticated_peer_identity: str = Field(min_length=1)
    supported_protocol_versions: frozenset[str] = Field(min_length=1)
    linux_architecture: Literal["arm64", "x86_64"]
    required_image_platforms: frozenset[str] = Field(default_factory=frozenset)
    required_capabilities: frozenset[str] = Field(default_factory=frozenset)


class ControllerConfiguration(StrictModel):
    macos_support_pairs: Approvable[list[MacOSSupportPair]]
    path_portability: PathPortabilityRules
    dependencies: tuple[ControllerDependency, ...] = ()
    service_endpoints: tuple[ServiceEndpointDescriptor, ...] = ()
    workers: tuple[WorkerDiagnosticDescriptor, ...] = ()
    worker_trust_policy: Approvable[WorkerTrustPolicy]
    local_worker_providers: Approvable[list[LocalWorkerProviderDeclaration]]
    virtualized_timing_hardware_classes: Approvable[list[TimingHardwareClassApproval]] = Field(
        default_factory=lambda: Approvable(status=ApprovalStatus.PROPOSED, value=[])
    )
    local_worker_platforms: Approvable[LocalWorkerPlatformPolicy] = Field(
        default_factory=lambda: Approvable(
            status=ApprovalStatus.PROPOSED,
            value=LocalWorkerPlatformPolicy(),
        )
    )
    default_data_services: Approvable[DefaultDataServices]

    @model_validator(mode="after")
    def validate_controller_references(self) -> Self:
        pairs = [
            (pair.macos_release, pair.architecture)
            for pair in self.macos_support_pairs.value
        ]
        if len(pairs) != len(set(pairs)):
            raise ValueError("macOS support pairs must be unique")
        dependency_ids = [item.dependency_id for item in self.dependencies]
        if len(dependency_ids) != len(set(dependency_ids)):
            raise ValueError("Controller dependency IDs must be unique")
        endpoint_ids = [item.endpoint_id for item in self.service_endpoints]
        if len(endpoint_ids) != len(set(endpoint_ids)):
            raise ValueError("service endpoint IDs must be unique")
        endpoint_set = set(endpoint_ids)
        defaults = self.default_data_services.value
        expected = {
            defaults.results_store_endpoint_id: ServiceType.RESULTS_STORE,
            defaults.raw_artifact_archive_endpoint_id: ServiceType.RAW_ARTIFACT_ARCHIVE,
        }
        by_id = {item.endpoint_id: item for item in self.service_endpoints}
        for endpoint_id, service_type in expected.items():
            if endpoint_id not in endpoint_set:
                raise ValueError(f"default data service references unknown endpoint {endpoint_id!r}")
            if by_id[endpoint_id].service_type != service_type:
                raise ValueError(
                    f"default endpoint {endpoint_id!r} is not a {service_type.value}"
                )
        worker_ids = [item.worker_id for item in self.workers]
        if len(worker_ids) != len(set(worker_ids)):
            raise ValueError("worker diagnostic IDs must be unique")
        for worker in self.workers:
            endpoint = by_id.get(worker.endpoint_id)
            if endpoint is None or endpoint.service_type != ServiceType.EXECUTION_WORKER:
                raise ValueError(
                    f"worker {worker.worker_id!r} requires an execution-worker endpoint"
                )
        return self


class ExperimentConfiguration(StrictModel):
    """The complete versioned Experiment Configuration authoring model."""

    schema_version: Literal[CONFIGURATION_SCHEMA_VERSION] = CONFIGURATION_SCHEMA_VERSION
    configuration_version: str = Field(min_length=1)
    controller: ControllerConfiguration
    tools: dict[Tool, ToolPin] = Field(default_factory=dict)
    adapters: dict[str, AdapterPin] = Field(default_factory=dict)
    hardware_classes: dict[str, HardwareClass] = Field(default_factory=dict)
    task_settings: dict[str, TaskSettings] = Field(default_factory=dict)
    controlled_strategy_modes: Approvable[dict[Tool, list[ControlledStrategyMode]]]
    conditions: ConditionConfiguration = Field(default_factory=ConditionConfiguration)
    out_of_box_defaults: dict[Tool, OutOfBoxDefaults] = Field(default_factory=dict)
    solvers: SolverConfiguration
    proof_policies: ProofPolicyConfiguration
    execution: ExecutionConfiguration = Field(default_factory=ExecutionConfiguration)
    build_code_policy: BuildCodePolicy = Field(default_factory=BuildCodePolicy)
    tracer_policy: TracerPolicy
    vocabularies: VocabularyConfiguration = Field(default_factory=VocabularyConfiguration)
    rules: RuleConfiguration = Field(default_factory=RuleConfiguration)
    participants: ParticipantSettings
    mutations: MutationSettings
    maintenance: MaintenanceSettings
    performance: PerformanceSettings
    statistics: StatisticsSettings
    exports: ExportSettings
    reproduction: ReproductionSettings

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        for tool, pin in self.tools.items():
            adapter = self.adapters.get(pin.adapter_id)
            if adapter is not None and (adapter.tool != tool or adapter.tool_version != pin.tool_version):
                raise ValueError(f"adapter {pin.adapter_id!r} does not match {tool.value} pin")
        for task_id, settings in self.task_settings.items():
            if settings.task_id != task_id:
                raise ValueError(f"task_settings key {task_id!r} must equal its task_id")
        approvals = self.controller.virtualized_timing_hardware_classes.value
        approval_ids = [item.hardware_class_id for item in approvals]
        if len(approval_ids) != len(set(approval_ids)):
            raise ValueError("virtualized timing Hardware_Class approvals must be unique")
        for approval in approvals:
            hardware = self.hardware_classes.get(approval.hardware_class_id)
            if hardware is None:
                raise ValueError(
                    f"virtualized timing approval references unknown Hardware_Class "
                    f"{approval.hardware_class_id!r}"
                )
            if hardware.machine_type != "virtual-machine":
                raise ValueError("virtualized timing approval requires a virtual-machine Hardware_Class")
        return self


def experiment_configuration_json_schema() -> dict[str, Any]:
    """Return the generated JSON Schema for the current configuration version."""

    return ExperimentConfiguration.model_json_schema(
        mode="validation",
        ref_template="#/$defs/{model}",
    )


def write_experiment_configuration_json_schema(path: str | Path) -> None:
    """Write the generated schema in stable, reviewable JSON form."""

    import json

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(experiment_configuration_json_schema(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
