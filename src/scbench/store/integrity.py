"""Results Store hash, sequence, and reference integrity checks."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID, uuid4

from scbench.core import Hash, StrictModel, canonical_payload_bytes
from scbench.store.client import (
    RecordEnvelope,
    RecordType,
    ResultsStore,
    envelope_digest,
    payload_digest,
)


class IntegrityMismatch(StrictModel):
    kind: str
    record_id: UUID | None = None
    archive_reference: str | None = None
    stored_hash: Hash | None = None
    recomputed_hash: Hash | None = None
    detail: str | None = None


class BrokenReference(StrictModel):
    record_id: UUID
    record_type: RecordType
    field: str
    absent_record_id: UUID


class IntegrityReport(StrictModel):
    records_checked: int
    highest_sequence_checked: int
    highest_envelope_hash: Hash | None
    mismatches: tuple[IntegrityMismatch, ...]
    missing_sequences: tuple[int, ...]
    broken_references: tuple[BrokenReference, ...]
    valid: bool
    archive_manifests_checked: int = 0
    archive_objects_checked: int = 0
    detail_objects_checked: int = 0


class IntegrityCheckResult(StrictModel):
    report: IntegrityReport
    checkpoint: RecordEnvelope[Any]
    result_record: RecordEnvelope[Any]


def _reference_ids(payload: Any, field: str) -> tuple[UUID, ...]:
    if not isinstance(payload, dict) or field not in payload:
        return ()
    raw = payload[field]
    values = raw if isinstance(raw, list) else [raw]
    references: list[UUID] = []
    for value in values:
        try:
            references.append(UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            continue
    return tuple(references)


def check_integrity(
    store: ResultsStore,
    *,
    signer: str | None = None,
    signature: str | None = None,
    publication_uri: str | None = None,
    archive: Any | None = None,
    artifact_manifest_refs: Iterable[Any] = (),
    detail_object_refs: Iterable[Any] = (),
) -> IntegrityCheckResult:
    """Verify a stable store snapshot and referenced archive objects."""

    snapshot = store.records()
    identifiers = {record.record_id for record in snapshot}
    mismatches: list[IntegrityMismatch] = []
    broken: list[BrokenReference] = []

    for record in snapshot:
        recomputed_payload = payload_digest(record.canonical_payload_bytes)
        if recomputed_payload != record.payload_hash:
            mismatches.append(
                IntegrityMismatch(
                    kind="payload-hash",
                    record_id=record.record_id,
                    stored_hash=record.payload_hash,
                    recomputed_hash=recomputed_payload,
                )
            )
        recomputed_envelope = envelope_digest(
            record_id=record.record_id,
            record_type=record.record_type,
            schema_version=record.schema_version,
            write_sequence=record.write_sequence,
            write_timestamp_utc=record.write_timestamp_utc,
            payload_hash=record.payload_hash,
        )
        if recomputed_envelope != record.content_hash:
            mismatches.append(
                IntegrityMismatch(
                    kind="envelope-hash",
                    record_id=record.record_id,
                    stored_hash=record.content_hash,
                    recomputed_hash=recomputed_envelope,
                )
            )
        try:
            payload = record.decoded_payload()
        except (UnicodeDecodeError, ValueError, TypeError) as error:
            payload = None
            mismatches.append(
                IntegrityMismatch(
                    kind="payload-decode",
                    record_id=record.record_id,
                    detail=str(error),
                )
            )
        if record.query_payload is not None and payload is not None:
            try:
                query_bytes = canonical_payload_bytes(record.query_payload)
                stored_bytes = canonical_payload_bytes(payload)
            except (TypeError, ValueError) as error:
                mismatches.append(
                    IntegrityMismatch(
                        kind="query-copy",
                        record_id=record.record_id,
                        detail=str(error),
                    )
                )
            else:
                if query_bytes != stored_bytes:
                    mismatches.append(
                        IntegrityMismatch(
                            kind="query-copy",
                            record_id=record.record_id,
                            detail="query JSON copy differs from canonical payload",
                        )
                    )

        if record.record_type == RecordType.CORRECTION:
            fields = ("target_record_id",)
        elif record.record_type == RecordType.DERIVED_METRIC:
            fields = ("source_record_ids", "source_run_record_ids")
        else:
            fields = ()
        for field in fields:
            for reference in _reference_ids(payload, field):
                if reference not in identifiers:
                    broken.append(
                        BrokenReference(
                            record_id=record.record_id,
                            record_type=record.record_type,
                            field=field,
                            absent_record_id=reference,
                        )
                    )

    archive_manifests_checked = 0
    archive_objects_checked = 0
    detail_objects_checked = 0
    if archive is not None:
        from scbench.archive.integrity import check_archive_integrity

        archive_report = check_archive_integrity(
            archive,
            artifact_manifest_refs,
            detail_object_refs,
        )
        archive_manifests_checked = archive_report.manifests_checked
        archive_objects_checked = archive_report.objects_checked
        detail_objects_checked = archive_report.detail_objects_checked
        mismatches.extend(
            IntegrityMismatch(
                kind=f"archive-{item.kind}",
                archive_reference=item.archive_reference,
                stored_hash=item.stored_hash,
                recomputed_hash=item.recomputed_hash,
                detail=item.detail,
            )
            for item in archive_report.mismatches
        )

    sequences = {record.write_sequence for record in snapshot}
    highest = max(sequences, default=0)
    missing = tuple(sequence for sequence in range(1, highest + 1) if sequence not in sequences)
    highest_record = max(snapshot, key=lambda item: item.write_sequence, default=None)
    highest_hash = highest_record.content_hash if highest_record is not None else None
    report = IntegrityReport(
        records_checked=len(snapshot),
        highest_sequence_checked=highest,
        highest_envelope_hash=highest_hash,
        mismatches=tuple(mismatches),
        missing_sequences=missing,
        broken_references=tuple(broken),
        valid=not mismatches and not missing and not broken,
        archive_manifests_checked=archive_manifests_checked,
        archive_objects_checked=archive_objects_checked,
        detail_objects_checked=detail_objects_checked,
    )

    checkpoint_payload = {
        "format": "results-store-checkpoint-v1",
        "highest_write_sequence": highest,
        "highest_envelope_hash": highest_hash,
        "signer": signer,
        "signature": signature,
        "publication_uri": publication_uri,
    }
    checkpoint = store.append(
        RecordType.INTEGRITY_CHECKPOINT,
        "integrity-checkpoint-v1",
        checkpoint_payload,
        idempotency_key=f"integrity-checkpoint:{highest}:{highest_hash or 'empty'}:{uuid4()}",
    )
    result_record = store.append(
        RecordType.INTEGRITY_RESULT,
        "integrity-result-v1",
        {
            **report.model_dump(mode="python"),
            "checkpoint_record_id": str(checkpoint.record_id),
        },
        idempotency_key=f"integrity-result:{checkpoint.record_id}",
    )
    return IntegrityCheckResult(
        report=report,
        checkpoint=checkpoint,
        result_record=result_record,
    )
