"""Endpoint-neutral Results Store/archive clients and receipt-side hashing."""

from __future__ import annotations

import hashlib
import tempfile
from typing import Any, BinaryIO
from uuid import UUID

from pydantic import Field

from scbench.archive.fs import ArchiveObject, ArtifactArchive
from scbench.config import ServiceEndpointDescriptor, ServiceType
from scbench.core import Hash, StrictModel
from scbench.store import RecordEnvelope, RecordType, ResultsStore


class SafeEndpointIdentity(StrictModel):
    """Recordable endpoint evidence. Credential material is structurally absent."""

    endpoint_id: str = Field(min_length=1)
    service_type: ServiceType
    location_kind: str = Field(min_length=1)
    transport: str = Field(min_length=1)
    endpoint_identity: str = Field(min_length=1)
    authenticated_peer_identity: str = Field(min_length=1)
    credential_reference_id: str | None = None
    rotation_policy_reference: str | None = None


def safe_endpoint_identity(descriptor: ServiceEndpointDescriptor) -> SafeEndpointIdentity:
    reference = descriptor.credential_reference
    return SafeEndpointIdentity(
        endpoint_id=descriptor.endpoint_id,
        service_type=descriptor.service_type,
        location_kind=descriptor.location_kind.value,
        transport=descriptor.transport,
        endpoint_identity=descriptor.endpoint_identity,
        authenticated_peer_identity=descriptor.authenticated_peer_identity,
        credential_reference_id=reference.reference_id if reference is not None else None,
        rotation_policy_reference=(
            reference.rotation_policy_ref if reference is not None else None
        ),
    )


class TransportHashMismatch(StrictModel):
    object_id: str = Field(min_length=1)
    expected_hash: Hash
    observed_hash: Hash
    source_endpoint_id: str = Field(min_length=1)
    expected_size: int | None = Field(default=None, ge=0)
    observed_size: int = Field(ge=0)


class ObjectReceipt(StrictModel):
    object_id: str = Field(min_length=1)
    accepted: bool
    treated_as_absent: bool
    content_hash: Hash | None = None
    byte_size: int | None = Field(default=None, ge=0)
    mismatch: TransportHashMismatch | None = None


class EndpointResultsStore:
    """One Results Store interface for macOS, local-Linux, and remote services."""

    def __init__(
        self, descriptor: ServiceEndpointDescriptor, backend: ResultsStore
    ) -> None:
        if descriptor.service_type != ServiceType.RESULTS_STORE:
            raise ValueError("endpoint is not a Results Store")
        self.descriptor = descriptor
        self.identity = safe_endpoint_identity(descriptor)
        self.backend = backend

    def append(
        self,
        record_type: RecordType | str,
        schema_version: str,
        payload: Any,
        *,
        idempotency_key: str,
        include_query_copy: bool = True,
    ) -> RecordEnvelope[Any]:
        return self.backend.append(
            record_type,
            schema_version,
            payload,
            idempotency_key=idempotency_key,
            include_query_copy=include_query_copy,
        )

    def get(self, record_id: UUID | str) -> RecordEnvelope[Any]:
        return self.backend.get(record_id)

    def records(
        self, record_type: RecordType | str | None = None
    ) -> tuple[RecordEnvelope[Any], ...]:
        return self.backend.records(record_type)

    def reject_immutable_operation(
        self, operation: str, record_id: UUID | str, requester: str
    ) -> None:
        self.backend.reject_immutable_operation(operation, record_id, requester)


class EndpointArtifactArchive:
    """Archive adapter that verifies transported bytes before backend acceptance."""

    def __init__(
        self, descriptor: ServiceEndpointDescriptor, backend: ArtifactArchive
    ) -> None:
        if descriptor.service_type != ServiceType.RAW_ARTIFACT_ARCHIVE:
            raise ValueError("endpoint is not a Raw Artifact archive")
        self.descriptor = descriptor
        self.identity = safe_endpoint_identity(descriptor)
        self.backend = backend

    def receive_stream(
        self,
        source: BinaryIO,
        *,
        object_id: str,
        expected_hash: Hash,
        expected_size: int | None = None,
        source_endpoint_id: str,
    ) -> ObjectReceipt:
        """Hash bytes after transport; a mismatch never reaches the archive."""

        digest = hashlib.sha256()
        size = 0
        with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as received:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                if not isinstance(chunk, bytes):
                    raise TypeError("transport stream must produce bytes")
                digest.update(chunk)
                size += len(chunk)
                received.write(chunk)
            observed = Hash.from_hex(digest.hexdigest())
            if observed != expected_hash or (
                expected_size is not None and size != expected_size
            ):
                return ObjectReceipt(
                    object_id=object_id,
                    accepted=False,
                    treated_as_absent=True,
                    mismatch=TransportHashMismatch(
                        object_id=object_id,
                        expected_hash=expected_hash,
                        observed_hash=observed,
                        source_endpoint_id=source_endpoint_id,
                        expected_size=expected_size,
                        observed_size=size,
                    ),
                )
            received.seek(0)
            archived = self.backend.put_stream(received)
        if archived.content_hash != expected_hash or archived.byte_size != size:
            raise RuntimeError("archive backend changed verified receipt bytes")
        return ObjectReceipt(
            object_id=object_id,
            accepted=True,
            treated_as_absent=False,
            content_hash=archived.content_hash,
            byte_size=archived.byte_size,
        )

    def put_stream(self, source: BinaryIO) -> ArchiveObject:
        return self.backend.put_stream(source)

    def put_bytes(self, content: bytes) -> ArchiveObject:
        return self.backend.put_bytes(content)

    def put_path(self, staging_root: str, relative_path: str) -> ArchiveObject:
        return self.backend.put_path(staging_root, relative_path)

    def open_object(self, content_hash: Hash | str) -> BinaryIO:
        return self.backend.open_object(content_hash)

    def object_exists(self, content_hash: Hash | str) -> bool:
        return self.backend.object_exists(content_hash)

    def object_size(self, content_hash: Hash | str) -> int:
        return self.backend.object_size(content_hash)

    def write_manifest(self, run_id: str, content: bytes) -> ArchiveObject:
        return self.backend.write_manifest(run_id, content)

    def read_manifest(self, run_id: str) -> bytes:
        return self.backend.read_manifest(run_id)

    def reject_immutable_operation(
        self, operation: str, archive_reference: str, requester: str
    ) -> None:
        self.backend.reject_immutable_operation(operation, archive_reference, requester)
