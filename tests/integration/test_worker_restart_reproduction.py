from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from scbench.config import RequestReplayMode
from scbench.core import UtcInstant
from scbench.store import RecordType
from scbench.worker import (
    LocalMachineInspection,
    LocalPreflightRequest,
    LocalWorkerPreflightService,
    ProbeOutcome,
    ReconcileResponse,
    WorkerStatus,
)
from tests.task35_helpers import FakeAuthenticatedWorkerHarness
from tests.unit.test_reproduction_workers import candidate, reproduction_plan_and_record
from tests.worker_helpers import raw_hash
from scbench.reproduce import ReproductionWorkerSelector, derive_worker_requirements


class RestartProbeBackend:
    def __init__(self) -> None:
        self.calls = 0

    def probe(self, kind, request):
        self.calls += 1
        return ProbeOutcome(
            functional_passed=True,
            timing_passed=True,
            observed={"kind": kind.value, "machine": request.machine_name},
        )


def _inspection(token: str) -> LocalMachineInspection:
    return LocalMachineInspection(
        machine_name="task35-local",
        state="running",
        provider_name="podman-machine",
        provider_version="5.4.0",
        virtualization_mode="applehv",
        allocated_cpu_count=2,
        allocated_memory_bytes=2 * 1024**3,
        guest_kernel="Linux 6.12",
        guest_architecture="x86_64",
        shared_filesystem_mode="virtiofs",
        supported_image_platforms=frozenset({"linux/amd64"}),
        availability_token=token,
    )


def _preflight_request() -> LocalPreflightRequest:
    return LocalPreflightRequest(
        machine_name="task35-local",
        worker_identity="spiffe://scbench/worker-1",
        requested_image_platform="linux/amd64",
        image_reference="example.invalid/tool@sha256:" + "a" * 64,
        shared_host_path="/Users/task35",
        expected_cpu_count=2,
        expected_memory_bytes=2 * 1024**3,
    )


def test_local_restart_remote_interruption_reconcile_once_and_reject_corruption() -> None:
    """Requirements 53.3-53.8 across restart, reconnect, and finalization."""

    backend = RestartProbeBackend()
    preflight = LocalWorkerPreflightService(backend)
    first = preflight.ensure(_inspection("generation-1"), _preflight_request())
    cached = preflight.ensure(_inspection("generation-1"), _preflight_request())
    restarted = preflight.ensure(_inspection("generation-2"), _preflight_request())
    assert first is cached and restarted is not first
    assert backend.calls == 2 * len(first.results)

    harness = FakeAuthenticatedWorkerHarness(
        terminal=False,
        replay_mode=RequestReplayMode.NONCE,
    )
    original_client, submitted = harness.dispatch(socket_transport=True)
    assert submitted.status == WorkerStatus.RUNNING
    original_client.mark_interrupted(harness.execution_plan, reason="local worker restart")
    assert not original_client.replacement_dispatch_allowed(harness.execution_plan)

    reconnected = harness.client(socket_transport=True)
    resumed = reconnected.reconcile(harness.execution_plan)
    assert resumed.status == WorkerStatus.RUNNING
    assert not reconnected.replacement_dispatch_allowed(harness.execution_plan)
    cancelled = reconnected.cancel(harness.execution_plan, "connection restored; cancel")
    assert cancelled.status == WorkerStatus.CANCELLED
    verified = reconnected.retrieve_and_verify_evidence(harness.execution_plan)
    assert verified.accepted

    first_record = reconnected.reconciler.append_terminal_record(
        harness.execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="task35-recovered-run-v1",
        payload={"execution_id": str(harness.execution_id), "detail_objects": {}},
    )
    repeated_record = reconnected.reconciler.append_terminal_record(
        harness.execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="task35-recovered-run-v1",
        payload={"execution_id": str(harness.execution_id), "detail_objects": {}},
    )
    assert first_record.record_id == repeated_record.record_id
    assert len(harness.results.records(RecordType.RUN)) == 1

    heartbeat = UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))
    incompatible = ReconcileResponse(
        worker_identity=harness.worker_identity,
        worker_execution_id=harness.execution_plan.worker_execution_id,
        plan_hash=harness.execution_plan.plan_hash,
        status=WorkerStatus.FAILED,
        heartbeat_sequence=cancelled.heartbeat_sequence + 1,
        heartbeat_at=heartbeat,
        terminal_evidence_digest=raw_hash(b"conflicting terminal evidence"),
        compatible_execution_found=True,
    )
    conflict = reconnected.reconciler.accept(
        incompatible, source_endpoint_id="remote-worker-interrupted"
    )
    wrong_plan = incompatible.model_copy(update={
        "plan_hash": raw_hash(b"different immutable plan"),
        "status": WorkerStatus.CANCELLED,
    })
    plan_conflict = reconnected.reconciler.accept(
        wrong_plan, source_endpoint_id="remote-worker-interrupted"
    )
    assert conflict.decision.value == plan_conflict.decision.value == "conflict"
    assert len(harness.results.records(RecordType.RUN)) == 1
    assert len(harness.results.records(RecordType.AUDIT)) == 2

    corrupted = FakeAuthenticatedWorkerHarness(terminal=True)
    corrupt_client, _ = corrupted.dispatch()
    corrupt_client.output_object_loader = lambda _object_id: b"corrupted after transport"
    rejected = corrupt_client.retrieve_and_verify_evidence(corrupted.execution_plan)
    assert not rejected.accepted
    assert rejected.absent_object_ids == ("task35-output",)
    assert {failure.code for failure in rejected.failures} == {
        "output-object-transport-mismatch"
    }


def test_reproduction_uses_recorded_settings_on_different_compatible_worker() -> None:
    """Requirements 54.1-54.6, including timing pairing and refusal evidence."""

    reproduction_plan, original = reproduction_plan_and_record()
    requirements = derive_worker_requirements(reproduction_plan, original)
    selected = candidate("worker-different", requirements)
    incompatible = candidate("worker-missing-capability", requirements, compatible=False)
    selection = ReproductionWorkerSelector().select(
        reproduction_plan,
        original,
        (incompatible, selected),
        equivalent_worker_groups=(
            frozenset({"worker-original", "worker-different"}),
        ),
    )

    assert selection.selected_worker == selected
    assert selection.timing_comparable
    assert selection.worker_differences
    assert selection.requirements.assigned_settings_hash == reproduction_plan.assigned_settings.settings_hash
    assert selection.requirements.tool == original.tool.value
    assert selection.requirements.task_id == original.task_version.task_id
    assert selection.requirements.task_version == original.task_version.version
    assert selection.requirements.condition == original.experimental_condition.value
    assert selection.requirements.property_level == original.property_level.value
    assert selection.requirements.solver_sweep == original.is_solver_sweep
    evaluated = {item.worker_identity: item for item in selection.evaluations}
    assert evaluated["worker-missing-capability"].missing_capabilities

    refusal = ReproductionWorkerSelector().select(
        reproduction_plan,
        original,
        (
            candidate("worker-one", requirements, compatible=False),
            candidate("worker-two", requirements, compatible=False),
        ),
    )
    assert refusal.refused and refusal.no_process_started
    assert {item.worker_identity for item in refusal.evaluations} == {
        "worker-one", "worker-two"
    }
    assert all(item.missing_capabilities for item in refusal.evaluations)
