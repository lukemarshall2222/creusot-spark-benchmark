"""Versioned tool-adapter protocol and manifest schema."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, Self, runtime_checkable

from pydantic import Field, field_validator, model_validator

from scbench.adapters.evidence import (
    ConstructSpan,
    EscapeHatchCandidate,
    ExtractedSpecification,
    NormalizedRun,
    ProofAssistantScript,
    ResolvedSolver,
    RuntimeClosure,
    TransformationEvidence,
)
from scbench.core import (
    ExperimentalCondition,
    Hash,
    LineClass,
    MutationKind,
    SourceLocation,
    StrictModel,
    Tool,
    VersionedRuleRef,
)

ADAPTER_MANIFEST_SCHEMA_VERSION = "adapter-manifest-v1"


class Capability(StrEnum):
    CONTROLLED_STRATEGY = "controlled-strategy"
    EFFECTIVE_LIMITS = "effective-limits"
    STAGE_SEPARATION = "stage-separation"
    TOOL_NATIVE_SWEEP = "tool-native-sweep"
    DIRECT_EXECUTION_EQUIVALENCE = "direct-execution-equivalence"
    RUNTIME_CLOSURE = "runtime-closure"
    NAME_RESOLVED_SPECIFICATION = "name-resolved-specification-extraction"
    TOOL_REPORTED_JUSTIFICATIONS = "tool-reported-justifications"
    SPARK_PARSEABILITY = "spark-parseability"
    TRACER_SUPPORT = "tracer-support"
    TRACER_OVERHEAD = "tracer-overhead"


class ControlledStrategyModeKind(StrEnum):
    GNATPROVE_EXPLICIT = "gnatprove-explicit"
    CONSTRAINED_WHY3FIND = "constrained-why3find"
    HARNESS_DRIVEN_WHY3 = "harness-driven-why3"


class CommandTemplate(StrictModel):
    template_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str] = Field(default_factory=dict)
    working_directory: str = "."

    @field_validator("argv")
    @classmethod
    def reject_empty_arguments(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not argument for argument in value):
            raise ValueError("command template arguments cannot be empty")
        return value


class ProbeTemplate(StrictModel):
    probe_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)
    timeout_ms: int = Field(gt=0)
    result_parser: VersionedRuleRef


class ManifestArtifactDefinition(StrictModel):
    logical_kind: str = Field(min_length=1)
    path_pattern: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    required: bool = True
    producer_stage: str = Field(min_length=1)


class ProofAffectingSwitchSource(StrictModel):
    switch_name: str = Field(min_length=1)
    source_kind: LiteralSourceKind
    location: str = Field(min_length=1)
    precedence: int = Field(ge=0)


# Kept as a named alias so generated schemas show the closed vocabulary.
from typing import Literal
LiteralSourceKind = Literal["command-line", "project-file", "proof-configuration", "environment"]


class ManifestStateLocation(StrictModel):
    location_id: str = Field(min_length=1)
    path_template: str = Field(min_length=1)
    kind: Literal[
        "proof-cache",
        "solution-session",
        "solution-certificate",
        "manifest",
        "interactive-proof",
        "source",
    ]
    writable_during_run: bool


class StageDefinition(StrictModel):
    stage_id: str = Field(min_length=1)
    command_template_id: str = Field(min_length=1)
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    isolated_process_namespace: bool = True


class SourceFileScope(StrictModel):
    include_patterns: tuple[str, ...] = Field(min_length=1)
    exclude_patterns: tuple[str, ...] = ()
    include_project_and_build_files_for_escape_hatches: bool = True


class SolverRuntimeCapability(StrictModel):
    executable_hash: Hash
    closure_hash: Hash
    launch_form: Literal["native", "script", "runtime-hosted"]


class CapabilityReport(StrictModel):
    """Capabilities proven by fixtures for one exact Tool version."""

    controlled_strategy_modes: frozenset[ControlledStrategyModeKind] = Field(default_factory=frozenset)
    effective_limits: bool = False
    stage_separation: bool
    tool_native_sweep: bool
    direct_execution_equivalence: bool
    runtime_closure: bool = False
    name_resolved_specification_extraction: bool
    tool_reported_justifications: bool
    spark_parseability: bool | None = None
    tracer_support: bool
    tracer_overhead: bool = False
    solver_launch_forms: dict[str, Literal["native", "script", "runtime-hosted"]] = Field(
        default_factory=dict
    )
    solver_runtime_identities: dict[str, SolverRuntimeCapability] = Field(default_factory=dict)
    tracer_overhead_ns: int | None = Field(default=None, ge=0)
    tracer_overhead_resolution_ns: int | None = Field(default=None, ge=0)
    tracer_overhead_source: Literal["system-measured"] | None = None
    tracer_overhead_clock_type: Literal["wall-clock"] | None = None
    fixture_evidence: dict[Capability, Hash] = Field(default_factory=dict)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_probe_details(self) -> Self:
        if self.runtime_closure and not self.solver_launch_forms:
            raise ValueError("runtime-closure capability requires each Solver launch form")
        if self.runtime_closure and set(self.solver_runtime_identities) != set(self.solver_launch_forms):
            raise ValueError("runtime-closure capability requires identities for every Solver")
        if self.tracer_overhead and (
            self.tracer_overhead_ns is None
            or self.tracer_overhead_resolution_ns is None
            or self.tracer_overhead_source is None
            or self.tracer_overhead_clock_type is None
        ):
            raise ValueError("tracer-overhead capability requires value, resolution, source, and clock type")
        if not self.tracer_overhead and any(
            value is not None
            for value in (
                self.tracer_overhead_ns,
                self.tracer_overhead_resolution_ns,
                self.tracer_overhead_source,
                self.tracer_overhead_clock_type,
            )
        ):
            raise ValueError("tracer overhead cannot be recorded when its fixture did not pass")
        return self

    def available(self) -> frozenset[Capability]:
        values: set[Capability] = set()
        if self.controlled_strategy_modes:
            values.add(Capability.CONTROLLED_STRATEGY)
        if self.effective_limits:
            values.add(Capability.EFFECTIVE_LIMITS)
        if self.stage_separation:
            values.add(Capability.STAGE_SEPARATION)
        if self.tool_native_sweep:
            values.add(Capability.TOOL_NATIVE_SWEEP)
        if self.direct_execution_equivalence:
            values.add(Capability.DIRECT_EXECUTION_EQUIVALENCE)
        if self.runtime_closure:
            values.add(Capability.RUNTIME_CLOSURE)
        if self.name_resolved_specification_extraction:
            values.add(Capability.NAME_RESOLVED_SPECIFICATION)
        if self.tool_reported_justifications:
            values.add(Capability.TOOL_REPORTED_JUSTIFICATIONS)
        if self.spark_parseability:
            values.add(Capability.SPARK_PARSEABILITY)
        if self.tracer_support:
            values.add(Capability.TRACER_SUPPORT)
        if self.tracer_overhead:
            values.add(Capability.TRACER_OVERHEAD)
        return frozenset(values)

    def missing(self, required: Sequence[Capability]) -> tuple[Capability, ...]:
        available = self.available()
        return tuple(sorted(set(required) - available, key=str))


class AdapterManifest(StrictModel):
    schema_version: Literal[ADAPTER_MANIFEST_SCHEMA_VERSION] = ADAPTER_MANIFEST_SCHEMA_VERSION
    adapter_id: str = Field(min_length=1)
    adapter_version: str = Field(min_length=1)
    tool: Tool
    tool_version: str = Field(min_length=1)
    package_hash: Hash
    command_templates: tuple[CommandTemplate, ...] = Field(min_length=1)
    probe_templates: tuple[ProbeTemplate, ...] = Field(min_length=1)
    artifact_definitions: tuple[ManifestArtifactDefinition, ...] = Field(min_length=1)
    normal_exit_statuses: frozenset[int] = Field(min_length=1)
    proof_affecting_switch_sources: tuple[ProofAffectingSwitchSource, ...]
    state_locations: tuple[ManifestStateLocation, ...]
    parser_rule_refs: dict[str, VersionedRuleRef] = Field(min_length=1)
    source_analysis_rule_definitions: dict[str, dict[str, dict[str, Any]]] = Field(
        default_factory=dict
    )
    source_file_scope: SourceFileScope
    stage_layout: tuple[StageDefinition, ...] = Field(min_length=1)
    capabilities: CapabilityReport
    fixture_suite_hash: Hash

    @model_validator(mode="after")
    def validate_internal_references(self) -> Self:
        command_ids = [template.template_id for template in self.command_templates]
        if len(command_ids) != len(set(command_ids)):
            raise ValueError("command template IDs must be unique")
        probe_ids = [template.probe_id for template in self.probe_templates]
        if len(probe_ids) != len(set(probe_ids)):
            raise ValueError("probe template IDs must be unique")
        stage_ids = [stage.stage_id for stage in self.stage_layout]
        if len(stage_ids) != len(set(stage_ids)):
            raise ValueError("stage IDs must be unique")
        unknown = {stage.command_template_id for stage in self.stage_layout} - set(command_ids)
        if unknown:
            raise ValueError(f"stage layout references unknown command templates: {sorted(unknown)}")
        precedence_keys = [
            (source.switch_name, source.precedence)
            for source in self.proof_affecting_switch_sources
        ]
        if len(precedence_keys) != len(set(precedence_keys)):
            raise ValueError("switch source precedence must be unambiguous")
        return self


class ProcessStagePlan(StrictModel):
    stage_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str] = Field(default_factory=dict)
    read_only_inputs: tuple[str, ...] = ()
    writable_outputs: tuple[str, ...] = ()


class ProcessPlan(StrictModel):
    plan_id: str = Field(min_length=1)
    stages: tuple[ProcessStagePlan, ...] = Field(min_length=1)
    expected_artifact_kinds: tuple[str, ...]


class ControlledStrategyPlan(ProcessPlan):
    mode: ControlledStrategyModeKind
    transformations_enabled: bool
    splitting_enabled: bool
    capability_fixture_hash: Hash


class DiscoveredArtifact(StrictModel):
    logical_kind: str = Field(min_length=1)
    path: str = Field(min_length=1)
    content_hash: Hash
    byte_size: int = Field(ge=0)


class EnvironmentProbe(StrictModel):
    image_manifest_digest: Hash
    component_versions: dict[str, str]
    host_attributes: dict[str, str | int | bool]
    evidence: tuple[str, ...] = Field(min_length=1)


class InspectedProofSetting(StrictModel):
    """One proof-affecting value read from a configured Solution location."""

    name: str = Field(min_length=1)
    value: str | int | bool
    location: SourceLocation


class InspectedDependency(StrictModel):
    """A dependency resolved by the adapter's package/project inspection."""

    name: str = Field(min_length=1)
    version: str | None = None
    location: SourceLocation
    inside_source_snapshot: bool = True
    procedural_macro: bool = False
    vendored_content_hash: Hash | None = None


