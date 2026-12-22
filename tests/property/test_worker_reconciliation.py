from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.core import UtcInstant
from scbench.ops import InMemoryOperationsStore
from scbench.store import InMemoryResultsStore, RecordType
from scbench.worker import ReconcileResponse, WorkerReconciler, WorkerStatus
from tests.worker_helpers import plan, raw_hash


def _instant(sequence: int = 0) -> UtcInstant:
    return UtcInstant(
        datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=sequence)
    )


def _response(execution_plan, status, sequence, digest=None, *, plan_hash=None):
    return ReconcileResponse(
        worker_identity=execution_plan.assigned_worker_identity,
        worker_execution_id=execution_plan.worker_execution_id,
        plan_hash=plan_hash or execution_plan.plan_hash,
        status=status,
        heartbeat_sequence=sequence,
        heartbeat_at=_instant(sequence),
        terminal_evidence_digest=digest,
        compatible_execution_found=True,
    )


# Feature: spark-creusot-controlled-benchmark, Property 53: Worker reconciliation is idempotent and conflict-safe
# **Validates: Requirements 53.3, 53.4, 53.5, 53.6**
@given(
    statuses=st.lists(
        st.integers(min_value=0, max_value=2),
        min_size=0,
        max_size=12,
    ).map(
        lambda ranks: [
            (WorkerStatus.ACCEPTED, WorkerStatus.PREFLIGHT, WorkerStatus.RUNNING)[rank]
            for rank in sorted(ranks)
        ]
    ),
    terminal_repetitions=st.integers(min_value=1, max_value=8),
    terminal_first=st.booleans(),
    conflicting_terminal=st.booleans(),
    conflicting_plan_hash=st.booleans(),
)
def test_property_53_worker_reconciliation_is_idempotent_and_conflict_safe(
    statuses,
    terminal_repetitions,
    terminal_first,
    conflicting_terminal,
    conflicting_plan_hash,
) -> None:
    execution_plan = plan()
    operations = InMemoryOperationsStore(clock=lambda: _instant().root)
    results = InMemoryResultsStore(clock=lambda: _instant().root)
    execution_id = uuid4()
    operations.enqueue(execution_id, {}, idempotency_key=str(execution_id))
    operations.persist_dispatch(
        execution_id=execution_id,
        worker_execution_id=execution_plan.worker_execution_id.root,
        plan_hash=str(execution_plan.plan_hash),
        canonical_plan_bytes=execution_plan.canonical_bytes(),
        assigned_worker_identity=execution_plan.assigned_worker_identity,
        lease_expires_at=_instant(60),
    )
    reconciler = WorkerReconciler(operations, results)
    accepted_digest = raw_hash(b"accepted terminal")
    messages = [
        _response(execution_plan, status, index + 1)
        for index, status in enumerate(statuses)
    ]
    terminal = _response(
        execution_plan,
        WorkerStatus.SUCCEEDED,
        len(statuses) + 10,
        accepted_digest,
    )
    terminals = [terminal] * terminal_repetitions
    messages = terminals + messages if terminal_first else messages + terminals

    for message in messages:
        reconciler.mark_interrupted(
            execution_plan.worker_execution_id.root, reason="property interruption"
        )
        reconciler.accept(message, source_endpoint_id="property-worker-endpoint")

    first = reconciler.append_terminal_record(
        execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="property-run-v1",
        payload={"execution_id": str(execution_id), "terminal": "succeeded"},
    )
    second = reconciler.append_terminal_record(
        execution_plan.worker_execution_id.root,
        record_type=RecordType.RUN,
        schema_version="property-run-v1",
        payload={"execution_id": str(execution_id), "terminal": "succeeded"},
    )
    assert first.record_id == second.record_id
    assert len(results.records(RecordType.RUN)) == 1
    assert operations.get(execution_id).terminal_record_id == first.record_id

    if conflicting_terminal:
        conflict = _response(
            execution_plan,
            WorkerStatus.FAILED,
            len(statuses) + 11,
            raw_hash(b"different terminal"),
        )
        before = results.get(first.record_id)
        rejected = reconciler.accept(
            conflict, source_endpoint_id="property-worker-endpoint"
        )
        repeated = reconciler.accept(
            conflict, source_endpoint_id="property-worker-endpoint"
        )
        assert rejected.decision.value == repeated.decision.value == "conflict"
        assert results.get(first.record_id) == before
        assert len(results.records(RecordType.RUN)) == 1
        assert len(results.records(RecordType.AUDIT)) == 1

    if conflicting_plan_hash:
        before = results.get(first.record_id)
        rejected = reconciler.accept(
            _response(
                execution_plan,
                WorkerStatus.SUCCEEDED,
                len(statuses) + 12,
                accepted_digest,
                plan_hash=raw_hash(b"different plan"),
            ),
            source_endpoint_id="property-worker-endpoint",
        )
        assert rejected.decision.value == "conflict"
        assert results.get(first.record_id) == before
        assert len(results.records(RecordType.RUN)) == 1
        assert len(results.records(RecordType.AUDIT)) == int(conflicting_terminal) + 1
