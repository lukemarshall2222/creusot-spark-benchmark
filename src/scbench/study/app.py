"""Concrete durable application factory for study commands and services."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
from pydantic import Field

from scbench.adapters import AdapterRegistry
from scbench.archive import ArtifactManifest, ArtifactManifestRef
from scbench.cli.services import (
    CommandResult,
    ReproductionCommandResult,
    ReproductionState,
    ServiceConfigurationError,
)
from scbench.config import (
    ServiceType,
    lock_experiment_configuration,
    load_experiment_configuration,
)
from scbench.config.lock import ResultsStoreConfigurationRegistry
from scbench.controller.diagnostics import (
    ControllerDiagnosticService,
    EndpointObservation,
    WorkerObservation,
)
from scbench.core import Hash, StrictModel, UtcInstant
from scbench.corpus import ResultsStoreTaskRegistry
from scbench.execution import ExecutionEngine, PodmanRuntime
from scbench.export import SnapshotExporter
from scbench.gates import default_gate_registry
from scbench.metrics.service import derive_run_track_metrics, load_effective_run_metric_input
from scbench.ops import OperationState
from scbench.reports import build_track_report
from scbench.reproduce import ReproductionInventory, ReproductionPlanner
from scbench.run import RunOrchestrator
from scbench.run.models import RequesterKind, RunRequester
from scbench.store import RecordType, check_integrity
from scbench.study.backup import BackupRestoreService
from scbench.study.configuration import StudyConfigBuilder
from scbench.study.decisions import DecisionLedgerService
from scbench.study.profile import StudyProfileAdapter
from scbench.study.vertical_slice import AutomatedSpecificationChecker
from scbench.study.runtime import (
    ComposeManager,
    LazyFilesystemArchive,
    LazyPostgreSQLOperationsStore,
    LazyPostgreSQLResultsStore,
    MigrationRunner,
    PrerequisiteUnavailable,
    StudySettings,
    open_authenticated_tls_socket,
)
from scbench.worker import (
    WORKER_PROTOCOL_VERSION,
    AuthenticatedPeer,
    CapabilityRequest,
    CapabilityResponse,
    SocketWorkerTransport,
)


class ServiceStatus(StrictModel):
    postgres_reachable: bool
    postgres_server_version: int | None = None
    schema_versions: dict[str, int] = Field(default_factory=dict)
    archive_ready: bool
    worker_configured: bool
    worker_reachable: bool
    blockers: tuple[str, ...] = ()


class CapabilityLifecycleStatus(StrictModel):
    execution_id: UUID
    state: str
    worker_identity: str | None = None
    capability: CapabilityResponse | None = None
    terminal_record_id: UUID | None = None


class ConfiguredWorkerClient:
    """Concrete mTLS worker capability client; absence remains an exact blocker."""

    def __init__(self, settings: StudySettings) -> None:
        self.settings = settings
        # Wall-clock milliseconds remain increasing across short-lived CLI
        # processes while the worker durably rejects replayed sequences.
        self._sequence = int(time.time() * 1_000)

    def inspect_capability(self) -> CapabilityResponse:
        if not self.settings.worker_configured:
            raise PrerequisiteUnavailable(
                "authenticated Linux worker is not configured; set the SCBENCH_WORKER_* endpoint, TLS reference, and identity variables"
            )
        assert self.settings.controller_identity is not None
        assert self.settings.worker_identity is not None
        self._sequence += 1
        transport = SocketWorkerTransport(lambda: open_authenticated_tls_socket(self.settings))
        peer = AuthenticatedPeer(
            identity=self.settings.worker_identity,
            mechanism="mutual-tls",
            issuer_reference=str(self.settings.worker_ca_file),
            credential_rotation_reference="environment-managed-worker-certificate",
            revocation_policy_reference="system-and-configured-ca-policy",
        )
        response = transport.capability(
            CapabilityRequest(
                controller_identity=self.settings.controller_identity,
                worker_identity=self.settings.worker_identity,
                offered_protocol_versions=(WORKER_PROTOCOL_VERSION,),
                request_sequence=self._sequence,
                sent_at=_now(),
            ),
            peer,
        )
        if response.worker_identity != self.settings.worker_identity:
            raise RuntimeError("worker capability response identity differs from authenticated endpoint")
        if response.operating_system != "Linux":
            raise RuntimeError("configured Execution Worker did not report Linux")
        return response


class CapabilityLifecycleService:
    """Persist a harmless capability query lifecycle without launching a tool."""

    def __init__(self, operations: Any, results: Any, worker: ConfiguredWorkerClient) -> None:
        self.operations = operations
        self.results = results
        self.worker = worker

    def submit(self) -> CapabilityLifecycleStatus:
        execution_id = uuid4()
        entry = self.operations.enqueue(
            execution_id,
            {"operation": "harmless-worker-capability", "launches_tool": False},
            idempotency_key=f"wireup-capability:{execution_id}",
        )
        return CapabilityLifecycleStatus(execution_id=execution_id, state=entry.state.value)

    def status(self, execution_id: UUID | str) -> CapabilityLifecycleStatus:
        identifier = UUID(str(execution_id))
        entry = self.operations.get(identifier)
        if entry.state == OperationState.TERMINAL:
            return CapabilityLifecycleStatus(
                execution_id=identifier,
                state=entry.state.value,
                terminal_record_id=entry.terminal_record_id,
            )
        capability = self.worker.inspect_capability()
        if entry.state == OperationState.QUEUED:
            entry = self.operations.transition(
                identifier,
                OperationState.RUNNING,
                "worker-capability-observed",
                capability.model_dump(mode="json"),
            )
        return CapabilityLifecycleStatus(
            execution_id=identifier,
            state=entry.state.value,
            worker_identity=capability.worker_identity,
            capability=capability,
        )

    def cancel(self, execution_id: UUID | str) -> CapabilityLifecycleStatus:
        identifier = UUID(str(execution_id))
        entry = self.operations.get(identifier)
        if entry.state == OperationState.TERMINAL:
            return CapabilityLifecycleStatus(
                execution_id=identifier,
                state=entry.state.value,
                terminal_record_id=entry.terminal_record_id,
            )
        if entry.state != OperationState.FINALIZING:
            entry = self.operations.transition(
                identifier,
                OperationState.FINALIZING,
                "capability-cancellation-requested",
                {"launches_tool": False},
            )
        record = self.results.append(
            RecordType.AUDIT,
            "wireup-capability-lifecycle-v1",
            {
                "execution_id": str(identifier),
                "operation": "harmless-worker-capability",
                "state": "cancelled",
                "launches_tool": False,
                "real_tool_evidence": False,
                "cancelled_at": _now(),
            },
            idempotency_key=f"wireup-capability-cancel:{identifier}",
        )
        terminal = self.operations.finalize(identifier, record.record_id)
        return CapabilityLifecycleStatus(
            execution_id=identifier,
            state=terminal.state.value,
            terminal_record_id=record.record_id,
        )


@dataclass(frozen=True, slots=True)
class MetricServices:
    load_effective_run: Any = load_effective_run_metric_input
    derive_run_metrics: Any = derive_run_track_metrics


@dataclass(frozen=True, slots=True)
class ReportServices:
    build_track: Any = build_track_report


class IntegrityService:
    def __init__(self, results: Any, archive: Any) -> None:
        self.results = results
        self.archive = archive

    def check(self) -> Any:
        manifest_refs: list[ArtifactManifestRef] = []
        manifests_root = self.archive.root / "manifests"
        if manifests_root.is_dir():
            for path in sorted(manifests_root.glob("*.canonical.json")):
                content = path.read_bytes()
                manifest = ArtifactManifest.model_validate_json(content)
                import hashlib

                manifest_refs.append(
                    ArtifactManifestRef(
                        run_id=manifest.run_id,
                        byte_size=len(content),
                        content_hash=Hash.from_hex(hashlib.sha256(content).hexdigest()),
                    )
                )
        return check_integrity(
            self.results,
            archive=self.archive,
            artifact_manifest_refs=tuple(manifest_refs),
        )


class StudyServices:
    """One concrete graph for CLI, orchestration, diagnostics, and study lifecycle."""

    def __init__(self, settings: StudySettings) -> None:
        self.settings = settings
        source_root = Path(__file__).resolve().parents[1]
        self.results_store = LazyPostgreSQLResultsStore(settings.postgres_dsn)
        self.operations_store = LazyPostgreSQLOperationsStore(settings.postgres_dsn)
        self.archive = LazyFilesystemArchive(settings.archive_root, audit_store=self.results_store)
        self.configuration_registry = ResultsStoreConfigurationRegistry(self.results_store)
        self.corpus_registry = ResultsStoreTaskRegistry(self.results_store)
        self.adapter_registry = AdapterRegistry()
        self.worker_client = ConfiguredWorkerClient(settings)
        self.worker_router = CapabilityLifecycleService(
            self.operations_store, self.results_store, self.worker_client
        )
        self.gates = default_gate_registry()
        self.orchestrator = RunOrchestrator(
            engine=ExecutionEngine(PodmanRuntime(settings.container_runtime)),
            operations=self.operations_store,
            results=self.results_store,
            archive=self.archive,
            gates=self.gates,
        )
        self.metrics = MetricServices()
        self.reports = ReportServices()
        self.exporter = SnapshotExporter(self.results_store, archive=self.archive)
        self.integrity = IntegrityService(self.results_store, self.archive)
        self.reproduction_planner = ReproductionPlanner(
            results=self.results_store,
            configurations=self.configuration_registry,
            tasks=self.corpus_registry,
            adapters=self.adapter_registry,
            archive=self.archive,
            inventory=ReproductionInventory(),
        )
        self.decision_ledger_service = DecisionLedgerService()
        self.study_config_builder = StudyConfigBuilder()
        self.automated_specification_checker = AutomatedSpecificationChecker()
        self.study_profile_adapter_type = StudyProfileAdapter
        self.migrations = MigrationRunner(settings.postgres_admin_dsn, source_root)
        self.compose = ComposeManager(settings)
        self.backup_restore = BackupRestoreService(
            admin_dsn=settings.postgres_admin_dsn,
            results=self.results_store,
            archive_root=settings.archive_root,
            source_root=source_root,
        )

    def close(self) -> None:
        self.operations_store.close()
        self.results_store.close()

    def initialize(self) -> dict[str, object]:
        versions = self.migrations.apply()
        self.archive.initialize()
        self.settings.state_root.mkdir(parents=True, exist_ok=True)
        self.settings.export_root.mkdir(parents=True, exist_ok=True)
        return {
            "schema_versions": versions,
            "archive_root": str(self.settings.archive_root),
            "endpoint_identities": {
                "results_store": self.settings.results_endpoint_identity,
                "archive": self.settings.archive_endpoint_identity,
            },
        }

    def service_status(self) -> ServiceStatus:
        blockers: list[str] = []
        postgres_reachable = False
        version: int | None = None
        versions: dict[str, int] = {}
        try:
            with psycopg.connect(self.settings.postgres_dsn, autocommit=True, connect_timeout=5) as connection:
                version = connection.info.server_version
                postgres_reachable = True
            versions = self.migrations.verify()
        except Exception as error:
            blockers.append(f"postgresql-18-or-schema: {type(error).__name__}: {error}")
        archive_ready = self.settings.archive_root.is_dir() and os_access_writable(self.settings.archive_root)
        if not archive_ready:
            blockers.append(f"filesystem-archive-not-ready: {self.settings.archive_root}")
        worker_reachable = False
        if self.settings.worker_configured:
            try:
                self.worker_client.inspect_capability()
                worker_reachable = True
            except Exception as error:
                blockers.append(f"authenticated-linux-worker: {type(error).__name__}: {error}")
        else:
            blockers.append("authenticated-linux-worker: SCBENCH_WORKER_* configuration is absent")
        return ServiceStatus(
            postgres_reachable=postgres_reachable,
            postgres_server_version=version,
            schema_versions=versions,
            archive_ready=archive_ready,
            worker_configured=self.settings.worker_configured,
            worker_reachable=worker_reachable,
            blockers=tuple(blockers),
        )

    # Existing CLI service interface.
    def diagnose_controller(self, document: Path) -> Any:
        loaded = load_experiment_configuration(document.read_bytes())
        if not loaded.ok or loaded.configuration is None:
            raise ValueError("invalid Experiment Configuration: " + "; ".join(error.message for error in loaded.errors))

        def endpoint_probe(endpoint: Any) -> EndpointObservation:
            try:
                if endpoint.service_type == ServiceType.RESULTS_STORE:
                    self.results_store.records()
                    identity = self.settings.results_endpoint_identity
                else:
                    self.archive.initialize()
                    identity = self.settings.archive_endpoint_identity
                return EndpointObservation(
                    reachable=True,
                    authenticated_peer_identity=identity,
                    detail=f"configured endpoint {endpoint.endpoint_id}",
                )
            except Exception as error:
                return EndpointObservation(reachable=False, detail=str(error))

        def worker_probe(_worker: Any) -> WorkerObservation:
            try:
                capability = self.worker_client.inspect_capability()
                names = {
                    name
                    for name, enabled in capability.capabilities.model_dump(mode="python").items()
                    if enabled is True
                }
                return WorkerObservation(
                    available=True,
                    authenticated_peer_identity=capability.worker_identity,
                    protocol_version=capability.selected_protocol_version,
                    operating_system=capability.operating_system,
                    architecture=capability.architecture,
                    image_platforms=capability.supported_image_platforms,
                    capabilities=frozenset(names),
                )
            except Exception as error:
                return WorkerObservation(available=False, detail=str(error))

        return ControllerDiagnosticService(
            endpoint_probe=endpoint_probe,
            worker_probe=worker_probe,
        ).check(loaded.configuration)

    def initialize_corpus(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("corpus initialization belongs to Task 6 and is not available in Wire Up")

    def register_configuration(self, document: Path) -> CommandResult:
        locked = lock_experiment_configuration(document.read_bytes(), self.configuration_registry)
        return CommandResult(
            message=f"registered configuration {locked.configuration_version} ({locked.configuration_hash.hex})",
            payload={"configuration_hash": locked.configuration_hash.hex},
        )

    def register_task(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("Task registration requires an explicit registered configuration association")

    def submit_protocol_record(self, document: Path) -> CommandResult:
        payload = json.loads(document.read_text(encoding="utf-8"))
        record_type = RecordType(payload.pop("record_type"))
        schema_version = str(payload.pop("schema_version"))
        idempotency_key = str(payload.pop("idempotency_key"))
        record = self.results_store.append(
            record_type, schema_version, payload, idempotency_key=idempotency_key
        )
        return CommandResult(message=f"stored {record.record_type.value} {record.record_id}")

    def cancel_run(self, run_id: str) -> CommandResult:
        result = self.worker_router.cancel(run_id)
        return CommandResult(
            message=f"capability lifecycle {result.execution_id} cancelled and persisted",
            payload=result.model_dump(mode="json"),
        )

    def run_status(self, run_id: str) -> CommandResult:
        result = self.worker_router.status(run_id)
        return CommandResult(
            message=f"capability lifecycle {result.execution_id}: {result.state}",
            payload=result.model_dump(mode="json"),
        )

    def inspect_record(self, record_id: str) -> CommandResult:
        record = self.results_store.get(record_id)
        return CommandResult(
            message=f"{record.record_type.value} {record.record_id} sequence={record.write_sequence}",
            payload=record.model_dump(mode="json"),
        )

    def submit_sign_off(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("Study_Profile replaces reviewer Sign_Off with Task 5 automated checks")

    def register_participant(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("Study_Profile disables Participant registration")

    def create_assignment(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("Study_Profile disables assignments")

    def request_run(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("scientific Run submission requires Task 4 real-tool capabilities")

    request_solver_sweep = request_run
    request_mutation = request_run
    request_change = request_run
    request_performance = request_run

    def check_integrity(self) -> CommandResult:
        result = self.integrity.check()
        return CommandResult(
            message=f"integrity {'passed' if result.report.valid else 'failed'} for {result.report.records_checked} records",
            payload=result.model_dump(mode="json"),
        )

    def build_report(self, _document: Path) -> CommandResult:
        raise ServiceConfigurationError("report input selection is introduced after Main Study execution")

    def export_snapshot(self, document: Path) -> CommandResult:
        payload = json.loads(document.read_text(encoding="utf-8"))
        destination = Path(str(payload["destination"]))
        if not destination.is_absolute():
            destination = self.settings.export_root / destination
        result = self.exporter.export(destination)
        return CommandResult(
            message=f"exported snapshot through sequence {result.snapshot_highest_sequence} to {result.destination}",
            payload={"destination": str(result.destination)},
        )

    def reproduce(self, run_id: str, requester: str) -> ReproductionCommandResult:
        outcome = self.reproduction_planner.plan(
            run_id,
            RunRequester(kind=RequesterKind.EXPERIMENTER, identifier=requester),
        )
        if outcome.refused:
            assert outcome.refused_envelope is not None
            return ReproductionCommandResult(
                message=f"reproduction refused and recorded as {outcome.refused_envelope.record_id}",
                state=ReproductionState.REFUSED,
                record_id=str(outcome.refused_envelope.record_id),
            )
        raise ServiceConfigurationError(
            "reproduction execution requires Task 4 pinned adapter and authenticated worker inventory"
        )


def _now() -> UtcInstant:
    value = datetime.now(timezone.utc)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def os_access_writable(path: Path) -> bool:
    import os

    return os.access(path, os.W_OK)


def create_services(settings: StudySettings | None = None) -> StudyServices:
    """Build the concrete graph without connecting, migrating, or creating paths."""

    return StudyServices(settings or StudySettings.from_environment())