class InspectedLockfile(StrictModel):
    location: SourceLocation
    content_hash: Hash
    expected_content_hash: Hash | None = None
    matches_vendored_snapshot: bool


class InspectedAdaImport(StrictModel):
    project: str = Field(min_length=1)
    location: SourceLocation
    pinned: bool


class SolutionInspection(StrictModel):
    """Typed pre-start evidence from the exact Solution commit.

    Locations are part of the protocol so policy checks never need to parse
    adapter-formatted diagnostic strings.
    """

    commit: str = Field(min_length=1)
    source_files: tuple[str, ...]
    proof_affecting_settings: tuple[InspectedProofSetting, ...] = ()
    build_scripts: tuple[SourceLocation, ...] = ()
    dependencies: tuple[InspectedDependency, ...] = ()
    lockfile: InspectedLockfile | None = None
    ada_external_commands: tuple[SourceLocation, ...] = ()
    ada_imports: tuple[InspectedAdaImport, ...] = ()


class LineClassificationResult(StrictModel):
    spans: tuple[ConstructSpan, ...]
    line_classes: dict[str, dict[int, LineClass]]


class InteractiveProofInventory(StrictModel):
    transformation_names: tuple[str, ...]
    proof_script_paths: tuple[str, ...]
    transformations: tuple[TransformationEvidence, ...] = ()
    scripts: tuple[ProofAssistantScript, ...] = ()


