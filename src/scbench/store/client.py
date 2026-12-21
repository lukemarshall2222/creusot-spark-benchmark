"""Append-only Results Store clients and the fixed record-envelope format."""

from __future__ import annotations

import hashlib
import json
import secrets
import struct
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Generic, Protocol, TypeVar
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb
from pydantic import ConfigDict

from scbench.core import Hash, StrictModel, UtcInstant, canonical_payload_bytes, content_hash

PAYLOAD_HASH_DOMAIN = "record-payload-v1"
ENVELOPE_HASH_DOMAIN = b"record-envelope-v1\0"
T = TypeVar("T")


class RecordType(StrEnum):
    """Closed Results Store record-type vocabulary."""

    RUN = "run-record"
    MUTATION_RUN = "mutation-run-record"
    REFUSED_RUN = "refused-run-record"
    PERFORMANCE = "performance-record"
    SIGN_OFF = "sign-off"
    FROZEN_SPECIFICATION = "frozen-specification"
    EXPRESSIBILITY_JUDGMENT = "expressibility-judgment"
    PARTICIPANT_METADATA = "participant-metadata"
    ASSIGNMENT = "assignment-record"
    ORDER_DEVIATION = "order-deviation"
    TASK_START = "task-start-event"
    SPECIFICATION_REVIEW_ALERT = "specification-review-alert"
    CHANGE_REQUEST = "change-request-record"
    DERIVED_METRIC = "derived-metric-record"
    CORRECTION = "correction-record"
    AUDIT = "audit-record"
    INTEGRITY_CHECKPOINT = "integrity-checkpoint"
    INTEGRITY_RESULT = "integrity-result"
    CONFIGURATION_LOCK = "configuration-lock"
    TASK_VERSION = "task-version"


class RecordEnvelope(StrictModel, Generic[T]):
    """Immutable envelope returned for every committed record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: UUID
    record_type: RecordType
    schema_version: str
    write_sequence: int
    write_timestamp_utc: UtcInstant
    canonical_payload_bytes: bytes
    payload_hash: Hash
    content_hash: Hash
    query_payload: T | None = None

    def decoded_payload(self) -> Any:
        return json.loads(self.canonical_payload_bytes)


class ResultsStore(Protocol):
    """Common interface implemented by PostgreSQL and in-memory stores."""

    def append(
        self,
        record_type: RecordType | str,
        schema_version: str,
        payload: Any,
        *,
        idempotency_key: str,
        include_query_copy: bool = True,
    ) -> RecordEnvelope[Any]: ...

    def get(self, record_id: UUID | str) -> RecordEnvelope[Any]: ...

    def records(self, record_type: RecordType | str | None = None) -> tuple[RecordEnvelope[Any], ...]: ...

    def reject_immutable_operation(
        self,
        operation: str,
        record_id: UUID | str,
        requester: str,
    ) -> None: ...


class ImmutabilityError(RuntimeError):
    """Raised when a caller tries to alter immutable store state."""


class IdempotencyConflictError(ValueError):
    """Raised when an idempotency key is reused for different content."""


class RecordIntegrityError(RuntimeError):
    """Raised when a database response fails client-side hash verification."""


def payload_digest(payload_bytes: bytes) -> Hash:
    """Compute the domain-separated hash of canonical payload bytes."""

    return Hash.from_hex(content_hash(PAYLOAD_HASH_DOMAIN, payload_bytes))


def _length_prefixed(value: bytes) -> bytes:
    if len(value) > 0xFFFFFFFF:
        raise ValueError("envelope field exceeds uint32 length")
    return struct.pack(">I", len(value)) + value


def timestamp_epoch_milliseconds(timestamp: UtcInstant | datetime) -> int:
    value = timestamp.root if isinstance(timestamp, UtcInstant) else timestamp
    if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError("record timestamp must be UTC")
    if value.microsecond % 1_000:
        raise ValueError("record timestamp must have millisecond precision")
    return int(value.timestamp() * 1_000)


def envelope_preimage(
    *,
    record_id: UUID,
    record_type: RecordType | str,
    schema_version: str,
    write_sequence: int,
    write_timestamp_utc: UtcInstant | datetime,
    payload_hash: Hash | str,
) -> bytes:
    """Encode the documented, language-independent record-envelope layout.

    Layout after the domain and NUL byte: uint32-length-prefixed UUID bytes,
    UTF-8 record type, and UTF-8 schema version; uint64 big-endian sequence;
    int64 big-endian UTC epoch milliseconds; and the 32 payload-hash bytes.
    """

    if write_sequence < 1 or write_sequence > 0xFFFFFFFFFFFFFFFF:
        raise ValueError("write_sequence must fit an unsigned 64-bit integer")
    hash_hex = payload_hash.hex if isinstance(payload_hash, Hash) else payload_hash
    hash_bytes = bytes.fromhex(hash_hex)
    if len(hash_bytes) != 32:
        raise ValueError("payload hash must contain 32 bytes")
    type_text = RecordType(record_type).value
    return b"".join(
        (
            ENVELOPE_HASH_DOMAIN,
            _length_prefixed(record_id.bytes),
            _length_prefixed(type_text.encode("utf-8")),
            _length_prefixed(schema_version.encode("utf-8")),
            struct.pack(">Q", write_sequence),
            struct.pack(">q", timestamp_epoch_milliseconds(write_timestamp_utc)),
            hash_bytes,
        )
    )


def envelope_digest(**fields: Any) -> Hash:
    """Hash a record's fixed binary envelope representation."""

    return Hash.from_hex(hashlib.sha256(envelope_preimage(**fields)).hexdigest())


