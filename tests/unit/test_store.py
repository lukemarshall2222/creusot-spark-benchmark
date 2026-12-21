from __future__ import annotations

import hashlib
import struct
from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from scbench.config import InMemoryConfigurationRegistry, lock_experiment_configuration
from scbench.core import Hash, UtcInstant
from scbench.corpus import InMemoryTaskRegistry
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionRejected,
    CorrectionService,
    IdempotencyConflictError,
    ImmutabilityError,
    InMemoryResultsStore,
    RecordType,
    check_integrity,
    effective_record,
    envelope_digest,
    original_value_hash,
    payload_digest,
)
from tests.corpus_helpers import make_configuration, task_data
from tests.unit.test_config import configuration_data, dump_yaml


def test_append_preserves_payload_bytes_and_uses_exact_binary_envelope_layout() -> None:
    instant = datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=timezone.utc)
    store = InMemoryResultsStore(clock=lambda: instant)
    payload = {"z": 1, "a": "é"}

    record = store.append(
        RecordType.RUN,
        "run-record-v1",
        payload,
        idempotency_key="execution-1",
    )

    assert record.canonical_payload_bytes == b'{"a":"\xc3\xa9","z":1}'
    assert record.payload_hash == payload_digest(record.canonical_payload_bytes)
    manual = b"".join(
        (
            b"record-envelope-v1\0",
            struct.pack(">I", 16),
            record.record_id.bytes,
            struct.pack(">I", len(b"run-record")),
            b"run-record",
            struct.pack(">I", len(b"run-record-v1")),
            b"run-record-v1",
            struct.pack(">Q", 1),
            struct.pack(">q", int(instant.timestamp() * 1_000)),
            bytes.fromhex(record.payload_hash.hex),
        )
    )
    assert record.content_hash == Hash.from_hex(hashlib.sha256(manual).hexdigest())
    assert record.content_hash == envelope_digest(
        record_id=record.record_id,
        record_type=record.record_type,
        schema_version=record.schema_version,
        write_sequence=record.write_sequence,
        write_timestamp_utc=record.write_timestamp_utc,
        payload_hash=record.payload_hash,
    )
    assert record.record_id.version == 7


def test_idempotent_append_returns_original_and_rejects_different_content() -> None:
    store = InMemoryResultsStore()
    first = store.append(RecordType.RUN, "v1", {"value": 1}, idempotency_key="same")
    retry = store.append(RecordType.RUN, "v1", {"value": 1}, idempotency_key="same")

    assert retry == first
    assert len(store.records()) == 1
    with pytest.raises(IdempotencyConflictError):
        store.append(RecordType.RUN, "v1", {"value": 2}, idempotency_key="same")
    assert store.records() == (first,)


def test_immutable_operations_preserve_target_and_append_readable_audit() -> None:
    store = InMemoryResultsStore()
    target = store.append(RecordType.RUN, "v1", {"status": "complete"}, idempotency_key="run")
    snapshot = deepcopy(target)

    with pytest.raises(ImmutabilityError, match="Correction_Record"):
        store.delete(target.record_id, "experimenter")

    assert store.get(target.record_id) == snapshot
    audits = store.records(RecordType.AUDIT)
    assert len(audits) == 1
    payload = audits[0].decoded_payload()
    requested_at = UtcInstant(payload.pop("requested_at_utc"))
    assert payload == {
        "event": "immutable-operation-rejected",
        "operation": "delete",
        "record_id": str(target.record_id),
        "requester": "experimenter",
    }
    assert requested_at.root <= audits[0].write_timestamp_utc.root
    assert (audits[0].write_timestamp_utc.root - requested_at.root).total_seconds() < 1


def test_corrections_fold_by_write_sequence_and_keep_original_values() -> None:
    store = InMemoryResultsStore()
    original = store.append(
        RecordType.RUN,
        "v1",
        {
            "experimental_condition": "controlled",
            "metrics": {"score": 1},
            "exclusion_flags": [],
        },
        idempotency_key="run",
    )
    service = CorrectionService(store)
    first = service.submit(
        CorrectionRecordPayload(
            target_record_id=original.record_id,
            changes=(
                CorrectionChange(
                    field="/metrics/score",
                    original_value_hash=original_value_hash(1),
                    replacement=2,
                ),
            ),
            reason="collector fix",
            corrector="collector/1",
        ),
        idempotency_key="correction-1",
    )
    second = service.submit(
        CorrectionRecordPayload(
            target_record_id=original.record_id,
            changes=(
                CorrectionChange(
                    field="/metrics/score",
                    original_value_hash=original_value_hash(2),
                    replacement=3,
                ),
            ),
            reason="reviewed value",
            corrector="reviewer-7",
        ),
        idempotency_key="correction-2",
    )

    effective = effective_record(store, original.record_id)
    assert store.get(original.record_id).decoded_payload()["metrics"]["score"] == 1
    assert effective.effective_payload["metrics"]["score"] == 3
    assert effective.original_values == {"/metrics/score": 1}
    assert effective.correction_ids == (first.record_id, second.record_id)


