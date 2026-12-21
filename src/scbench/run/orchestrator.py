"""Run lifecycle orchestration from immutable plan through one terminal record."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from scbench.adapters.protocol import DiscoveredArtifact, ProcessPlan, ToolAdapter
from scbench.archive.detail import DetailRole, read_detail_object, write_detail_object
from scbench.archive.fs import ArtifactArchive
from scbench.archive.manifest import (
    ArtifactExpectation,
    ArtifactManifestEntry,
    ArtifactState,
    archive_expected_artifacts,
    archive_solution_commit,
    build_manifest,
    commit_manifest,
)
from scbench.config.models import ExperimentConfiguration, TestConfiguration
from scbench.collect import CollectionBundle, collect_run, detail_rows, diagnose_root_set
from scbench.core import (
    EvidenceRef,
    ExperimentalCondition,
    Hash,
    ProofCacheState,
    RunStatus,
    TaskOutcome,
    Tool,
    UtcInstant,
    WallClockTimeMs,
    canonical_payload_bytes,
    content_hash,
)
from scbench.controller.snapshot import load_git_portable_snapshot
from scbench.corpus.models import ConfigurationVersionReference, TaskVersion, TaskVersionReference
from scbench.execution.cache import LocationInspection, assess_proof_cache, build_cold_plan
from scbench.execution.engine import ExecutionEngine, ExecutionResult, materialize_commit, utc_now_ms
from scbench.execution.test_vectors import TestPhaseResult, TestResultStatus, TestVectorRunner
from scbench.execution.probes import count_overlapping_measurements
from scbench.gates import (
    GateContext,
    GateRegistry,
    default_gate_registry,
    store_specification_review_alert,
)
from scbench.ops.client import OperationState, OperationsStore, QueueEntry
from scbench.protocol import (
    AssignmentCondition,
    AssignmentService,
    FrozenCheckResult,
    ParticipantService,
    PilotConfiguration,
    PilotService,
    RunPilotMembership,
    SignOffCondition,
    SignOffService,
    UnequalTrainingEvidence,
)
from scbench.run.models import (
    AssignedSettings,
    CheckResult,
    EligibilitySnapshot,
    EnvironmentRecord,
    ExecutionPlan,
    ExecutionStage,
    MountPlan,
    RunExecutionEvidence,
    RunRecord,
    RunRequest,
)
from scbench.sweep import (
    NativeSweepInvocationResult,
    NativeSweepPlan,
    merge_native_solver_sweep,
    plan_native_solver_sweep,
)
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore
from scbench.source import (
    EscapeHatchDeclaration,
    FrozenSpecificationSnapshot,
    SourceRuleSet,
    SpecificationAnalysis,
    analyze_run_sources,
    analyze_specification,
    load_git_source_tree,
    resolve_source_rule_set,
)

RUN_RECORD_SCHEMA_VERSION = "run-record-v1"


class LifecycleState(StrEnum):
    RECEIVED = "received"
    PLANNED = "planned"
    RUNNING = "running"
    COLLECTING = "collecting"
    ARCHIVING = "archiving"
    NORMALIZING = "normalizing"
    GATING = "gating"
    RECORDED = "recorded"


@dataclass(slots=True)
class PipelineContext:
    execution_id: UUID
    lifecycle: LifecycleState
    execution: ExecutionResult | None = None
    discovered: tuple[DiscoveredArtifact, ...] = ()
    manifest_entries: tuple[ArtifactManifestEntry, ...] = ()
    normalized: Any | None = None
    collected: CollectionBundle | None = None
    detail_objects: dict[str, Any] = field(default_factory=dict)
    collection_diagnostics: list[dict[str, Any]] = field(default_factory=list)
    exclusion_reason_codes: list[str] = field(default_factory=list)
    normalization_error: str | None = None
    sweep_executions: tuple[tuple[str, ExecutionResult], ...] = ()
    sweep_discovered: tuple[tuple[str, tuple[DiscoveredArtifact, ...]], ...] = ()


PipelineStage = Callable[[PipelineContext], None]
RecoveryInputResolver = Callable[[QueueEntry], "RunExecutionInputs"]


class PipelineRegistry:
    """Ordered extension points for collect/archive/normalize/gate/record."""

    order = ("collect", "archive", "normalize", "gate", "record")

    def __init__(self) -> None:
        self._stages: dict[str, list[PipelineStage]] = {name: [] for name in self.order}

    def register(self, stage: str, callback: PipelineStage) -> None:
        if stage not in self._stages:
            raise ValueError(f"unknown run pipeline stage {stage!r}")
        self._stages[stage].append(callback)

    def run(self, stage: str, context: PipelineContext) -> None:
        for callback in self._stages[stage]:
            callback(context)


@dataclass(frozen=True)
class RunExecutionInputs:
    request: RunRequest
    task: TaskVersion
    configuration: ExperimentConfiguration
    configuration_hash: Hash
    assigned_settings: AssignedSettings
    adapter: ToolAdapter
    repository: Path
    workspace: Path
    platform: str = "linux/amd64"
    pre_start_checks: tuple[CheckResult, ...] = ()
    environment: EnvironmentRecord | None = None
    cache_inspections: tuple[LocationInspection, ...] = ()
    test_runner: TestVectorRunner | None = None
    source_rules: SourceRuleSet | None = None
    frozen_specification: FrozenSpecificationSnapshot | None = None
    escape_hatch_declarations: tuple[EscapeHatchDeclaration | dict[str, Any], ...] | None = None
    pilot_capability_run: bool = False
    pre_start_specification: SpecificationAnalysis | None = None
    sign_off_condition: SignOffCondition | None = None
    frozen_check: FrozenCheckResult | None = None
    unequal_training: UnequalTrainingEvidence | None = None
    assignment_condition: AssignmentCondition | None = None
    pilot_membership: RunPilotMembership | None = None
    # Reproduction injects its exact comparison before the one immutable append.
    record_finalizer: Callable[[RunRecord], RunRecord] | None = None


@dataclass(frozen=True)
class RunOutcome:
    record: RunRecord
    envelope: RecordEnvelope[Any]
    execution: ExecutionResult | None


def _timestamp_epoch_ms(value: UtcInstant) -> int:
    return int(value.root.timestamp() * 1_000)


def _ensure_task_start_event(
    store: ResultsStore,
    inputs: RunExecutionInputs,
    started_at: UtcInstant,
) -> RecordEnvelope[Any] | None:
    requester = inputs.request.requester
    tool = inputs.request.valid_tool()
    if requester is None or requester.kind.value != "participant" or tool is None:
        return None
    for envelope in store.records(RecordType.TASK_START):
        payload = envelope.decoded_payload()
        if (
            payload.get("participant_id") == requester.identifier
            and payload.get("task_id") == inputs.task.task_id
            and payload.get("tool") == tool.value
        ):
            return envelope
    return store.append(
        RecordType.TASK_START,
        "task-start-event-v1",
        {
            "participant_id": requester.identifier,
            "task_id": inputs.task.task_id,
            "tool": tool,
            "started_at_utc": started_at,
        },
        idempotency_key=f"task-start:{requester.identifier}:{inputs.task.task_id}:{tool.value}",
    )


def _configuration_reference(configuration: ExperimentConfiguration, digest: Hash) -> ConfigurationVersionReference:
    return ConfigurationVersionReference(version=configuration.configuration_version, content_hash=digest)


def _task_setting(configuration: ExperimentConfiguration, request: RunRequest) -> Any:
    assert request.task_version is not None
    tool = request.valid_tool()
    condition = request.valid_condition()
    if tool is None or condition is None:
        raise ValueError("orchestrator requires a request that passed pre-start checks")
    settings_id = next(
        reference.settings_id
        for reference in request_task_settings(request, configuration)
        if reference.tool == tool and reference.condition == condition
    )
    task_settings = configuration.task_settings[settings_id]
    return next(entry for entry in task_settings.entries if entry.tool == tool and entry.condition == condition)


def request_task_settings(request: RunRequest, configuration: ExperimentConfiguration) -> tuple[Any, ...]:
    # TaskVersion references are resolved by RunExecutionInputs; this helper is
    # replaced in _run_budget by the actual Task object. Kept separate to make
    # malformed configuration fail before process launch.
    assert request.task_version is not None
    settings = configuration.task_settings.get(request.task_version.task_id)
    if settings is None:
        return ()
    return tuple(
        type("SettingsRef", (), {"settings_id": settings.task_id, "tool": entry.tool, "condition": entry.condition})
        for entry in settings.entries
    )


def _run_budget(inputs: RunExecutionInputs) -> int:
    tool = inputs.request.valid_tool()
    condition = inputs.request.valid_condition()
    for reference in inputs.task.prover_settings:
        if reference.tool == tool and reference.condition == condition:
            task_settings = inputs.configuration.task_settings[reference.settings_id]
            entry = next(item for item in task_settings.entries if item.tool == tool and item.condition == condition)
            return entry.run_wall_clock_budget.root
    raise ValueError("no run budget exists for the resolved Task settings reference")


def _protocol_request_evidence(
    inputs: RunExecutionInputs,
    results: ResultsStore,
    execution_id: UUID,
) -> tuple[
    SignOffCondition,
    UnequalTrainingEvidence | None,
    AssignmentCondition | None,
    RunPilotMembership,
    int,
]:
    """Freeze request-time protocol predicates before process execution."""

    records = results.records()
    request_sequence = max((item.write_sequence for item in records), default=0) + 1
    sign_off_service = SignOffService(results, None, None)  # type: ignore[arg-type]
    sign_off = inputs.sign_off_condition or sign_off_service.sign_off_condition(
        inputs.task.task_id,
        inputs.task.version,
        run_request_write_sequence=request_sequence,
    )
    requester = inputs.request.requester
    unequal = inputs.unequal_training
    assignment = inputs.assignment_condition
    participant_id = None
    if requester is not None and requester.kind.value == "participant":
        participant_id = requester.identifier
        participant_settings = inputs.configuration.participants
        participants = ParticipantService(
            results,
            experience_minimum=participant_settings.experience_scale.minimum,
            experience_maximum=participant_settings.experience_scale.maximum,
        )
        if unequal is None:
            try:
                unequal = participants.unequal_training_condition(
                    participant_id,
                    Decimal(participant_settings.training_hour_tolerance.value.root),
                )
            except KeyError:
                unequal = None
        if assignment is None:
            assignment = AssignmentService(  # type: ignore[arg-type]
                results, None, participants
            ).assignment_condition(
                participant_id, inputs.task.task_id, inputs.request.valid_tool()
            )
    pilot = inputs.pilot_membership
    if pilot is None:
        pilot = PilotService(
            (
                PilotConfiguration(
                    configuration_version=inputs.configuration.configuration_version,
                    participant_ids=inputs.configuration.participants.pilot_participant_ids,
                    run_ids=inputs.configuration.participants.pilot_run_ids,
                ),
            )
        ).run_membership(
            execution_id,
            inputs.configuration.configuration_version,
            participant_id=participant_id,
        )
    return sign_off, unequal, assignment, pilot, request_sequence


def _test_configuration(configuration: ExperimentConfiguration, tool: Tool) -> TestConfiguration:
    matches = [item for item in configuration.execution.test_configurations if item.tool == tool]
    if len(matches) != 1:
        raise ValueError(f"expected one Test_Configuration for {tool.value}, found {len(matches)}")
    return matches[0]


def _process_to_execution_plan(
    process: ProcessPlan,
    *,
    request: RunRequest,
    configuration: ExperimentConfiguration,
    configuration_hash: Hash,
    platform_name: str,
) -> ExecutionPlan:
    tool = request.valid_tool()
    if tool is None:
        raise ValueError("Run Tool is invalid")
    pin = configuration.tools[tool]
    image = next((item for item in pin.images if item.platform == platform_name), None)
    if image is None:
        raise ValueError(f"no platform image for {tool.value} on {platform_name}")
    stages: list[ExecutionStage] = []
    for stage in process.stages:
        mounts: list[MountPlan] = []
        inputs = set(stage.read_only_inputs)
        outputs = set(stage.writable_outputs)
        if "source" not in inputs:
            inputs.add("source")
        for name in sorted(inputs):
            mounts.append(MountPlan(source=name, target=f"/scbench/{name}", read_only=True))
        for name in sorted(outputs):
            normalized = "proof" if name.startswith("proof") else name
            mounts.append(MountPlan(source=normalized, target=f"/scbench/{normalized}", read_only=False))
        # Empty writable home/XDG/cache are mounted in every stage and remain
        # disjoint from proof evidence.
        mounts.extend((
            MountPlan(source="home", target="/home/scbench", read_only=False),
            MountPlan(source="xdg", target="/xdg", read_only=False),
            MountPlan(source="cache", target="/cache", read_only=False),
        ))
        stages.append(ExecutionStage(
            stage_id=stage.stage_id,
            argv=stage.argv,
            environment=stage.environment,
            mounts=tuple(mounts),
        ))
    hardware = next(iter(configuration.hardware_classes.values()), None)
    assigned_worker_identity = (
        configuration.controller.workers[0].authenticated_peer_identity
        if configuration.controller.workers
        else "spiffe://scbench/worker/in-process"
    )
    return ExecutionPlan.create(
        request_id=request.request_id,
        request=request,
        worker_execution_id=uuid4(),
        assigned_worker_identity=assigned_worker_identity,
        configuration=_configuration_reference(configuration, configuration_hash),
        platform=platform_name,
        image_manifest_digest=image.manifest_digest,
        image_index_digest=image.index_digest,
        stages=tuple(stages),
        cpuset=hardware.cpuset if hardware is not None else None,
        tracer=configuration.tracer_policy.tracer,
        network_allowed=False,
        environment_allowlist=frozenset({"HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "PATH"}),
    )


def _solver_sweep_plan_hash(plans: tuple[ExecutionPlan, ...]) -> Hash:
    payload = canonical_payload_bytes([plan.plan_hash for plan in plans])
    return Hash.from_hex(content_hash("solver-sweep-execution-plan-v1", payload))


def _aggregate_sweep_execution(
    execution_id: UUID,
    executions: tuple[tuple[str, ExecutionResult], ...],
) -> ExecutionResult:
    if not executions:
        raise ValueError("a Solver Sweep requires at least one invocation execution")
    first = executions[0][1]
    stages = tuple(
        stage.model_copy(update={"stage_id": f"sweep-{index}-{solver}:{stage.stage_id}"})
        for index, (solver, execution) in enumerate(executions)
        for stage in execution.stages
    )
    return ExecutionResult(
        execution_id=str(execution_id),
        source=first.source,
        stages=stages,
        started_at=min(execution.started_at for _solver, execution in executions),
        ended_at=max(execution.ended_at for _solver, execution in executions),
        wall_time=WallClockTimeMs(
            root=sum(execution.wall_time.root for _solver, execution in executions)
        ),
        timed_out=any(execution.timed_out for _solver, execution in executions),
        abnormal_exit=any(execution.abnormal_exit for _solver, execution in executions),
        staging_root=first.staging_root,
        translation_root=first.translation_root,
        proof_root=first.proof_root,
        test_root=first.test_root,
    )


def _prefix_invocation_entries(
    entries: Iterable[ArtifactManifestEntry],
    *,
    ordinal: int,
    solver: str,
) -> tuple[ArtifactManifestEntry, ...]:
    prefix = f"solver-sweep/{ordinal:03d}-{solver}"
    values: list[ArtifactManifestEntry] = []
    for entry in entries:
        path = f"{prefix}/{entry.run_relative_path}" if entry.run_relative_path else None
        values.append(
            entry.model_copy(
                update={
                    "run_relative_path": path,
                    "producer_stage": f"solver-sweep:{solver}:{entry.producer_stage or 'run'}",
                    "solver_name": entry.solver_name or solver,
                }
            )
        )
    return tuple(values)


def _all_regular_paths(root: Path) -> tuple[str, ...]:
    return tuple(
        sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    )


def _archive_stage_evidence(
    archive: ArtifactArchive,
    root: Path,
    *,
    prefix: str,
    producer_stage: str,
) -> tuple[ArtifactManifestEntry, ...]:
    entries: list[ArtifactManifestEntry] = []
    for relative in _all_regular_paths(root):
        stored = archive.put_path(root, relative)
        entries.append(ArtifactManifestEntry(
            logical_kind="stage-evidence",
            run_relative_path=f"{prefix}/{relative}",
            media_type="application/octet-stream",
            byte_size=stored.byte_size,
            content_hash=stored.content_hash,
            producer_stage=producer_stage,
            expected=False,
            state=ArtifactState.OBSERVED,
        ))
    return tuple(entries)


def _artifact_expectations(adapter: ToolAdapter) -> tuple[ArtifactExpectation, ...]:
    values: list[ArtifactExpectation] = []
    for definition in adapter.manifest.artifact_definitions:
        # Attempt-level Solver_Input expectations become exact in Task 13. Here
        # every observed input is still archived, while no fabricated missing
        # per-attempt row is created without a root/attempt identity.
        required = definition.required and definition.logical_kind != "Solver_Input"
        values.append(ArtifactExpectation(
            logical_kind=definition.logical_kind,
            path_pattern=definition.path_pattern,
            media_type=definition.media_type,
            required=required,
            producer_stage=definition.producer_stage,
        ))
    return tuple(values)


def _status(execution: ExecutionResult, normal_statuses: frozenset[int]) -> RunStatus:
    if execution.timed_out:
        return RunStatus.RUN_TIMEOUT
    if execution.abnormal_exit:
        return RunStatus.TOOL_ERROR
    if not execution.stages:
        return RunStatus.TOOL_ERROR
    terminal = execution.stages[-1]
    if terminal.signal is not None or terminal.exit_status not in normal_statuses:
        return RunStatus.TOOL_ERROR
    return RunStatus.COMPLETED


def _normalized_task_outcome(
    collected: CollectionBundle | None, status: RunStatus
) -> TaskOutcome | None:
    if status != RunStatus.COMPLETED or collected is None:
        return None
    value = collected.task_outcome
    return value.value if value.state == "value" else None


def _previous_identical_root_ids(
    results: ResultsStore,
    archive: ArtifactArchive,
    *,
    solution_commit: str,
    property_level: Any,
    settings_hash: Hash,
    image_manifest_digest: Hash,
) -> tuple[str, ...] | None:
    """Load the latest comparable run's root IDs, when identity inputs are known."""

    for envelope in reversed(results.records(RecordType.RUN)):
        previous = RunRecord.model_validate(envelope.decoded_payload())
        image = previous.environment.image_manifest_digest if previous.environment is not None else None
        if (
            previous.solution_commit != solution_commit
            or previous.property_level != property_level
            or previous.assigned_settings.settings_hash != settings_hash
            or image is None
            or image.state != "value"
            or image.value != image_manifest_digest
        ):
            continue
        reference = previous.detail_objects.get(DetailRole.ROOT_GOALS.value)
        if reference is None:
            return None
        frame = read_detail_object(archive, reference)
        return tuple(str(value) for value in frame.get_column("goal_id").to_list())
    return None


