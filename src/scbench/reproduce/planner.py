"""Record-driven reproduction planning and complete dependency refusal."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from scbench.adapters.registry import AdapterRegistry
from scbench.archive.fs import ArtifactArchive
from scbench.archive.manifest import ArtifactManifest, ArtifactState
from scbench.config.lock import ConfigurationLock, ConfigurationRegistry
from scbench.config.models import ExperimentConfiguration, SolverDriverReference
from scbench.core import Hash, MutationKind, StrictModel, UtcInstant, canonical_payload_bytes, content_hash
from scbench.corpus.models import ConfigurationVersionReference, TaskVersion
from scbench.corpus.registry import ResultsStoreTaskRegistry
from scbench.mutation.query import rename_symbols, shuffle_assertions
from scbench.mutation.source import source_tree_hash
from scbench.run.models import (
    AssignedSettings,
    CheckFailure,
    CheckResult,
    CheckStatus,
    MutationReference,
    RecordedMutatedInput,
    RefusedRunRecord,
    RunKind,
    RunRecord,
    RunRecordReference,
    RunRequest,
    RunRequester,
)
from scbench.run.settings import resolve_assigned_settings
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore
from scbench.store.corrections import effective_record

REPRODUCTION_PLAN_HASH_DOMAIN = "reproduction-plan-v1"


class ArchivedSourceEntry(StrictModel):
    path: str = Field(min_length=1)
    content_hash: Hash
    byte_size: int = Field(ge=0)


class ReproductionInventory(StrictModel):
    """Exact immutable dependencies available to the reproduction worker.

    Inventory values come from archive/runtime probes. Empty collections mean
    unavailable; the planner never substitutes current configuration defaults.
    """

    image_manifest_digests: frozenset[str] = frozenset()
    solver_identities: frozenset[tuple[str, str, str]] = frozenset()
    driver_bundle_hashes: frozenset[str] = frozenset()
    adapter_package_hashes: frozenset[str] = frozenset()
    mutation_generator_versions: frozenset[str] = frozenset()


class MutationRegenerator(Protocol):
    def regenerate(
        self,
        descriptor: RecordedMutatedInput,
        mutation: MutationReference,
        *,
        base_run_id: str,
        adapter: Any,
        archive: ArtifactArchive,
    ) -> Hash: ...


class ArchivedMutationRegenerator:
    """Regenerate supported source/query mutants from archived base content."""

    @staticmethod
    def _read_verified(archive: ArtifactArchive, digest: Hash) -> bytes:
        with archive.open_object(digest) as source:
            data = source.read()
        actual = Hash.from_hex(hashlib.sha256(data).hexdigest())
        if actual != digest:
            raise ValueError(
                f"archived base hash mismatch: expected {digest.hex}, got {actual.hex}"
            )
        return data

    def regenerate(
        self,
        descriptor: RecordedMutatedInput,
        mutation: MutationReference,
        *,
        base_run_id: str,
        adapter: Any,
        archive: ArtifactArchive,
    ) -> Hash:
        if mutation.mutation_seed is None or mutation.generator_version is None:
            raise ValueError("mutation seed and generator version are required")
        try:
            kind = MutationKind(mutation.kind)
        except ValueError as error:
            raise ValueError(f"unknown mutation kind {mutation.kind!r}") from error
        base = self._read_verified(archive, descriptor.base_content_hash)
        if descriptor.input_kind == "solver-input":
            if kind == MutationKind.SOLVER_SYMBOL_RENAMING:
                result = rename_symbols(
                    base,
                    base_run_id=base_run_id,
                    seed=mutation.mutation_seed,
                    generator_version=mutation.generator_version,
                )
            elif kind == MutationKind.SOLVER_ASSERTION_SHUFFLING:
                result = shuffle_assertions(
                    base,
                    base_run_id=base_run_id,
                    seed=mutation.mutation_seed,
                    generator_version=mutation.generator_version,
                )
            else:
                raise ValueError(f"{kind.value} does not regenerate a Solver_Input")
            if result.content_hash is None:
                raise ValueError(result.reason or "query mutation produced no content hash")
            return result.content_hash
        if kind not in {
            MutationKind.SOURCE_IDENTIFIER_RENAMING,
            MutationKind.SOURCE_DECLARATION_REORDERING,
        }:
            raise ValueError(f"{kind.value} does not regenerate a source tree")
        try:
            decoded = json.loads(base)
            files = {str(path): str(content) for path, content in decoded.items()}
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError) as error:
            raise ValueError("archived source-tree base must be a JSON path-to-text object") from error
        result = adapter.generate_source_mutation(files, kind, mutation.mutation_seed)
        if result.generator_version != mutation.generator_version:
            raise ValueError(
                "mutation generator version mismatch: "
                f"recorded {mutation.generator_version}, loaded {result.generator_version}"
            )
        return source_tree_hash(result.files)


class ReproductionPlan(StrictModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    original_run_record_id: UUID
    applied_correction_ids: tuple[UUID, ...]
    request: RunRequest
    task: TaskVersion
    configuration: ExperimentConfiguration
    configuration_lock_hash: Hash
    source_snapshot: tuple[ArchivedSourceEntry, ...]
    image_manifest_digest: Hash
    image_index_digest: Hash | None = None
    solver_drivers: tuple[SolverDriverReference, ...]
    assigned_settings: AssignedSettings
    adapter_id: str
    adapter_version: str
    adapter_package_hash: Hash
    cold_run: bool
    expected_pre_start_values: dict[str, Any]
    plan_hash: Hash

    @classmethod
    def create(cls, **values: Any) -> "ReproductionPlan":
        values = dict(values)
        values.pop("plan_hash", None)

        def json_value(value: Any) -> Any:
            if isinstance(value, BaseModel):
                return value.model_dump(mode="json")
            if isinstance(value, dict):
                return {str(key): json_value(item) for key, item in value.items()}
            if isinstance(value, (list, tuple)):
                return [json_value(item) for item in value]
            if isinstance(value, (set, frozenset)):
                return sorted(json_value(item) for item in value)
            return value

        digest = Hash.from_hex(
            content_hash(
                REPRODUCTION_PLAN_HASH_DOMAIN,
                canonical_payload_bytes(json_value(values)),
            )
        )
        return cls(**values, plan_hash=digest)


@dataclass(frozen=True, slots=True)
class ReproductionPlanningOutcome:
    plan: ReproductionPlan | None
    refused_record: RefusedRunRecord | None
    refused_envelope: RecordEnvelope[Any] | None

    @property
    def refused(self) -> bool:
        return self.plan is None


def _now() -> UtcInstant:
    value = datetime.now(timezone.utc)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def _failure(code: str, message: str, **details: Any) -> CheckFailure:
    return CheckFailure(code=code, message=message, details=details)


def _available_value(value: Any) -> Any | None:
    return value.value if value is not None and value.state == "value" else None


class ReproductionPlanner:
    def __init__(
        self,
        *,
        results: ResultsStore,
        configurations: ConfigurationRegistry,
        tasks: ResultsStoreTaskRegistry,
        adapters: AdapterRegistry,
        archive: ArtifactArchive,
        inventory: ReproductionInventory,
        mutation_regenerator: MutationRegenerator | None = None,
    ) -> None:
        self.results = results
        self.configurations = configurations
        self.tasks = tasks
        self.adapters = adapters
        self.archive = archive
        self.inventory = inventory
        self.mutation_regenerator = mutation_regenerator or ArchivedMutationRegenerator()

    def plan(
        self,
        run_record_id: UUID | str,
        requester: RunRequester,
        *,
        request_id: UUID | None = None,
    ) -> ReproductionPlanningOutcome:
        identifier = UUID(str(run_record_id))
        request_identifier = request_id or uuid4()
        failures: list[CheckFailure] = []
        original_envelope: RecordEnvelope[Any] | None = None
        original: RunRecord | None = None
        corrections: tuple[UUID, ...] = ()
        try:
            candidate = self.results.get(identifier)
            if candidate.record_type not in {RecordType.RUN, RecordType.MUTATION_RUN}:
                raise TypeError(f"record is {candidate.record_type.value}, not a Run_Record")
            original_envelope = candidate
            corrected = effective_record(self.results, identifier)
            corrections = corrected.correction_ids
            original = RunRecord.model_validate(corrected.effective_payload)
        except (KeyError, TypeError, ValueError) as error:
            failures.append(
                _failure(
                    "original-run-unavailable",
                    f"Run_Record {identifier} is unavailable or invalid: {error}",
                    run_record_id=str(identifier),
                )
            )

        reference = RunRecordReference(
            record_id=identifier,
            content_hash=(
                original_envelope.content_hash
                if original_envelope is not None
                else Hash.from_hex("0" * 64)
            ),
        )
        request = RunRequest(
            request_id=request_identifier,
            requester=requester,
            run_kind=RunKind.REPRODUCTION,
            reproduction=reference,
        )
        if original is None:
            return self._refuse(request, None, failures)

        request = RunRequest(
            request_id=request_identifier,
            task_version=original.task_version,
            tool=original.tool,
            solution_commit=original.solution_commit,
            experimental_condition=original.experimental_condition,
            property_level=original.property_level,
            requester=requester,
            run_kind=RunKind.REPRODUCTION,
            reproduction=reference,
            is_solver_sweep=original.is_solver_sweep,
            base_run=original.request.base_run,
            mutation=original.request.mutation,
        )
        configuration_ref = original.configuration

        locked: ConfigurationLock | None = None
        configuration: ExperimentConfiguration | None = None
        try:
            locked = self.configurations.get_by_hash(configuration_ref.content_hash.hex)
            actual_lock_hash = Hash.from_hex(
                content_hash("experiment-configuration-v1", locked.lock_document)
            )
            if actual_lock_hash != configuration_ref.content_hash:
                raise ValueError(
                    f"configuration lock hash is {actual_lock_hash.hex}, expected {configuration_ref.content_hash.hex}"
                )
            configuration = ExperimentConfiguration.model_validate_json(locked.lock_document)
            if configuration.configuration_version != configuration_ref.version:
                raise ValueError("configuration lock version differs from Run_Record")
        except (KeyError, ValueError) as error:
            failures.append(
                _failure(
                    "configuration-lock-unavailable",
                    f"Recorded configuration lock is unavailable or invalid: {error}",
                    configuration_hash=configuration_ref.content_hash.hex,
                )
            )

        task: TaskVersion | None = None
        try:
            task = self.tasks.resolve_task_version(
                original.task_version.task_id, original.task_version.version
            )
            if original.task_version.content_hash is None:
                raise ValueError("Run_Record does not contain the Task content hash")
            if task.content_hash != original.task_version.content_hash:
                raise ValueError(
                    f"Task hash is {task.content_hash.hex}, expected {original.task_version.content_hash.hex}"
                )
        except (LookupError, ValueError) as error:
            failures.append(
                _failure(
                    "task-version-unavailable",
                    f"Recorded Task version is unavailable or mismatched: {error}",
                    task_id=original.task_version.task_id,
                    task_version=original.task_version.version,
                )
            )

        assigned_resolution = resolve_assigned_settings(
            request,
            configuration if configuration is not None else self._minimal_configuration_failure(),
            corrected_original_run=original,
            task_version=task,
        )
        failures.extend(assigned_resolution.errors)
        assigned = assigned_resolution.settings

        source_snapshot = self._resolve_source_snapshot(original, failures)
        image_digest = None
        image_index = None
        if original.environment is None:
            failures.append(_failure("environment-missing", "Run_Record has no Environment_Record"))
        else:
            image_digest = _available_value(original.environment.image_manifest_digest)
            image_index = _available_value(original.environment.image_index_digest)
            if image_digest is None:
                failures.append(
                    _failure("image-digest-missing", "Run_Record has no platform image manifest digest")
                )
            elif image_digest.hex not in self.inventory.image_manifest_digests:
                failures.append(
                    _failure(
                        "image-unavailable",
                        f"Container image {image_digest.hex} is unavailable",
                        expected_digest=image_digest.hex,
                    )
                )

        drivers: list[SolverDriverReference] = []
        adapter_id = adapter_version = None
        adapter_package_hash = None
        adapter = None
        if configuration is not None:
            pin = configuration.tools.get(original.tool)
            if pin is None:
                failures.append(_failure("tool-pin-missing", "Recorded configuration lock has no Tool pin"))
            else:
                adapter_id = pin.adapter_id
                adapter_pin = configuration.adapters.get(adapter_id)
                if adapter_pin is None:
                    failures.append(_failure("adapter-pin-missing", f"Adapter pin {adapter_id!r} is missing"))
                else:
                    adapter_version = adapter_pin.adapter_version
                    adapter_package_hash = adapter_pin.package_hash
                    if adapter_package_hash.hex not in self.inventory.adapter_package_hashes:
                        failures.append(
                            _failure(
                                "adapter-unavailable",
                                f"Adapter package {adapter_package_hash.hex} is unavailable",
                                adapter_id=adapter_id,
                            )
                        )
                    adapter = self.adapters.resolve_adapter(
                        original.tool, pin.tool_version, adapter_version
                    )
                    if adapter is None:
                        failures.append(
                            _failure(
                                "adapter-unregistered",
                                f"Recorded adapter {adapter_id} {adapter_version} is not registered",
                            )
                        )
                solver_names = tuple(original.assigned_settings.prover_settings.solvers)
                for solver in solver_names:
                    matches = [
                        driver
                        for driver in configuration.solvers.drivers
                        if driver.tool == original.tool
                        and driver.tool_version == pin.tool_version
                        and driver.solver == solver
                    ]
                    if len(matches) != 1:
                        failures.append(
                            _failure(
                                "solver-driver-missing",
                                f"No unique recorded Solver driver for {solver!r}",
                                solver=solver,
                                count=len(matches),
                            )
                        )
                    else:
                        driver = matches[0]
                        drivers.append(driver)
                        if driver.bundle_hash.hex not in self.inventory.driver_bundle_hashes:
                            failures.append(
                                _failure(
                                    "solver-driver-unavailable",
                                    f"Solver driver bundle {driver.bundle_hash.hex} is unavailable",
                                    solver=solver,
                                )
                            )

        for name, identity in sorted(original.assigned_settings.solver_identities.items()):
            key = (name, identity.executable_hash.hex, identity.runtime_closure_hash.hex)
            if key not in self.inventory.solver_identities:
                failures.append(
                    _failure(
                        "solver-identity-unavailable",
                        f"Recorded Solver executable/closure for {name!r} is unavailable",
                        solver=name,
                        executable_hash=identity.executable_hash.hex,
                        runtime_closure_hash=identity.runtime_closure_hash.hex,
                    )
                )

        if original.request.run_kind == RunKind.MUTATION:
            self._check_mutation(original, adapter, failures)

        if failures:
            return self._refuse(request, configuration_ref, failures)
        assert all(
            value is not None
            for value in (
                locked,
                configuration,
                task,
                assigned,
                image_digest,
                adapter_id,
                adapter_version,
                adapter_package_hash,
            )
        )
        expected = {
            "tool": original.tool.value,
            "condition": original.experimental_condition.value,
            "property_level": original.property_level.value,
            "solution_commit": original.solution_commit,
            "task_content_hash": original.task_version.content_hash.hex,
            "image_manifest_digest": image_digest.hex,
            "image_index_digest": image_index.hex if image_index is not None else None,
            "assigned_settings": assigned.model_dump(mode="json"),
            "solver_identities": {
                name: identity.model_dump(mode="json")
                for name, identity in sorted(original.assigned_settings.solver_identities.items())
            },
            "solver_drivers": [item.model_dump(mode="json") for item in drivers],
            "hardware_attributes_for_comparison": (
                {
                    name: value.model_dump(mode="json")
                    for name, value in original.environment.hardware_attributes.items()
                }
                if original.environment is not None
                else {}
            ),
            "proof_cache_state_for_comparison": original.execution_evidence.proof_cache_state.value,
        }
        return ReproductionPlanningOutcome(
            plan=ReproductionPlan.create(
                original_run_record_id=identifier,
                applied_correction_ids=corrections,
                request=request,
                task=task,
                configuration=configuration,
                configuration_lock_hash=locked.configuration_hash,
                source_snapshot=source_snapshot,
                image_manifest_digest=image_digest,
                image_index_digest=image_index,
                solver_drivers=tuple(sorted(drivers, key=lambda item: item.solver)),
                assigned_settings=assigned,
                adapter_id=adapter_id,
                adapter_version=adapter_version,
                adapter_package_hash=adapter_package_hash,
                cold_run=True,
                expected_pre_start_values=expected,
            ),
            refused_record=None,
            refused_envelope=None,
        )

    def _resolve_source_snapshot(
        self, original: RunRecord, failures: list[CheckFailure]
    ) -> tuple[ArchivedSourceEntry, ...]:
        evidence_ref = original.execution_evidence.artifact_manifest_ref
        if evidence_ref is None or evidence_ref.artifact_hash is None:
            failures.append(_failure("artifact-manifest-missing", "Run_Record has no artifact manifest hash"))
            return ()
        try:
            raw = self.archive.read_manifest(str(original.execution_id))
            actual = Hash.from_hex(hashlib.sha256(raw).hexdigest())
            if actual != evidence_ref.artifact_hash:
                raise ValueError(
                    f"manifest hash is {actual.hex}, expected {evidence_ref.artifact_hash.hex}"
                )
            manifest = ArtifactManifest.model_validate_json(raw)
        except (OSError, ValueError) as error:
            failures.append(
                _failure("artifact-manifest-unavailable", f"Artifact manifest is unavailable or invalid: {error}")
            )
            return ()
        if manifest.solution_commit_hash != original.solution_commit:
            failures.append(
                _failure(
                    "source-commit-mismatch",
                    "Archived source manifest commit differs from Run_Record",
                    recorded=original.solution_commit,
                    archived=manifest.solution_commit_hash,
                )
            )
        entries: list[ArchivedSourceEntry] = []
        for entry in manifest.entries:
            # Only source-snapshot objects were consumed by the recorded Run.
            # Generated proof/log artifacts are outputs and are not prerequisites
            # for re-execution (mutation base objects are checked separately).
            if entry.logical_kind != "Solution":
                continue
            if entry.state != ArtifactState.OBSERVED or entry.content_hash is None:
                failures.append(
                    _failure(
                        "source-snapshot-unavailable",
                        f"Required source {entry.run_relative_path or entry.logical_kind!r} is missing",
                    )
                )
                continue
            try:
                with self.archive.open_object(entry.content_hash) as source:
                    data = source.read()
                actual = Hash.from_hex(hashlib.sha256(data).hexdigest())
                if actual != entry.content_hash or len(data) != entry.byte_size:
                    raise ValueError("content hash or byte size differs")
            except (OSError, ValueError) as error:
                failures.append(
                    _failure(
                        "raw-artifact-unavailable",
                        f"Archived artifact {entry.run_relative_path!r} is unavailable: {error}",
                        artifact_hash=entry.content_hash.hex,
                    )
                )
                continue
            if entry.logical_kind == "Solution" and entry.run_relative_path is not None:
                entries.append(
                    ArchivedSourceEntry(
                        path=entry.run_relative_path.removeprefix("solution/"),
                        content_hash=entry.content_hash,
                        byte_size=entry.byte_size or 0,
                    )
                )
        if not entries:
            failures.append(_failure("source-snapshot-unavailable", "Archived source snapshot is empty or unavailable"))
        return tuple(sorted(entries, key=lambda item: item.path))

    def _check_mutation(
        self, original: RunRecord, adapter: Any, failures: list[CheckFailure]
    ) -> None:
        mutation = original.request.mutation
        base = original.request.base_run
        if mutation is None or base is None:
            failures.append(
                _failure("mutation-metadata-missing", "Mutation_Run lacks Base_Run or Mutation metadata")
            )
            return
        if mutation.mutation_seed is None:
            failures.append(_failure("mutation-seed-missing", "Mutation_Run lacks its mutation seed"))
        if not mutation.generator_version:
            failures.append(
                _failure("mutation-generator-missing", "Mutation_Run lacks its generator version")
            )
        elif mutation.generator_version not in self.inventory.mutation_generator_versions:
            failures.append(
                _failure(
                    "mutation-generator-unavailable",
                    f"Mutation generator {mutation.generator_version!r} is unavailable",
                )
            )
        if not mutation.mutated_inputs:
            failures.append(
                _failure("mutated-input-hashes-missing", "Mutation_Run records no mutated input hashes")
            )
        if adapter is None or mutation.mutation_seed is None or not mutation.generator_version:
            return
        for descriptor in mutation.mutated_inputs:
            try:
                regenerated = self.mutation_regenerator.regenerate(
                    descriptor,
                    mutation,
                    base_run_id=str(base.record_id),
                    adapter=adapter,
                    archive=self.archive,
                )
            except Exception as error:
                failures.append(
                    _failure(
                        "mutation-regeneration-failed",
                        f"Could not regenerate mutated input {descriptor.input_id!r}: {error}",
                        input_id=descriptor.input_id,
                    )
                )
                continue
            if regenerated != descriptor.recorded_content_hash:
                failures.append(
                    _failure(
                        "mutation-hash-mismatch",
                        f"Regenerated mutated input {descriptor.input_id!r} does not match",
                        input_id=descriptor.input_id,
                        recorded_hash=descriptor.recorded_content_hash.hex,
                        regenerated_hash=regenerated.hex,
                    )
                )

    def _refuse(
        self,
        request: RunRequest,
        configuration: ConfigurationVersionReference | None,
        failures: list[CheckFailure],
    ) -> ReproductionPlanningOutcome:
        instant = _now()
        check = CheckResult(
            check_name="reproduction-dependencies",
            status=CheckStatus.FAILED,
            reasons=tuple(failures),
            started_at=instant,
            ended_at=instant,
        )
        record = RefusedRunRecord(
            request=request,
            refused_at=instant,
            configuration=configuration,
            failed_checks=(check,),
            blocked_checks=(),
            valid_experimental_condition=request.valid_condition(),
        )
        envelope = self.results.append(
            RecordType.REFUSED_RUN,
            "refused-run-record-v1",
            record,
            idempotency_key=f"reproduction-request:{request.request_id}",
        )
        return ReproductionPlanningOutcome(None, record, envelope)

    @staticmethod
    def _minimal_configuration_failure() -> ExperimentConfiguration:
        # Settings resolution for a reproduction never reads configuration. A
        # typed value is needed only because the shared resolver has one API.
        return ExperimentConfiguration.model_construct(configuration_version="unavailable")