def uuid7(timestamp_ms: int | None = None) -> UUID:
    """Generate an RFC 9562 UUIDv7 for PostgreSQL versions before 18."""

    milliseconds = int(time.time() * 1_000) if timestamp_ms is None else timestamp_ms
    if not 0 <= milliseconds < 1 << 48:
        raise ValueError("UUIDv7 timestamp must fit 48 bits")
    random_a = secrets.randbits(12)
    random_b = secrets.randbits(62)
    value = (
        (milliseconds << 80)
        | (0x7 << 76)
        | (random_a << 64)
        | (0b10 << 62)
        | random_b
    )
    return UUID(int=value)


def _utc_now_ms() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=(now.microsecond // 1_000) * 1_000)


def _validated_type(record_type: RecordType | str) -> RecordType:
    try:
        return RecordType(record_type)
    except ValueError as error:
        raise ValueError(f"unknown Results Store record type {record_type!r}") from error


class InMemoryResultsStore:
    """Thread-safe reference store with PostgreSQL-equivalent envelope semantics."""

    def __init__(self, *, clock: Callable[[], datetime] = _utc_now_ms) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._records: list[RecordEnvelope[Any]] = []
        self._by_id: dict[UUID, RecordEnvelope[Any]] = {}
        self._idempotency: dict[tuple[RecordType, str], RecordEnvelope[Any]] = {}

    def append(
        self,
        record_type: RecordType | str,
        schema_version: str,
        payload: Any,
        *,
        idempotency_key: str,
        include_query_copy: bool = True,
    ) -> RecordEnvelope[Any]:
        kind = _validated_type(record_type)
        if not schema_version.strip():
            raise ValueError("schema_version cannot be empty")
        if not idempotency_key.strip():
            raise ValueError("idempotency_key cannot be empty")
        payload_bytes = canonical_payload_bytes(payload)
        digest = payload_digest(payload_bytes)
        query_copy = json.loads(payload_bytes) if include_query_copy else None

        with self._lock:
            key = (kind, idempotency_key)
            existing = self._idempotency.get(key)
            if existing is not None:
                if (
                    existing.schema_version != schema_version
                    or existing.payload_hash != digest
                    or existing.canonical_payload_bytes != payload_bytes
                ):
                    raise IdempotencyConflictError(
                        f"idempotency key {idempotency_key!r} for {kind.value} already identifies different content"
                    )
                self._verify(existing)
                return existing

            timestamp = UtcInstant(self._clock())
            sequence = len(self._records) + 1
            record_id = uuid7(timestamp_epoch_milliseconds(timestamp))
            while record_id in self._by_id:  # defensive against a replaced random source
                record_id = uuid7(timestamp_epoch_milliseconds(timestamp))
            content = envelope_digest(
                record_id=record_id,
                record_type=kind,
                schema_version=schema_version,
                write_sequence=sequence,
                write_timestamp_utc=timestamp,
                payload_hash=digest,
            )
            envelope = RecordEnvelope[Any](
                record_id=record_id,
                record_type=kind,
                schema_version=schema_version,
                write_sequence=sequence,
                write_timestamp_utc=timestamp,
                canonical_payload_bytes=payload_bytes,
                payload_hash=digest,
                content_hash=content,
                query_payload=query_copy,
            )
            self._records.append(envelope)
            self._by_id[record_id] = envelope
            self._idempotency[key] = envelope
            self._verify(envelope)
            return envelope

    def _verify(self, envelope: RecordEnvelope[Any]) -> None:
        actual_payload = payload_digest(envelope.canonical_payload_bytes)
        if actual_payload != envelope.payload_hash:
            raise RecordIntegrityError(f"payload hash mismatch for {envelope.record_id}")
        actual_content = envelope_digest(
            record_id=envelope.record_id,
            record_type=envelope.record_type,
            schema_version=envelope.schema_version,
            write_sequence=envelope.write_sequence,
            write_timestamp_utc=envelope.write_timestamp_utc,
            payload_hash=envelope.payload_hash,
        )
        if actual_content != envelope.content_hash:
            raise RecordIntegrityError(f"envelope hash mismatch for {envelope.record_id}")

    def get(self, record_id: UUID | str) -> RecordEnvelope[Any]:
        identifier = record_id if isinstance(record_id, UUID) else UUID(str(record_id))
        with self._lock:
            try:
                return self._by_id[identifier]
            except KeyError as error:
                raise KeyError(f"unknown Results Store record {identifier}") from error

    def records(
        self, record_type: RecordType | str | None = None
    ) -> tuple[RecordEnvelope[Any], ...]:
        with self._lock:
            snapshot = tuple(self._records)
        if record_type is None:
            return snapshot
        kind = _validated_type(record_type)
        return tuple(record for record in snapshot if record.record_type == kind)

    def __iter__(self) -> Iterator[RecordEnvelope[Any]]:
        return iter(self.records())

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    def reject_immutable_operation(
        self,
        operation: str,
        record_id: UUID | str,
        requester: str,
    ) -> None:
        operation = operation.lower()
        if operation not in {"modify", "overwrite", "delete", "truncate"}:
            raise ValueError("operation must be modify, overwrite, delete, or truncate")
        if not requester.strip():
            raise ValueError("requester cannot be empty")
        identifier = record_id if isinstance(record_id, UUID) else UUID(str(record_id))
        self.get(identifier)
        requested_at = UtcInstant(self._clock())
        self.append(
            RecordType.AUDIT,
            "audit-record-v1",
            {
                "event": "immutable-operation-rejected",
                "requester": requester,
                "record_id": str(identifier),
                "operation": operation,
                "requested_at_utc": requested_at,
            },
            idempotency_key=f"immutable-rejection:{uuid4()}",
        )
        raise ImmutabilityError(
            "Results Store records are immutable; append a Correction_Record instead"
        )

    def modify(self, record_id: UUID | str, requester: str, _value: Any = None) -> None:
        self.reject_immutable_operation("modify", record_id, requester)

    def overwrite(self, record_id: UUID | str, requester: str, _value: Any = None) -> None:
        self.reject_immutable_operation("overwrite", record_id, requester)

    def delete(self, record_id: UUID | str, requester: str) -> None:
        self.reject_immutable_operation("delete", record_id, requester)

    def truncate(self, record_id: UUID | str, requester: str) -> None:
        self.reject_immutable_operation("truncate", record_id, requester)


class PostgreSQLResultsStore:
    """psycopg client for the ``results_store.append_record`` procedure."""

    def __init__(
        self,
        connection: psycopg.Connection[Any],
        *,
        application_generates_uuid7: bool = False,
        max_retries: int = 3,
    ) -> None:
        self.connection = connection
        self.application_generates_uuid7 = application_generates_uuid7
        self.max_retries = max_retries

    @staticmethod
    def _row_envelope(row: Mapping[str, Any] | tuple[Any, ...]) -> RecordEnvelope[Any]:
        if not isinstance(row, Mapping):
            keys = (
                "record_id",
                "record_type",
                "schema_version",
                "write_sequence",
                "write_timestamp_utc",
                "canonical_payload_bytes",
                "payload_hash",
                "content_hash",
                "query_payload",
            )
            row = dict(zip(keys, row, strict=True))
        return RecordEnvelope[Any](
            record_id=row["record_id"],
            record_type=row["record_type"],
            schema_version=row["schema_version"],
            write_sequence=row["write_sequence"],
            write_timestamp_utc=row["write_timestamp_utc"],
            canonical_payload_bytes=bytes(row["canonical_payload_bytes"]),
            payload_hash=Hash.from_hex(row["payload_hash"]),
            content_hash=Hash.from_hex(row["content_hash"]),
            query_payload=row.get("query_payload"),
        )

    @staticmethod
    def _verify(envelope: RecordEnvelope[Any], expected_payload: bytes | None = None) -> None:
        if expected_payload is not None and envelope.canonical_payload_bytes != expected_payload:
            raise RecordIntegrityError("database did not return the submitted payload bytes verbatim")
        if payload_digest(envelope.canonical_payload_bytes) != envelope.payload_hash:
            raise RecordIntegrityError(f"payload hash mismatch for {envelope.record_id}")
        expected = envelope_digest(
            record_id=envelope.record_id,
            record_type=envelope.record_type,
            schema_version=envelope.schema_version,
            write_sequence=envelope.write_sequence,
            write_timestamp_utc=envelope.write_timestamp_utc,
            payload_hash=envelope.payload_hash,
        )
        if expected != envelope.content_hash:
            raise RecordIntegrityError(f"envelope hash mismatch for {envelope.record_id}")

    def append(
        self,
        record_type: RecordType | str,
        schema_version: str,
        payload: Any,
        *,
        idempotency_key: str,
        include_query_copy: bool = True,
    ) -> RecordEnvelope[Any]:
        kind = _validated_type(record_type)
        payload_bytes = canonical_payload_bytes(payload)
        digest = payload_digest(payload_bytes)
        query_copy = json.loads(payload_bytes) if include_query_copy else None
        fallback_id = uuid7() if self.application_generates_uuid7 else None
        call = """CALL results_store.append_record(
            %s, %s, %s, %s, %s, %s, %s,
            NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
        )"""
        parameters = (
            kind.value,
            schema_version,
            payload_bytes,
            digest.hex,
            Jsonb(query_copy) if query_copy is not None else None,
            idempotency_key,
            fallback_id,
        )
        retry_errors = (psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected)
        for attempt in range(self.max_retries):
            try:
                with self.connection.cursor() as cursor:
                    cursor.execute(call, parameters)
                    row = cursor.fetchone()
                    if row is None:
                        raise RecordIntegrityError("append_record returned no envelope")
                envelope = self._row_envelope(row)
                self._verify(envelope, payload_bytes)
                return envelope
            except retry_errors:
                self.connection.rollback()
                if attempt + 1 == self.max_retries:
                    raise
        raise AssertionError("unreachable")

    def get(self, record_id: UUID | str) -> RecordEnvelope[Any]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT record_id, record_type, schema_version, write_sequence, "
                "write_timestamp_utc, canonical_payload_bytes, payload_hash, content_hash, query_payload "
                "FROM results_store.records_readonly WHERE record_id = %s",
                (record_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise KeyError(f"unknown Results Store record {record_id}")
        envelope = self._row_envelope(row)
        self._verify(envelope)
        return envelope

    def records(
        self, record_type: RecordType | str | None = None
    ) -> tuple[RecordEnvelope[Any], ...]:
        query = (
            "SELECT record_id, record_type, schema_version, write_sequence, "
            "write_timestamp_utc, canonical_payload_bytes, payload_hash, content_hash, query_payload "
            "FROM results_store.records_readonly"
        )
        parameters: tuple[Any, ...] = ()
        if record_type is not None:
            query += " WHERE record_type = %s"
            parameters = (_validated_type(record_type).value,)
        query += " ORDER BY write_sequence"
        with self.connection.cursor() as cursor:
            cursor.execute(query, parameters)
            envelopes = tuple(self._row_envelope(row) for row in cursor.fetchall())
        for envelope in envelopes:
            self._verify(envelope)
        return envelopes

    def reject_immutable_operation(
        self,
        operation: str,
        record_id: UUID | str,
        requester: str,
    ) -> None:
        operation = operation.lower()
        if operation not in {"modify", "overwrite", "delete", "truncate"}:
            raise ValueError("operation must be modify, overwrite, delete, or truncate")
        if not requester.strip():
            raise ValueError("requester cannot be empty")
        self.get(record_id)
        self.append(
            RecordType.AUDIT,
            "audit-record-v1",
            {
                "event": "immutable-operation-rejected",
                "requester": requester,
                "record_id": str(record_id),
                "operation": operation,
                "requested_at_utc": UtcInstant(_utc_now_ms()),
            },
            idempotency_key=f"immutable-rejection:{uuid4()}",
        )
        raise ImmutabilityError(
            "Results Store records are immutable; append a Correction_Record instead"
        )

    def modify(self, record_id: UUID | str, requester: str, _value: Any = None) -> None:
        self.reject_immutable_operation("modify", record_id, requester)

    def overwrite(self, record_id: UUID | str, requester: str, _value: Any = None) -> None:
        self.reject_immutable_operation("overwrite", record_id, requester)

    def delete(self, record_id: UUID | str, requester: str) -> None:
        self.reject_immutable_operation("delete", record_id, requester)

    def truncate(self, record_id: UUID | str, requester: str) -> None:
        self.reject_immutable_operation("truncate", record_id, requester)
