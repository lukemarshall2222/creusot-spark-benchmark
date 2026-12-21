from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from scbench.archive import FilesystemArchive
from scbench.config import EndpointLocationKind, ServiceEndpointDescriptor, ServiceType
from scbench.controller import EndpointArtifactArchive, EndpointResultsStore
from scbench.core import UtcInstant
from scbench.ops import DispatchState, InMemoryOperationsStore, ReconciliationState
from scbench.store import InMemoryResultsStore, RecordType
from scbench.worker import ReconcileResponse, WorkerReconciler, WorkerStatus
from tests.worker_helpers import plan, raw_hash


def _instant(seconds: int = 0) -> UtcInstant:
    return UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds))


def _dispatch():
    execution_plan = plan()
    operations = InMemoryOperationsStore(clock=lambda: _instant().root)
    execution_id = uuid4()
    operations.enqueue(execution_id, {"request": "run"}, idempotency_key=str(execution_id))
    operations.persist_dispatch(
        execution_id=execution_id,
        worker_execution_id=execution_plan.worker_execution_id.root,
        plan_hash=str(execution_plan.plan_hash),
        canonical_plan_bytes=execution_plan.canonical_bytes(),
        assigned_worker_identity=execution_plan.assigned_worker_identity,
        lease_expires_at=_instant(30),
    )
    return execution_plan, execution_id, operations


def _response(execution_plan, status, sequence, digest=None, *, found=True, plan_hash=None):
    return ReconcileResponse(
        worker_identity=execution_plan.assigned_worker_identity,
        worker_execution_id=execution_plan.worker_execution_id,
        plan_hash=plan_hash or execution_plan.plan_hash,
        status=status,
        heartbeat_sequence=sequence,
        heartbeat_at=_instant(sequence),
        terminal_evidence_digest=digest,
        compatible_execution_found=found,
    )


def test_reconciliation_blocks_replacement_until_worker_proves_execution_absent() -> None:
    execution_plan, _execution_id, operations = _dispatch()
    reconciler = WorkerReconciler(operations)

    expired = reconciler.mark_expired_leases(_instant(31))
    assert len(expired) == 1
    assert expired[0].reconciliation_state == ReconciliationState.REQUIRED
    assert not reconciler.replacement_dispatch_allowed(
        execution_plan.worker_execution_id.root, plan_hash=str(execution_plan.plan_hash)
    )

    result = reconciler.accept(
        _response(execution_plan, WorkerStatus.RUNNING, 2, found=False),
        source_endpoint_id="worker-endpoint-1",
    )

    assert result.dispatch.reconciliation_state == ReconciliationState.ABSENT
    assert reconciler.replacement_dispatch_allowed(
        execution_plan.worker_execution_id.root, plan_hash=str(execution_plan.plan_hash)
    )


def test_terminal_duplicates_are_noops_and_conflicts_preserve_first_record() -> None:
    execution_plan, execution_id, operations = _dispatch()
    results = InMemoryResultsStore(clock=lambda: _instant().root)
    reconciler = WorkerReconciler(operations, results)
    digest = raw_hash(b"accepted terminal evidence")
    reconciler.mark_interrupted(execution_plan.worker_execution_id.root, reason="restart")
    terminal = _response(execution_plan, WorkerStatus.SUCCEEDED, 3, digest)

    first = reconciler.accept(terminal, source_endpoint_id="worker-endpoint-1")
    duplicate = reconciler.accept(terminal, source_endpoint_id="worker-endpoint-1")
    first_record = reconciler.append_terminal_record(
        execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="test-run-v1",
        payload={"execution_id": str(execution_id), "outcome": "accepted"},
    )
    duplicate_record = reconciler.append_terminal_record(
        execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="test-run-v1",
        payload={"execution_id": str(execution_id), "outcome": "accepted"},
    )
    conflict = reconciler.accept(
        _response(
            execution_plan,
            WorkerStatus.FAILED,
            4,
            raw_hash(b"conflicting terminal evidence"),
        ),
        source_endpoint_id="worker-endpoint-1",
    )

    assert first.decision.value == "terminal"
    assert duplicate.decision.value == "stale-noop"
    assert first_record.record_id == duplicate_record.record_id
    assert len(results.records(RecordType.RUN)) == 1
    assert conflict.decision.value == "conflict"
    assert conflict.integrity_review_record_id is not None
    assert operations.get(execution_id).terminal_record_id == first_record.record_id
    assert operations.get_dispatch(execution_plan.worker_execution_id.root).state == DispatchState.SUCCEEDED
    review = results.get(conflict.integrity_review_record_id).decoded_payload()
    assert review["accepted_terminal_status"] == "succeeded"
    assert "token" not in str(review).lower()


def _endpoint(service_type: ServiceType, location: EndpointLocationKind):
    return ServiceEndpointDescriptor(
        endpoint_id=f"{service_type.value}-{location.value}",
        service_type=service_type,
        location_kind=location,
        transport="mutual-tls",
        endpoint_identity="service/scbench",
        authenticated_peer_identity="spiffe://scbench/service",
    )


def test_endpoint_wrappers_are_location_neutral_and_hash_after_receipt(tmp_path) -> None:
    payload = b"received artifact bytes"
    expected = raw_hash(payload)
    for location in EndpointLocationKind:
        store = EndpointResultsStore(
            _endpoint(ServiceType.RESULTS_STORE, location), InMemoryResultsStore()
        )
        record = store.append(
            RecordType.AUDIT,
            "endpoint-test-v1",
            {"location": location.value},
            idempotency_key=location.value,
        )
        assert store.get(record.record_id) == record
        assert not hasattr(store.identity, "credential")

        archive = EndpointArtifactArchive(
            _endpoint(ServiceType.RAW_ARTIFACT_ARCHIVE, location),
            FilesystemArchive(tmp_path / location.value),
        )
        accepted = archive.receive_stream(
            io.BytesIO(payload),
            object_id="artifact",
            expected_hash=expected,
            expected_size=len(payload),
            source_endpoint_id="worker-source",
        )
        rejected = archive.receive_stream(
            io.BytesIO(payload + b"corrupt"),
            object_id="artifact-corrupt",
            expected_hash=expected,
            expected_size=len(payload),
            source_endpoint_id="worker-source",
        )
        assert accepted.accepted and archive.object_exists(expected)
        assert not rejected.accepted and rejected.treated_as_absent
        assert rejected.mismatch is not None
        assert rejected.mismatch.source_endpoint_id == "worker-source"
        assert rejected.mismatch.expected_hash == expected
        assert rejected.mismatch.observed_hash != expected
