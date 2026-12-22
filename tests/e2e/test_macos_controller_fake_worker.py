from __future__ import annotations

import json
from decimal import Decimal
from uuid import uuid4

import pytest

from scbench.config import ExperimentConfiguration
from scbench.controller import (
    ControllerDiagnosticService,
    ControllerHostPair,
    DependencyObservation,
    EndpointObservation,
    PortableSourceFile,
    ProcessLaunchRequest,
    ProcessLaunchTarget,
    ProcessRoleDenied,
    SCIENTIFIC_PROCESS_ROLES,
    WorkerObservation,
    build_portable_snapshot,
    guard_controller_process_launch,
    verify_portable_snapshot_round_trip,
)
from scbench.core import (
    Arm,
    ExperimentalCondition,
    InteractiveLabel,
    PropertyLevel,
    Tool,
    Track,
    Unavailable,
    WorkerComparability,
)
from scbench.corpus import InMemoryTaskRegistry
from scbench.export import SnapshotExporter
from scbench.protocol import ParticipantService
from scbench.reports import ConditionSlice, EnvironmentIdentity, ReportRun, build_track_report
from scbench.reproduce import ReproductionWorkerSelector, derive_worker_requirements
from scbench.store import RecordType, check_integrity
from tests.corpus_helpers import make_configuration, task_data
from tests.task35_helpers import FakeAuthenticatedWorkerHarness
from tests.unit.test_config import configuration_data
from tests.unit.test_protocol_services import participant_data
from tests.unit.test_reproduction_workers import candidate, reproduction_plan_and_record


def controller_configuration() -> ExperimentConfiguration:
    data = configuration_data()
    data["controller"]["dependencies"] = [{
        "dependency_id": "git",
        "executable": "git",
        "version_arguments": ["--version"],
        "supported_version_pattern": r"git version 2\.",
        "required_for_operations": ["run-submit"],
    }]
    data["controller"]["service_endpoints"].append({
        "endpoint_id": "worker-1",
        "service_type": "execution-worker",
        "location_kind": "local_linux_service",
        "transport": "in-process-authenticated-worker",
        "endpoint_identity": "worker://local/one",
        "authenticated_peer_identity": "spiffe://scbench/worker-1",
        "credential_reference": {"reference_id": "temporary/task35/worker"},
    })
    data["controller"]["workers"] = [{
        "worker_id": "worker-1",
        "endpoint_id": "worker-1",
        "authenticated_peer_identity": "spiffe://scbench/worker-1",
        "supported_protocol_versions": ["worker-v1"],
        "linux_architecture": "x86_64",
        "required_image_platforms": ["linux/amd64"],
        "required_capabilities": ["execute"],
    }]
    return ExperimentConfiguration.model_validate(data)