def test_correction_rejects_stale_forbidden_and_unknown_flag_changes_with_audit() -> None:
    store = InMemoryResultsStore()
    original = store.append(
        RecordType.RUN,
        "v1",
        {
            "experimental_condition": "controlled",
            "score": 1,
            "exclusion_flags": [],
        },
        idempotency_key="run",
    )
    service = CorrectionService(store)
    submitted = CorrectionRecordPayload(
        target_record_id=original.record_id,
        changes=(
            CorrectionChange(
                field="/experimental_condition",
                original_value_hash=original_value_hash("controlled"),
                replacement="out-of-the-box",
            ),
            CorrectionChange(
                field="/score",
                original_value_hash=original_value_hash(99),
                replacement=2,
            ),
            CorrectionChange(
                field="/exclusion_flags",
                original_value_hash=original_value_hash([]),
                replacement=[{"reason_code": "invented"}],
            ),
        ),
        reason="bad correction",
        corrector="reviewer",
    )

    with pytest.raises(CorrectionRejected) as rejected:
        service.submit(submitted, idempotency_key="bad")

    assert {issue.code for issue in rejected.value.issues} == {
        "experimental-condition-forbidden",
        "stale-original-value",
        "unknown-exclusion-flag",
    }
    assert store.records(RecordType.CORRECTION) == ()
    assert len(store.records(RecordType.AUDIT)) == 1


def test_corrections_to_corrections_are_disabled_by_default() -> None:
    store = InMemoryResultsStore()
    original = store.append(RecordType.RUN, "v1", {"score": 1}, idempotency_key="run")
    service = CorrectionService(store)
    correction = service.submit(
        {
            "target_record_id": original.record_id,
            "changes": [
                {
                    "field": "/score",
                    "original_value_hash": original_value_hash(1),
                    "replacement": 2,
                }
            ],
            "reason": "fix",
            "corrector": "reviewer",
        },
        idempotency_key="first",
    )

    with pytest.raises(CorrectionRejected) as rejected:
        service.submit(
            {
                "target_record_id": correction.record_id,
                "changes": [
                    {
                        "field": "/reason",
                        "original_value_hash": original_value_hash("fix"),
                        "replacement": "revised",
                    }
                ],
                "reason": "not allowed",
                "corrector": "reviewer",
            },
            idempotency_key="second",
        )
    assert "correction-target-disabled" in {issue.code for issue in rejected.value.issues}


def test_integrity_check_reports_broken_references_and_appends_checkpoint_and_result() -> None:
    store = InMemoryResultsStore()
    run = store.append(RecordType.RUN, "v1", {"status": "complete"}, idempotency_key="run")
    missing = uuid4()
    store.append(
        RecordType.DERIVED_METRIC,
        "v1",
        {"source_record_ids": [str(run.record_id), str(missing)], "value": 1},
        idempotency_key="metric",
    )

    result = check_integrity(store, signer="release-bot", signature="detached:test")

    assert result.report.records_checked == 2
    assert result.report.highest_sequence_checked == 2
    assert not result.report.valid
    assert [item.absent_record_id for item in result.report.broken_references] == [missing]
    assert result.checkpoint.write_sequence == 3
    assert result.result_record.write_sequence == 4
    checkpoint = result.checkpoint.decoded_payload()
    assert checkpoint["highest_write_sequence"] == 2
    assert checkpoint["highest_envelope_hash"] == store.get(
        store.records()[1].record_id
    ).content_hash.model_dump(mode="json")


def test_configuration_and_task_registries_persist_through_results_store() -> None:
    store = InMemoryResultsStore()
    configuration_registry = InMemoryConfigurationRegistry(store)
    locked = lock_experiment_configuration(dump_yaml(configuration_data()), configuration_registry)
    task_registry = InMemoryTaskRegistry(store=store)
    task = task_registry.register_task(task_data(), make_configuration())

    assert configuration_registry.get_by_hash(locked.configuration_hash.hex) == locked
    assert task_registry.resolve_task_version(task.task_id, task.version) == task
    assert [record.record_type for record in store.records()] == [
        RecordType.CONFIGURATION_LOCK,
        RecordType.TASK_VERSION,
    ]