class RunOrchestrator:
    def __init__(
        self,
        *,
        engine: ExecutionEngine,
        operations: OperationsStore,
        results: ResultsStore,
        archive: ArtifactArchive,
        pipeline: PipelineRegistry | None = None,
        gates: GateRegistry | None = None,
        recovery_input_resolver: RecoveryInputResolver | None = None,
        mutation_workflow: Any | None = None,
    ) -> None:
        self.engine = engine
        self.operations = operations
        self.results = results
        self.archive = archive
        self.pipeline = pipeline or PipelineRegistry()
        self.gates = gates or default_gate_registry()
        self.recovery_input_resolver = recovery_input_resolver
        self.mutation_workflow = mutation_workflow
        self._recovery_inputs: dict[UUID, RunExecutionInputs] = {}

    def execute_query_mutations(self, **kwargs: Any) -> Any:
        """Delegate query Mutation_Runs to the control-first Task 20 workflow."""

        if self.mutation_workflow is None:
            raise RuntimeError("query Mutation workflow is not configured")
        return self.mutation_workflow.execute_query_series(**kwargs)

    def execute(self, inputs: RunExecutionInputs, *, execution_id: UUID | None = None) -> RunOutcome:
        identifier = execution_id or uuid4()
        existing = self._existing_terminal(identifier)
        if existing is not None:
            return RunOutcome(
                record=RunRecord.model_validate(existing.decoded_payload()),
                envelope=existing,
                execution=None,
            )
        if inputs.request.solution_commit is not None:
            # Validate the complete source snapshot atomically before queueing or dispatch.
            load_git_portable_snapshot(
                inputs.repository,
                inputs.request.solution_commit,
                inputs.configuration.controller.path_portability,
            )
        request_payload = inputs.request.model_dump(mode="json")
        self.operations.enqueue(identifier, request_payload, idempotency_key=f"execution:{identifier}")
        self._recovery_inputs[identifier] = inputs

        condition = inputs.request.valid_condition()
        tool = inputs.request.valid_tool()
        if condition is None or tool is None or inputs.request.solution_commit is None:
            raise ValueError("RunOrchestrator accepts only requests that passed pre-start checks")
        is_solver_sweep = (
            inputs.request.run_kind.value == "solver-sweep"
            or (
                inputs.request.run_kind.value == "reproduction"
                and inputs.request.is_solver_sweep
            )
        )
        (
            sign_off_condition,
            unequal_training,
            assignment_condition,
            pilot_membership,
            request_sequence,
        ) = _protocol_request_evidence(inputs, self.results, identifier)
        source_snapshot = load_git_source_tree(inputs.repository, inputs.request.solution_commit)
        source_rules = inputs.source_rules or resolve_source_rule_set(
            inputs.configuration, tool, inputs.adapter.manifest
        )
        pre_start_specification = inputs.pre_start_specification or analyze_specification(
            inputs.adapter,
            source_snapshot.files,
            source_rules.specification,
            pilot_capability_run=inputs.pilot_capability_run,
            frozen=inputs.frozen_specification,
        )
        if pre_start_specification.refused:
            raise ValueError("scored Run refused: syntax-only specification extraction")
        if (
            not inputs.pilot_capability_run
            and not inputs.adapter.manifest.capabilities.name_resolved_specification_extraction
        ):
            raise ValueError(
                "scored Run refused: adapter lacks name-resolved specification extraction"
            )
        sweep_plan: NativeSweepPlan | None = None
        execution_plans: tuple[ExecutionPlan, ...]
        if is_solver_sweep:
            cold_plan = build_cold_plan(
                inputs.request.run_kind,
                inputs.cache_inspections,
                tool_name=tool.value,
                proof_certificate_mode=inputs.assigned_settings.proof_certificate_mode,
            )
            sweep_plan = plan_native_solver_sweep(
                inputs.adapter,
                inputs.request,
                inputs.assigned_settings,
                cold_plan,
            )
            execution_plans = tuple(
                _process_to_execution_plan(
                    invocation.process_plan,
                    request=inputs.request,
                    configuration=inputs.configuration,
                    configuration_hash=inputs.configuration_hash,
                    platform_name=inputs.platform,
                )
                for invocation in sweep_plan.invocations
            )
            execution_plan_hash = _solver_sweep_plan_hash(execution_plans)
            image_manifest_digest = execution_plans[0].image_manifest_digest
        else:
            if condition == ExperimentalCondition.CONTROLLED:
                process_plan = inputs.adapter.plan_controlled_strategy(inputs.task, inputs.assigned_settings)
            else:
                process_plan = inputs.adapter.plan_verification(inputs.request, inputs.assigned_settings)
            plan = _process_to_execution_plan(
                process_plan,
                request=inputs.request,
                configuration=inputs.configuration,
                configuration_hash=inputs.configuration_hash,
                platform_name=inputs.platform,
            )
            execution_plans = (plan,)
            execution_plan_hash = plan.plan_hash
            image_manifest_digest = plan.image_manifest_digest
        budget = _run_budget(inputs)
        self.operations.transition(
            identifier,
            OperationState.RUNNING,
            "planned-and-running",
            {
                "plan_hash": execution_plan_hash.hex,
                "plans": [plan.model_dump(mode="json") for plan in execution_plans],
                "solver_sweep": (
                    sweep_plan.model_dump(mode="json") if sweep_plan is not None else None
                ),
                "assigned_settings": inputs.assigned_settings.model_dump(mode="json"),
                "task_version": {"task_id": inputs.task.task_id, "version": inputs.task.version},
                "adapter_id": inputs.adapter.manifest.adapter_id,
                "repository": str(inputs.repository),
                "workspace": str(inputs.workspace),
                "budget_ms": budget,
            },
        )
        normal_statuses = inputs.configuration.execution.normal_completion_exit_statuses.get(
            tool, inputs.adapter.manifest.normal_exit_statuses
        )
        _ensure_task_start_event(self.results, inputs, utc_now_ms())
        sweep_executions: tuple[tuple[str, ExecutionResult], ...] = ()
        if sweep_plan is not None:
            invocation_executions: list[tuple[str, ExecutionResult]] = []
            for invocation, invocation_plan in zip(
                sweep_plan.invocations, execution_plans, strict=True
            ):
                invocation_execution = self.engine.execute(
                    invocation_plan,
                    execution_id=f"{identifier}-sweep-{invocation.ordinal:03d}-{invocation.solver}",
                    repository=inputs.repository,
                    commit=inputs.request.solution_commit,
                    workspace=inputs.workspace,
                    budget_ms=budget,
                    network_allowed=False,
                    environment_allowlist=invocation_plan.environment_allowlist,
                    normal_exit_statuses=normal_statuses,
                )
                invocation_executions.append((invocation.solver, invocation_execution))
            sweep_executions = tuple(invocation_executions)
            execution = _aggregate_sweep_execution(identifier, sweep_executions)
        else:
            plan = execution_plans[0]
            execution = self.engine.execute(
                plan,
                execution_id=str(identifier),
                repository=inputs.repository,
                commit=inputs.request.solution_commit,
                workspace=inputs.workspace,
                budget_ms=budget,
                network_allowed=plan.network_allowed,
                environment_allowlist=plan.environment_allowlist,
                normal_exit_statuses=normal_statuses,
            )
        self.operations.transition(identifier, OperationState.FINALIZING, "execution-ended")
        status = _status(execution, normal_statuses)
        context = PipelineContext(
            execution_id=identifier,
            lifecycle=LifecycleState.COLLECTING,
            execution=execution,
            sweep_executions=sweep_executions,
        )

        # Collection is deliberately restricted to proving-stage output. Sweep
        # invocations remain separate until each one has been normalized.
        if sweep_executions:
            context.sweep_discovered = tuple(
                (solver, tuple(inputs.adapter.discover_artifacts(item.proof_root)))
                for solver, item in sweep_executions
            )
            context.discovered = tuple(
                artifact
                for _solver, artifacts in context.sweep_discovered
                for artifact in artifacts
            )
        else:
            context.discovered = tuple(inputs.adapter.discover_artifacts(execution.proof_root))
        self.pipeline.run("collect", context)

        context.lifecycle = LifecycleState.ARCHIVING
        entries: list[ArtifactManifestEntry] = []
        if sweep_executions:
            for ordinal, (solver, item) in enumerate(sweep_executions):
                proof_root = Path(item.proof_root)
                invocation_entries = archive_expected_artifacts(
                    self.archive,
                    proof_root,
                    _artifact_expectations(inputs.adapter),
                    observed_paths=_all_regular_paths(proof_root),
                )
                entries.extend(
                    _prefix_invocation_entries(
                        invocation_entries, ordinal=ordinal, solver=solver
                    )
                )
                entries.extend(
                    _prefix_invocation_entries(
                        _archive_stage_evidence(
                            self.archive,
                            Path(item.translation_root),
                            prefix="translation",
                            producer_stage="front-end",
                        ),
                        ordinal=ordinal,
                        solver=solver,
                    )
                )
                entries.extend(
                    _prefix_invocation_entries(
                        _archive_stage_evidence(
                            self.archive,
                            Path(item.staging_root) / "telemetry",
                            prefix="telemetry",
                            producer_stage="execution-engine",
                        ),
                        ordinal=ordinal,
                        solver=solver,
                    )
                )
        else:
            proof_root = Path(execution.proof_root)
            entries.extend(archive_expected_artifacts(
                self.archive,
                proof_root,
                _artifact_expectations(inputs.adapter),
                observed_paths=_all_regular_paths(proof_root),
            ))
            entries.extend(_archive_stage_evidence(
                self.archive,
                Path(execution.translation_root),
                prefix="translation",
                producer_stage="front-end",
            ))
            entries.extend(_archive_stage_evidence(
                self.archive,
                Path(execution.staging_root) / "telemetry",
                prefix="telemetry",
                producer_stage="execution-engine",
            ))
        test_phase: TestPhaseResult | None = None
        if inputs.test_runner is not None:
            test_phase = inputs.test_runner.run(
                task=inputs.task,
                solution=execution.source.path,
                vectors=inputs.task.test_vectors,
                configuration=_test_configuration(inputs.configuration, tool),
                verification_status=status,
                output_root=execution.test_root,
            )
            test_root = Path(execution.test_root)
            entries.extend(_archive_stage_evidence(
                self.archive,
                test_root,
                prefix="test",
                producer_stage="test",
            ))
        full_commit, committer_timestamp, source_entries = archive_solution_commit(
            self.archive,
            inputs.repository,
            execution.source.commit_hash,
            portability_rules=inputs.configuration.controller.path_portability,
        )
        entries.extend(source_entries)
        context.manifest_entries = tuple(entries)
        self.pipeline.run("archive", context)

        context.lifecycle = LifecycleState.NORMALIZING
        try:
            if context.sweep_discovered:
                invocation_results: list[NativeSweepInvocationResult] = []
                execution_by_solver = dict(context.sweep_executions)
                for solver, discovered in context.sweep_discovered:
                    refs = tuple(
                        EvidenceRef(
                            artifact_hash=artifact.content_hash,
                            artifact_path=artifact.path,
                        )
                        for artifact in discovered
                    )
                    item_execution = execution_by_solver[solver]
                    try:
                        normalized_invocation = inputs.adapter.normalize(
                            discovered, inputs.configuration.rules
                        )
                    except Exception as error:
                        invocation_results.append(
                            NativeSweepInvocationResult(
                                solver=solver,
                                artifact_refs=refs,
                                failure=str(error),
                            )
                        )
                    else:
                        invocation_results.append(
                            NativeSweepInvocationResult(
                                solver=solver,
                                normalized_run=normalized_invocation,
                                artifact_refs=refs,
                            )
                        )
                        if _status(item_execution, normal_statuses) != RunStatus.COMPLETED:
                            context.collection_diagnostics.append({
                                "code": "solver-sweep-invocation-failed",
                                "solver": solver,
                                "run_status": _status(item_execution, normal_statuses).value,
                            })
                context.normalized = merge_native_solver_sweep(
                    invocation_results,
                    sweep_plan.solvers if sweep_plan is not None else (),
                )
            else:
                context.normalized = inputs.adapter.normalize(
                    context.discovered, inputs.configuration.rules
                )
            property_level = inputs.request.valid_property_level()
            if property_level is None:
                raise ValueError("normalize stage requires a valid Property_Level")
            context.collected = collect_run(
                context.normalized,
                rules=inputs.configuration.rules,
                assigned_settings=inputs.assigned_settings,
                condition=condition,
                property_level=property_level,
                is_solver_sweep=is_solver_sweep,
                out_of_box_defaults=inputs.configuration.out_of_box_defaults.get(tool),
            )
            if context.collected.collection_failed:
                context.exclusion_reason_codes.append("collection-failed")
            context.exclusion_reason_codes.extend(
                flag.value for flag in context.collected.effective_settings.exclusion_flags
            )
            if context.collected.encodings.missing_inputs:
                context.exclusion_reason_codes.append("incomplete-artifacts")
            rows = detail_rows(str(identifier), context.normalized, context.collected)
            for role in DetailRole:
                context.detail_objects[role.value] = write_detail_object(
                    self.archive, role, rows[role.value]
                )
            previous_root_ids = _previous_identical_root_ids(
                self.results,
                self.archive,
                solution_commit=execution.source.commit_hash,
                property_level=property_level,
                settings_hash=inputs.assigned_settings.settings_hash,
                image_manifest_digest=image_manifest_digest,
            )
            if previous_root_ids is not None:
                diagnostic = diagnose_root_set(
                    previous_root_ids,
                    tuple(root.goal_id for root in context.collected.goals.roots),
                    identical_inputs=True,
                )
                if diagnostic.collection_failed:
                    context.exclusion_reason_codes.append("collection-failed")
                    context.collection_diagnostics.append({
                        "code": "changed-root-goal-set",
                        "detail": diagnostic.detail,
                        "previous_root_goal_ids": diagnostic.previous_root_goal_ids,
                        "current_root_goal_ids": diagnostic.current_root_goal_ids,
                    })
            linked_entries = list(context.manifest_entries)
            linked_entry_indices: set[int] = set()
            for metric in context.collected.encodings.inputs:
                if metric.artifact_hash is None:
                    continue
                for index, entry in enumerate(linked_entries):
                    if (
                        index not in linked_entry_indices
                        and entry.logical_kind == "Solver_Input"
                        and entry.content_hash is not None
                        and entry.content_hash.hex == metric.artifact_hash
                        and (entry.solver_name is None or entry.solver_name == metric.solver_name)
                    ):
                        linked_entries[index] = entry.model_copy(update={
                            "root_goal_id": metric.root_goal_id,
                            "attempt_node_id": metric.attempt_node_id,
                            "solver_name": metric.solver_name,
                            "solver_version": metric.solver_version,
                            "solver_binary_hash": Hash.from_hex(metric.solver_binary_hash),
                        })
                        linked_entry_indices.add(index)
                        break
            for missing in context.collected.encodings.missing_inputs:
                linked_entries.append(ArtifactManifestEntry(
                    logical_kind="Solver_Input",
                    media_type="application/octet-stream",
                    root_goal_id=missing.root_goal_id,
                    attempt_node_id=missing.attempt_node_id,
                    solver_name=missing.solver_name,
                    expected=True,
                    state=ArtifactState.MISSING,
                    missing_reason=missing.reason,
                ))
            context.manifest_entries = tuple(linked_entries)
        except Exception as error:
            context.normalized = None
            context.collected = None
            context.normalization_error = str(error)
            context.exclusion_reason_codes.append("collection-failed")
            context.collection_diagnostics.append({
                "code": "unreadable-or-invalid-result-artifact",
                "detail": str(error),
            })
        self.pipeline.run("normalize", context)

        source_analysis = analyze_run_sources(
            inputs.adapter,
            source_snapshot.files,
            source_rules,
            normalized_run=context.normalized,
            track=inputs.task.track,
            raw_artifacts=context.discovered,
            pilot_capability_run=inputs.pilot_capability_run,
            frozen=inputs.frozen_specification,
            declarations=inputs.escape_hatch_declarations,
            unreadable_files=source_snapshot.unreadable_files,
            pre_start_specification=pre_start_specification,
        )
        frozen_check = inputs.frozen_check or SignOffService(  # type: ignore[arg-type]
            self.results, None, None
        ).check_frozen_specification(
            task_id=inputs.task.task_id,
            task_version=inputs.task.version,
            tool=tool,
            tool_version=inputs.configuration.tools[tool].tool_version,
            analysis=source_analysis.specification,
            run_start_write_sequence=request_sequence,
        )
        if source_analysis.specification.specification_hash.state != "value":
            context.exclusion_reason_codes.append("invalid-specification")
        if (
            source_analysis.escape_hatches.collection_failed
            or source_analysis.interactive_proof.collection_failed
        ):
            context.exclusion_reason_codes.append("collection-failed")

        goals = tuple(getattr(context.normalized, "root_goals", ()))
        cache = assess_proof_cache(inputs.cache_inspections, goals)
        manifest = build_manifest(
            str(identifier),
            context.manifest_entries,
            solution_commit_hash=full_commit,
            solution_committer_timestamp_utc=committer_timestamp,
        )
        manifest_ref = commit_manifest(self.archive, manifest)
        if manifest.incomplete_artifacts:
            context.exclusion_reason_codes.append("incomplete-artifacts")

        context.lifecycle = LifecycleState.GATING
        self.pipeline.run("gate", context)
        final_stage = execution.stages[-1] if execution.stages else None
        if test_phase is not None:
            test_result_payloads = tuple(result.model_dump(mode="json") for result in test_phase.results)
        else:
            reason = (
                f"verification Run_Status was {status.value}"
                if status != RunStatus.COMPLETED
                else "Test Vector runner was unavailable"
            )
            test_result_payloads = tuple(
                {
                    "test_vector_id": vector.test_vector_id,
                    "status": TestResultStatus.NOT_EXECUTED.value,
                    "reason": reason,
                    "observed_output": None,
                    "observed_error": None,
                    "wall_time": None,
                }
                for vector in inputs.task.test_vectors
            )
        start_ms = _timestamp_epoch_ms(execution.started_at)
        end_ms = _timestamp_epoch_ms(execution.ended_at)
        hardware_id = None
        if inputs.environment is not None and inputs.environment.hardware_id.state == "value":
            hardware_id = inputs.environment.hardware_id.value
        overlap = (
            count_overlapping_measurements(
                self.results,
                hardware_id=hardware_id,
                start_ms=start_ms,
                end_ms=end_ms,
                exclude_execution_id=str(identifier),
            )
            if hardware_id is not None
            else None
        )
        evidence = RunExecutionEvidence(
            started_at=execution.started_at,
            ended_at=execution.ended_at,
            start_epoch_ms=start_ms,
            end_epoch_ms=end_ms,
            exit_status=final_stage.exit_status if final_stage else None,
            termination_signal=final_stage.signal if final_stage else None,
            source_tree_hash=execution.source.tree_hash,
            artifact_manifest_ref=EvidenceRef(
                artifact_hash=manifest_ref.content_hash,
                artifact_path=f"manifests/{identifier}.canonical.json",
            ),
            proof_cache_state=cache.state,
            proof_cache_locations=tuple(item.model_dump(mode="json") for item in cache.locations),
            root_goal_cache_origins={item.root_goal_id: item.origin.value for item in cache.goals},
            test_vector_results=test_result_payloads,
            compiler_version=test_phase.compiler_version if test_phase else None,
            compiler_flags=test_phase.compiler_flags if test_phase else (),
            runtime_checks_enabled=test_phase.runtime_checks_enabled if test_phase else None,
            effective_parallelism=(
                getattr(getattr(context.normalized, "process_telemetry", None), "maximum_parallel_processes", None)
                if context.normalized is not None else None
            ),
            overlapping_run_count=overlap.overlapping_runs if overlap is not None else 0,
            overlapping_performance_record_count=(
                overlap.overlapping_performance_records if overlap is not None else 0
            ),
            peak_concurrency=overlap.peak_concurrency if overlap is not None else 0,
        )
        is_pilot = pilot_membership.is_pilot
        record = RunRecord(
            execution_id=identifier,
            request=inputs.request,
            task_version=TaskVersionReference(
                task_id=inputs.task.task_id,
                version=inputs.task.version,
                content_hash=inputs.task.content_hash,
            ),
            tool=tool,
            property_level=inputs.request.valid_property_level(),
            experimental_condition=condition,
            configuration=_configuration_reference(inputs.configuration, inputs.configuration_hash),
            assigned_settings=inputs.assigned_settings,
            execution_plan_hash=execution_plan_hash,
            solution_commit=execution.source.commit_hash,
            solution_committer_timestamp_utc=committer_timestamp,
            run_level_budget_ms=budget,
            is_solver_sweep=is_solver_sweep,
            run_status=status,
            task_outcome=_normalized_task_outcome(context.collected, status),
            environment=inputs.environment,
            execution_evidence=evidence,
            detail_objects=context.detail_objects,
            source_analysis=source_analysis,
            frozen_specification_id=frozen_check.associated_frozen_specification_id,
            frozen_sign_off_id=(
                frozen_check.sign_off_id or sign_off_condition.complete_sign_off_id
            ),
            pilot=is_pilot,
            collection_summary=(
                {
                    "counts": context.collected.counts.model_dump(mode="json"),
                    "attributions": [
                        item.model_dump(mode="json")
                        for item in context.collected.attempts.attributions
                    ],
                    "is_solver_sweep": context.collected.attempts.is_solver_sweep,
                    "unique_solver_counts": context.collected.unique_solver_counts.model_dump(
                        mode="json"
                    ),
                    "timings": context.collected.timings.model_dump(mode="json"),
                    "effective_settings": context.collected.effective_settings.model_dump(mode="json"),
                    "root_goals_without_attempts": context.collected.encodings.root_goals_without_attempts,
                }
                if context.collected is not None
                else {}
            ),
            collection_diagnostics=(
                tuple(context.collection_diagnostics)
                + (
                    tuple(
                        failure.model_dump(mode="json")
                        for failure in context.collected.goals.failures
                    )
                    if context.collected is not None
                    else ()
                )
            ),
            mapping_versions=(
                context.collected.mapping_versions if context.collected is not None else {}
            ),
            pre_start_checks=inputs.pre_start_checks,
            exclusion_flags=(),
            eligibility_snapshot_at_finalization=EligibilitySnapshot(
                determined_at=execution.ended_at,
                headline_eligible=True,
                exclusion_reason_codes=(),
            ),
        )
        artifact_findings = tuple(
            entry.model_dump(mode="json")
            for entry in context.manifest_entries
            if entry.state != ArtifactState.OBSERVED
        )
        gate_evaluation = self.gates.evaluate(
            GateContext(
                run=record,
                task=inputs.task,
                store=self.results,
                artifact_findings=artifact_findings,
                normalization_error=context.normalization_error,
                sign_off_condition=sign_off_condition,
                frozen_check=frozen_check,
                unequal_training=unequal_training,
                assignment_condition=assignment_condition,
                pilot_membership=pilot_membership,
            )
        )
        reason_codes = tuple(flag.reason_code.value for flag in gate_evaluation.flags)
        record = record.model_copy(
            update={
                "exclusion_flags": gate_evaluation.flags,
                "eligibility_snapshot_at_finalization": EligibilitySnapshot(
                    determined_at=execution.ended_at,
                    headline_eligible=not gate_evaluation.flags,
                    exclusion_reason_codes=reason_codes,
                ),
            }
        )
        if inputs.record_finalizer is not None:
            record = inputs.record_finalizer(record)
        self.pipeline.run("record", context)
        envelope = self.results.append(
            RecordType.RUN,
            RUN_RECORD_SCHEMA_VERSION,
            record,
            idempotency_key=f"execution:{identifier}",
        )
        self.operations.enqueue_derivation(
            trigger="run-record-appended",
            source_record_id=envelope.record_id,
            configuration_version=record.configuration.version,
            configuration_hash=record.configuration.content_hash.hex,
            idempotency_key=f"metric-derivation:run:{envelope.record_id}",
        )
        store_specification_review_alert(self.results, envelope, record, inputs.task)
        self.operations.finalize(identifier, envelope.record_id)
        context.lifecycle = LifecycleState.RECORDED
        self._recovery_inputs.pop(identifier, None)
        return RunOutcome(record=record, envelope=envelope, execution=execution)

    def recover_interrupted(self, execution_id: UUID) -> RunOutcome:
        """Stop descendants and finalize one tool-error record after restart."""

        existing = self._existing_terminal(execution_id)
        if existing is not None:
            return RunOutcome(RunRecord.model_validate(existing.decoded_payload()), existing, None)
        queue_entry = self.operations.get(execution_id)
        inputs = self._recovery_inputs.get(execution_id)
        if inputs is None and self.recovery_input_resolver is not None:
            inputs = self.recovery_input_resolver(queue_entry)
            self._recovery_inputs[execution_id] = inputs
        if inputs is None:
            raise KeyError(
                "recovery inputs are unavailable; configure recovery_input_resolver to reconstruct them from the persisted plan journal"
            )
        self.engine.runtime.stop_execution(str(execution_id))
        request = inputs.request
        tool = request.valid_tool()
        condition = request.valid_condition()
        property_level = request.valid_property_level()
        if tool is None or condition is None or property_level is None or request.solution_commit is None:
            raise ValueError("persisted interrupted request is invalid")
        (
            sign_off_condition,
            unequal_training,
            assignment_condition,
            pilot_membership,
            _request_sequence,
        ) = _protocol_request_evidence(inputs, self.results, execution_id)
        frozen_check = inputs.frozen_check or FrozenCheckResult(
            reason="worker restart interrupted Frozen_Specification check"
        )
        if condition == ExperimentalCondition.CONTROLLED:
            process = inputs.adapter.plan_controlled_strategy(inputs.task, inputs.assigned_settings)
        else:
            process = inputs.adapter.plan_verification(request, inputs.assigned_settings)
        plan = _process_to_execution_plan(
            process,
            request=request,
            configuration=inputs.configuration,
            configuration_hash=inputs.configuration_hash,
            platform_name=inputs.platform,
        )
        source = materialize_commit(inputs.repository, request.solution_commit, inputs.workspace / "sources")
        partial_root = inputs.workspace / str(execution_id) / "proof"
        partial_root.mkdir(parents=True, exist_ok=True)
        entries = list(archive_expected_artifacts(
            self.archive,
            partial_root,
            _artifact_expectations(inputs.adapter),
            observed_paths=_all_regular_paths(partial_root),
        ))
        full_commit, committer_timestamp, source_entries = archive_solution_commit(
            self.archive,
            inputs.repository,
            source.commit_hash,
            portability_rules=inputs.configuration.controller.path_portability,
        )
        entries.extend(source_entries)
        manifest = build_manifest(
            str(execution_id),
            entries,
            solution_commit_hash=full_commit,
            solution_committer_timestamp_utc=committer_timestamp,
        )
        manifest_ref = commit_manifest(self.archive, manifest)
        queue = queue_entry
        started = queue.updated_at
        ended = utc_now_ms()
        cache = assess_proof_cache(inputs.cache_inspections, ())
        evidence = RunExecutionEvidence(
            started_at=started,
            ended_at=ended,
            start_epoch_ms=_timestamp_epoch_ms(started),
            end_epoch_ms=_timestamp_epoch_ms(ended),
            source_tree_hash=source.tree_hash,
            artifact_manifest_ref=EvidenceRef(
                artifact_hash=manifest_ref.content_hash,
                artifact_path=f"manifests/{execution_id}.canonical.json",
            ),
            proof_cache_state=cache.state,
            proof_cache_locations=tuple(item.model_dump(mode="json") for item in cache.locations),
            interruption_reason="worker restart interrupted an in-progress execution",
        )
        record = RunRecord(
            execution_id=execution_id,
            request=request,
            task_version=TaskVersionReference(
                task_id=inputs.task.task_id,
                version=inputs.task.version,
                content_hash=inputs.task.content_hash,
            ),
            tool=tool,
            property_level=property_level,
            experimental_condition=condition,
            configuration=_configuration_reference(inputs.configuration, inputs.configuration_hash),
            assigned_settings=inputs.assigned_settings,
            execution_plan_hash=plan.plan_hash,
            solution_commit=source.commit_hash,
            solution_committer_timestamp_utc=committer_timestamp,
            run_level_budget_ms=_run_budget(inputs),
            is_solver_sweep=request.run_kind.value == "solver-sweep",
            run_status=RunStatus.TOOL_ERROR,
            task_outcome=None,
            environment=inputs.environment,
            execution_evidence=evidence,
            detail_objects={},
            frozen_specification_id=frozen_check.associated_frozen_specification_id,
            frozen_sign_off_id=(
                frozen_check.sign_off_id or sign_off_condition.complete_sign_off_id
            ),
            pilot=pilot_membership.is_pilot,
            pre_start_checks=inputs.pre_start_checks,
            exclusion_flags=(),
            eligibility_snapshot_at_finalization=EligibilitySnapshot(
                determined_at=ended,
                headline_eligible=True,
                exclusion_reason_codes=(),
            ),
        )
        gate_evaluation = self.gates.evaluate(
            GateContext(
                run=record,
                task=inputs.task,
                store=self.results,
                artifact_findings=tuple(
                    entry.model_dump(mode="json")
                    for entry in entries
                    if entry.state != ArtifactState.OBSERVED
                ),
                normalization_error="worker restart interrupted normalization",
                sign_off_condition=sign_off_condition,
                frozen_check=frozen_check,
                unequal_training=unequal_training,
                assignment_condition=assignment_condition,
                pilot_membership=pilot_membership,
            )
        )
        record = record.model_copy(
            update={
                "exclusion_flags": gate_evaluation.flags,
                "eligibility_snapshot_at_finalization": EligibilitySnapshot(
                    determined_at=ended,
                    headline_eligible=not gate_evaluation.flags,
                    exclusion_reason_codes=tuple(
                        flag.reason_code.value for flag in gate_evaluation.flags
                    ),
                ),
            }
        )
        return self.finalize_interrupted(execution_id, record)

    def finalize_interrupted(
        self,
        execution_id: UUID,
        record: RunRecord,
    ) -> RunOutcome:
        """Idempotently append the recovery record prepared from journal evidence."""

        if record.execution_id != execution_id or record.run_status != RunStatus.TOOL_ERROR:
            raise ValueError("recovery record must identify the interrupted execution as tool-error")
        existing = self._existing_terminal(execution_id)
        if existing is not None:
            return RunOutcome(RunRecord.model_validate(existing.decoded_payload()), existing, None)
        envelope = self.results.append(
            RecordType.RUN,
            RUN_RECORD_SCHEMA_VERSION,
            record,
            idempotency_key=f"execution:{execution_id}",
        )
        self.operations.enqueue_derivation(
            trigger="run-record-appended",
            source_record_id=envelope.record_id,
            configuration_version=record.configuration.version,
            configuration_hash=record.configuration.content_hash.hex,
            idempotency_key=f"metric-derivation:run:{envelope.record_id}",
        )
        self.operations.finalize(execution_id, envelope.record_id)
        return RunOutcome(record, envelope, None)

    def recoverable(self) -> tuple[QueueEntry, ...]:
        return self.operations.recoverable()

    def _existing_terminal(self, execution_id: UUID) -> RecordEnvelope[Any] | None:
        for envelope in self.results.records(RecordType.RUN):
            payload = envelope.decoded_payload()
            if str(payload.get("execution_id")) == str(execution_id):
                return envelope
        return None