class ProofCachePlan(StrictModel):
    clear_locations: tuple[str, ...]
    preserve_solution_state: bool = True


class MutatedSource(StrictModel):
    files: dict[str, str]
    source_map: dict[str, str]
    generator_version: str = Field(min_length=1)


@runtime_checkable
class ToolAdapter(Protocol):
    """The complete adapter boundary from the current design."""

    manifest: AdapterManifest

    def capabilities(self, environment: Mapping[str, object]) -> CapabilityReport: ...

    def resolve_settings(
        self, task: object, condition: ExperimentalCondition, config: object
    ) -> object: ...

    def inspect_solution(self, commit: str | Path) -> SolutionInspection: ...

    def probe_environment(self, image: str) -> EnvironmentProbe: ...

    def probe_solvers(self, image: str, settings: object) -> Sequence[ResolvedSolver]: ...

    def resolve_runtime_closure(self, image: str, executable: str) -> RuntimeClosure: ...

    def plan_controlled_strategy(self, task: object, settings: object) -> ControlledStrategyPlan: ...

    def plan_verification(self, run_request: object, assigned_settings: object) -> ProcessPlan: ...

    def plan_solver_sweep(
        self, run_request: object, assigned_settings: object
    ) -> Sequence[ProcessPlan]: ...

    def plan_tests(self, task: object, solution: object) -> ProcessPlan: ...

    def plan_performance(self, task: object, variant: object) -> ProcessPlan: ...

    def discover_artifacts(self, staging_root: str | Path) -> Sequence[DiscoveredArtifact]: ...

    def normalize(self, raw_artifacts: Sequence[DiscoveredArtifact], mappings: object) -> NormalizedRun: ...

    def extract_specification(
        self, source_tree: str | Path | Mapping[str, str], extraction_rules: object
    ) -> ExtractedSpecification: ...

    def classify_lines(
        self, source_tree: str | Path | Mapping[str, str], classification_rules: object
    ) -> LineClassificationResult: ...

    def detect_escape_hatches(
        self, source_tree: str | Path | Mapping[str, str], catalog: object
    ) -> Sequence[EscapeHatchCandidate]: ...

    def detect_interactive_proof(
        self,
        source_tree: str | Path | Mapping[str, str],
        raw_artifacts: Sequence[DiscoveredArtifact],
        rules: object,
    ) -> InteractiveProofInventory: ...

    def proof_cache_plan(self, source_tree: str | Path, run_kind: object) -> ProofCachePlan: ...

    def generate_source_mutation(
        self, source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int
    ) -> MutatedSource: ...
