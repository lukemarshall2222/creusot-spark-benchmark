"""Tool-neutral normalized evidence emitted by versioned adapters.

The models preserve partial evidence.  A parser never has to invent a value:
``Unavailable`` distinguishes missing, malformed, and not-applicable values,
while every normalized record names both its raw artifacts and the versioned
parser or rule that produced it.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Generic, Literal, Self, TypeVar

from pydantic import Field, field_validator, model_validator

from scbench.core import (
    AttemptResult,
    CpuTimeMs,
    EvidenceRef,
    GoalCategory,
    GoalOutcome,
    Hash,
    InteractiveLabel,
    LineClass,
    ProofCacheState,
    RunStatus,
    SourceLocation,
    StrictModel,
    TaskOutcome,
    Tool,
    Unavailable,
    VersionedRuleRef,
    WallClockTimeMs,
)

NORMALIZED_EVIDENCE_SCHEMA_VERSION = "normalized-evidence-v1"
T = TypeVar("T")


class ProvenancedModel(StrictModel):
    """A normalized record tied to raw evidence and a producing rule."""

    artifact_refs: tuple[EvidenceRef, ...] = Field(min_length=1)
    producer: VersionedRuleRef


class EvidenceValue(ProvenancedModel, Generic[T]):
    """A scalar normalized value with its own provenance."""

    value: T


class LimitMeasure(StrEnum):
    CPU_TIME = "cpu-time"
    WALL_CLOCK = "wall-clock"
    STEPS = "steps"
    RESOURCE = "resource"
    MEMORY = "memory"


class LimitScope(StrEnum):
    SOLVER_CALL = "solver-call"
    PROOF_GOAL = "proof-goal"
    STRATEGY_ROUND = "strategy-round"


class DeclaredLimit(ProvenancedModel):
    value: Decimal = Field(ge=0)
    measure: LimitMeasure
    scope: LimitScope
    unit: str = Field(min_length=1)


class EffectiveLimit(ProvenancedModel):
    value: Decimal = Field(ge=0)
    measure: LimitMeasure
    scope: LimitScope
    unit: str = Field(min_length=1)
    evidence_source: str = Field(min_length=1)


class TimingSource(StrEnum):
    TOOL_REPORTED = "tool-reported"
    SOLVER_REPORTED = "solver-reported"
    SYSTEM_MEASURED = "system-measured"


class ClockType(StrEnum):
    CPU = "cpu"
    WALL_CLOCK = "wall-clock"


class TimingValue(ProvenancedModel):
    milliseconds: Unavailable[int]
    resolution_ms: int = Field(ge=0)
    source: TimingSource
    clock_type: ClockType
    covered_phases: tuple[str, ...] = Field(min_length=1)

    @field_validator("milliseconds")
    @classmethod
    def nonnegative_time(cls, value: Unavailable[int]) -> Unavailable[int]:
        if value.state == "value" and value.value is not None and value.value < 0:
            raise ValueError("time cannot be negative")
        return value


class ResourceValue(ProvenancedModel):
    value: Unavailable[int]
    measure: str = Field(min_length=1)
    unit: str = Field(min_length=1)

    @field_validator("value")
    @classmethod
    def nonnegative_resource(cls, value: Unavailable[int]) -> Unavailable[int]:
        if value.state == "value" and value.value is not None and value.value < 0:
            raise ValueError("resource values cannot be negative")
        return value


class RuntimeClosureEntry(ProvenancedModel):
    path: str = Field(min_length=1)
    content_hash: Hash
    role: Literal["executable", "launcher", "interpreter", "library", "runtime", "package-file"]


class RuntimeClosure(ProvenancedModel):
    entries: tuple[RuntimeClosureEntry, ...] = Field(min_length=1)
    closure_hash: Hash

    @model_validator(mode="after")
    def unique_paths(self) -> Self:
        paths = [entry.path for entry in self.entries]
        if len(paths) != len(set(paths)):
            raise ValueError("runtime closure paths must be unique")
        return self


class DriverIdentity(ProvenancedModel):
    name: str = Field(min_length=1)
    bundle_hash: Hash


class ResolvedSolver(ProvenancedModel):
    name: str = Field(min_length=1)
    reported_version: str = Field(min_length=1)
    executable_path: str = Field(min_length=1)
    executable_hash: Hash
    platform_image_manifest_digest: Hash
    runtime_closure: RuntimeClosure
    driver: Unavailable[DriverIdentity]
    version_probe_stdout: str
    version_probe_stderr: str


class SolverInputReference(ProvenancedModel):
    artifact: EvidenceRef
    language: str = Field(min_length=1)
    byte_size: int = Field(ge=0)
    content_hash: Hash


class ProcessResult(ProvenancedModel):
    exit_status: int | None = None
    signal: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def exactly_one_termination(self) -> Self:
        if (self.exit_status is None) == (self.signal is None):
            raise ValueError("process result requires exactly one of exit_status or signal")
        return self


class SolverAttempt(ProvenancedModel):
    attempt_id: str = Field(min_length=1)
    root_goal_id: str = Field(min_length=1)
    attempt_node_id: str = Field(min_length=1)
    solver: ResolvedSolver
    sequence: int = Field(ge=0)
    raw_result: str = Field(min_length=1)
    normalized_result: EvidenceValue[Unavailable[AttemptResult]]
    process_result: ProcessResult
    declared_limits: tuple[DeclaredLimit, ...]
    effective_limits: tuple[EffectiveLimit, ...]
    calibration_data_hash: EvidenceValue[Unavailable[Hash]]
    cpu_time: TimingValue
    wall_time: TimingValue
    resource_values: tuple[ResourceValue, ...]
    solver_input: Unavailable[SolverInputReference]
    proving: bool


class ProofMeans(ProvenancedModel):
    kind: Literal["solver", "front-end", "transformation", "proof-assistant", "unknown"]
    detail: str = Field(min_length=1)


class SolverAttemptNode(ProvenancedModel):
    kind: Literal["solver-attempt"] = "solver-attempt"
    node_id: str = Field(min_length=1)
    attempt: SolverAttempt


class TransformationNode(ProvenancedModel):
    kind: Literal["transformation"] = "transformation"
    node_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    origin: Literal["automatic-strategy", "participant", "unclassified"]
    deterministic_sibling_index: int = Field(ge=0)
    children: tuple["AttemptTreeNode", ...]


class PostSplitSubgoal(ProvenancedModel):
    kind: Literal["post-split-subgoal"] = "post-split-subgoal"
    node_id: str = Field(min_length=1)
    normalized_fingerprint: Hash
    deterministic_sibling_index: int = Field(ge=0)
    outcome: EvidenceValue[Unavailable[GoalOutcome]]
    children: tuple["AttemptTreeNode", ...]


AttemptTreeNode = Annotated[
    SolverAttemptNode | TransformationNode | PostSplitSubgoal,
    Field(discriminator="kind"),
]


class RootGoal(ProvenancedModel):
    goal_id: str = Field(min_length=1)
    native_id: str | None = None
    source_location: EvidenceValue[SourceLocation]
    enclosing_item: str | None = None
    frontend_label: EvidenceValue[str | None]
    category: EvidenceValue[GoalCategory]
    outcome: EvidenceValue[Unavailable[GoalOutcome]]
    cache_origin: EvidenceValue[Literal["computed", "cache", "undetermined"]]
    normalized_root_fingerprint: Hash
    proof_means: tuple[ProofMeans, ...]
    attempt_tree: tuple[AttemptTreeNode, ...]


class FlowInitializationCheck(ProvenancedModel):
    check_id: str = Field(min_length=1)
    source_location: EvidenceValue[SourceLocation]
    category: EvidenceValue[Literal[GoalCategory.FLOW, GoalCategory.INITIALIZATION]]
    raw_result: str = Field(min_length=1)
    result: EvidenceValue[Unavailable[Literal["passed", "failed"]]]


class ProofCacheLocationEvidence(ProvenancedModel):
    location_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    inspected: bool
    had_content_at_start: Unavailable[bool]


class ProofCacheEvidence(ProvenancedModel):
    state: EvidenceValue[ProofCacheState]
    locations: tuple[ProofCacheLocationEvidence, ...]
    isolation_actions: tuple[str, ...]


class EffectiveSetting(ProvenancedModel):
    name: str = Field(min_length=1)
    assigned_value: str
    effective_value: Unavailable[str]
    source: str = Field(min_length=1)


class EffectiveSettingsEvidence(ProvenancedModel):
    settings: tuple[EffectiveSetting, ...]


class ProcessLaunch(ProvenancedModel):
    executable_path: str = Field(min_length=1)
    executable_hash: Hash
    runtime_closure_hash: Hash | None = None
    launch_shim_path: str | None = None
    launch_shim_hash: Hash | None = None
    argv: tuple[str, ...] = Field(min_length=1)
    started_ms_from_run_start: int = Field(ge=0)
    ended_ms_from_run_start: int | None = Field(default=None, ge=0)
    exit_status: int | None = None


class ProcessTelemetrySummary(ProvenancedModel):
    tracer: str = Field(min_length=1)
    complete: bool
    launches: tuple[ProcessLaunch, ...]
    maximum_parallel_processes: int = Field(ge=0)
    total_cpu_time: TimingValue
    run_wall_time: TimingValue


class ConstructSpan(ProvenancedModel):
    construct_kind: str = Field(min_length=1)
    location: SourceLocation
    matched_line_classes: tuple[LineClass, ...]
    selected_line_class: LineClass


class SpecificationDependency(ProvenancedModel):
    target_identity: str = Field(min_length=1)
    resolved: bool


class ResolvedSpecificationElement(ProvenancedModel):
    qualified_identity: str = Field(min_length=1)
    element_kind: str = Field(min_length=1)
    span: SourceLocation
    canonical_resolved_token_tree: str = Field(min_length=1)
    dependencies: tuple[SpecificationDependency, ...]
    element_hash: Hash


class ExtractedSpecification(ProvenancedModel):
    elements: tuple[ResolvedSpecificationElement, ...]
    unresolved_dependencies: tuple[str, ...]
    specification_hash: Unavailable[Hash]
    extraction_mode: Literal["name-resolved", "syntax-only"] = "name-resolved"

    @model_validator(mode="after")
    def unresolved_means_missing_hash(self) -> Self:
        if self.unresolved_dependencies and self.specification_hash.state == "value":
            raise ValueError("unresolved dependencies prohibit a specification hash")
        return self


class EscapeHatchCandidate(ProvenancedModel):
    candidate_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    locations: tuple[SourceLocation, ...] = Field(min_length=1)
    origin: Literal["frozen-specification", "participant", "both", "unknown"]
    declaration_id: str | None = None
    declared: bool


class ToolReportedTrustedItem(ProvenancedModel):
    reported_kind: Literal["justification", "trusted-item"]
    raw_kind: str = Field(min_length=1)
    location: SourceLocation | None = None
    matched_candidate_id: str | None = None
    aggregate_only: bool = False


class TransformationEvidence(ProvenancedModel):
    root_goal_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    origin: Literal["automatic-strategy", "participant", "unclassified"]
    applications: int = Field(ge=1)


class ProofAssistantScript(ProvenancedModel):
    path: str = Field(min_length=1)
    language: str = Field(min_length=1)
    nonblank_noncomment_lines: int = Field(ge=0)
    root_goal_ids: tuple[str, ...]


class InteractiveProofEvidence(ProvenancedModel):
    label: EvidenceValue[InteractiveLabel]
    transformations: tuple[TransformationEvidence, ...]
    scripts: tuple[ProofAssistantScript, ...]


class NormalizationIssue(ProvenancedModel):
    code: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    affected_id: str | None = None


class PhaseTimings(ProvenancedModel):
    frontend: TimingValue
    why3_generation: TimingValue
    total_solver_cpu: TimingValue
    limited_or_interrupted_solver_cpu: TimingValue
    total_cpu: TimingValue
    wall_clock: TimingValue


class NormalizedRun(ProvenancedModel):
    schema_version: Literal[NORMALIZED_EVIDENCE_SCHEMA_VERSION] = NORMALIZED_EVIDENCE_SCHEMA_VERSION
    tool: Tool
    tool_version: str = Field(min_length=1)
    run_status: EvidenceValue[RunStatus]
    task_outcome: EvidenceValue[Unavailable[TaskOutcome]]
    root_goals: tuple[RootGoal, ...]
    flow_initialization_checks: tuple[FlowInitializationCheck, ...]
    proof_cache: ProofCacheEvidence
    resolved_solvers: tuple[ResolvedSolver, ...]
    phase_timings: PhaseTimings
    effective_settings: EffectiveSettingsEvidence
    process_telemetry: ProcessTelemetrySummary
    construct_spans: tuple[ConstructSpan, ...]
    specification: ExtractedSpecification
    escape_hatches: tuple[EscapeHatchCandidate, ...]
    tool_reported_trusted_items: tuple[ToolReportedTrustedItem, ...]
    interactive_proof: InteractiveProofEvidence
    issues: tuple[NormalizationIssue, ...]

    @model_validator(mode="after")
    def validate_owned_attempt_trees(self) -> Self:
        goal_ids = [goal.goal_id for goal in self.root_goals]
        if len(goal_ids) != len(set(goal_ids)):
            raise ValueError("root goal IDs must be unique within a normalized run")
        check_ids = [check.check_id for check in self.flow_initialization_checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("flow/initialization check IDs must be unique")

        attempts: set[str] = set()

        def visit(root_goal_id: str, nodes: tuple[AttemptTreeNode, ...]) -> None:
            node_ids: set[str] = set()
            for node in nodes:
                if node.node_id in node_ids:
                    raise ValueError("sibling attempt-tree node IDs must be unique")
                node_ids.add(node.node_id)
                if isinstance(node, SolverAttemptNode):
                    attempt = node.attempt
                    if attempt.root_goal_id != root_goal_id:
                        raise ValueError("a root goal may own only its own Solver Attempts")
                    if attempt.attempt_node_id != node.node_id:
                        raise ValueError("Solver Attempt node identity does not match its tree node")
                    if attempt.attempt_id in attempts:
                        raise ValueError("Solver Attempt IDs must be unique within a run")
                    attempts.add(attempt.attempt_id)
                else:
                    visit(root_goal_id, node.children)

        for goal in self.root_goals:
            visit(goal.goal_id, goal.attempt_tree)
        return self