def test_fake_worker_macos_controller_end_to_end(tmp_path, monkeypatch) -> None:
    """Requirements 49.2-49.7, 50.1-50.10 and 54.1-54.5."""

    configuration = controller_configuration()
    diagnostic = ControllerDiagnosticService(
        host_probe=lambda: ControllerHostPair(
            operating_system="Darwin", macos_release="14.0", architecture="arm64"
        ),
        dependency_probe=lambda _dependency: DependencyObservation(
            present=True, version_output="git version 2.47.0"
        ),
        endpoint_probe=lambda endpoint: EndpointObservation(
            reachable=True,
            authenticated_peer_identity=endpoint.authenticated_peer_identity,
        ),
        worker_probe=lambda worker: WorkerObservation(
            available=True,
            authenticated_peer_identity=worker.authenticated_peer_identity,
            protocol_version="worker-v1",
            operating_system="Linux",
            architecture="x86_64",
            image_platforms=frozenset({"linux/amd64"}),
            capabilities=frozenset({"execute"}),
        ),
    ).check(configuration)
    assert diagnostic.passed and diagnostic.no_run_started

    harness = FakeAuthenticatedWorkerHarness(terminal=True)
    corpus = InMemoryTaskRegistry(store=harness.results)
    registered = corpus.register_task(task_data(), make_configuration())
    participant = ParticipantService(
        harness.results, experience_minimum=0, experience_maximum=4
    ).submit(participant_data(), idempotency_key="task35-participant")
    assert registered.task_id == "task"
    assert participant.record_type == RecordType.PARTICIPANT_METADATA

    source = (
        PortableSourceFile(original_path="src/naïve.rs", content=b"\x00\xffsource\n"),
        PortableSourceFile(original_path="bin/run", content=b"#!/bin/sh\n", executable=True),
    )
    snapshot = build_portable_snapshot(source, configuration.controller.path_portability)
    assert verify_portable_snapshot_round_trip(
        snapshot.manifest, snapshot.files, configuration.controller.path_portability
    ).valid

    monkeypatch.setenv("PATH", "")
    for role in SCIENTIFIC_PROCESS_ROLES:
        with pytest.raises(ProcessRoleDenied):
            guard_controller_process_launch(ProcessLaunchRequest(
                process_role=role,
                executable_identity=f"unavailable-controller:{role.value}",
                target=ProcessLaunchTarget.CONTROLLER_HOST,
                controller_operating_system="Darwin",
            ))

    client, submitted = harness.dispatch()
    status = client.status(harness.execution_plan)
    evidence = client.retrieve_and_verify_evidence(harness.execution_plan)
    assert submitted.status.value == status.status.value == "succeeded"
    assert evidence.accepted and evidence.accepted_object_ids == ("task35-output",)
    assert len(harness.launches) == 1
    terminal = client.reconciler.append_terminal_record(
        harness.execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="task35-run-v1",
        payload={
            "execution_id": str(harness.execution_id),
            "worker_identity": harness.worker_identity,
            "detail_objects": {},
            "scientific_execution_host": "Linux",
        },
    )
    assert terminal.record_type == RecordType.RUN

    cancellable = FakeAuthenticatedWorkerHarness(terminal=False)
    cancel_client, submitted_running = cancellable.dispatch()
    assert submitted_running.status.value == "running"
    assert cancel_client.status(cancellable.execution_plan).status.value == "running"
    first_cancel = cancel_client.cancel(cancellable.execution_plan, "operator request")
    second_cancel = cancel_client.cancel(cancellable.execution_plan, "repeat")
    assert first_cancel.status == second_cancel.status
    assert len(cancellable.cancellations) == 1

    report_run = ReportRun(
        run_id=terminal.record_id,
        task_id="task",
        task_version="1",
        track=Track.SHARED_ALGORITHMS,
        tool=Tool.GNATPROVE,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        arm=Arm.NOVICE,
        interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
        numeric_metrics={"wall_time": Unavailable.with_value(Decimal("12"))},
        numeric_units={"wall_time": "milliseconds"},
        numeric_observation_units={"wall_time": "Run"},
        categorical_metrics={"outcome": "fully verified"},
        worker_identity=harness.worker_identity,
        hardware_class_id="task35-class",
        environment=EnvironmentIdentity(
            image_digest="sha256:task35",
            tool_version="fake-1",
            why3_version="fake-why3",
            worker_comparability=WorkerComparability.NATIVE_LINUX_COMPARABLE,
            worker_architecture="x86_64",
        ),
        configuration_version="study-1",
    )
    report = build_track_report(
        ConditionSlice(ExperimentalCondition.CONTROLLED, (report_run,)),
        track=Track.SHARED_ALGORITHMS,
        quantile_method="linear",
    )
    assert report.headline_tables[0].rows[0].panels

    exported = SnapshotExporter(harness.results).export(tmp_path / "export")
    document = json.loads(exported.json_path.read_text(encoding="utf-8"))
    assert document["record_counts"][RecordType.RUN.value] == 1
    assert exported.csv_paths
    integrity = check_integrity(harness.results)
    assert integrity.report.valid

    reproduction_plan, original = reproduction_plan_and_record()
    requirements = derive_worker_requirements(reproduction_plan, original)
    different_worker = candidate("worker-reproduction", requirements)
    selection = ReproductionWorkerSelector().select(
        reproduction_plan,
        original,
        (different_worker,),
        equivalent_worker_groups=(frozenset({"worker-original", "worker-reproduction"}),),
    )
    assert selection.selected_worker == different_worker
    assert selection.requirements.assigned_settings_hash == reproduction_plan.assigned_settings.settings_hash
    assert selection.worker_differences
