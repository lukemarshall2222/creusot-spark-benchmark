"""S3-compatible immutable content-addressed archive backend."""

from __future__ import annotations

import hashlib
import io
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import Field

from scbench.archive.fs import ArchiveObject, normalized_staging_path
from scbench.core import Hash, StrictModel, UtcInstant
from scbench.store.client import ImmutabilityError, RecordType, ResultsStore, _utc_now_ms


class S3Client(Protocol):
    def put_object(self, **kwargs: Any) -> Any: ...
    def get_object(self, **kwargs: Any) -> Any: ...
    def head_object(self, **kwargs: Any) -> Any: ...


class S3ObjectLockRetention(StrictModel):
    mode: Literal["GOVERNANCE", "COMPLIANCE"]
    retention_days: int = Field(ge=1)


class S3ArchiveConfiguration(StrictModel):
    bucket: str = Field(min_length=1)
    prefix: str = ""
    object_lock: S3ObjectLockRetention | None = None


def _precondition_failed(error: Exception) -> bool:
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        code = str(response.get("Error", {}).get("Code", ""))
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return code in {"PreconditionFailed", "412", "ConditionalRequestConflict"} or status == 412
    return False


class S3Archive:
    """Content-addressed S3 storage using conditional create requests."""

    def __init__(
        self,
        client: S3Client,
        configuration: S3ArchiveConfiguration,
        *,
        audit_store: ResultsStore | None = None,
        clock: Any = _utc_now_ms,
    ) -> None:
        self.client = client
        self.configuration = configuration
        self.audit_store = audit_store
        self.clock = clock
        self.prefix = configuration.prefix.strip("/")

    def _key(self, suffix: str) -> str:
        return f"{self.prefix}/{suffix}" if self.prefix else suffix

    def object_key(self, content_hash: Hash | str) -> str:
        digest = content_hash.hex if isinstance(content_hash, Hash) else Hash.from_hex(content_hash).hex
        return self._key(f"objects/sha256/{digest[:2]}/{digest[2:4]}/{digest}")

    def _retention_arguments(self) -> dict[str, Any]:
        retention = self.configuration.object_lock
        if retention is None:
            return {}
        now = self.clock()
        if isinstance(now, UtcInstant):
            now = now.root
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return {
            "ObjectLockMode": retention.mode,
            "ObjectLockRetainUntilDate": now + timedelta(days=retention.retention_days),
        }

    def put_stream(self, source: Any) -> ArchiveObject:
        digest = hashlib.sha256()
        byte_size = 0
        with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b") as temporary:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                if not isinstance(chunk, bytes):
                    raise TypeError("artifact streams must produce bytes")
                digest.update(chunk)
                byte_size += len(chunk)
                view = memoryview(chunk)
                while view:
                    written = temporary.write(view)
                    if written is None:
                        written = len(view)
                    if written <= 0:
                        raise OSError("archive temporary object made no write progress")
                    view = view[written:]
            object_hash = Hash.from_hex(digest.hexdigest())
            key = self.object_key(object_hash)
            temporary.seek(0)
            try:
                self.client.put_object(
                    Bucket=self.configuration.bucket,
                    Key=key,
                    Body=temporary,
                    ContentLength=byte_size,
                    IfNoneMatch="*",
                    Metadata={"sha256": object_hash.hex},
                    **self._retention_arguments(),
                )
            except Exception as error:
                if not _precondition_failed(error):
                    raise
                if self.object_size(object_hash) != byte_size:
                    raise OSError(f"existing S3 archive object has wrong size: {object_hash.hex}") from error
            return ArchiveObject(content_hash=object_hash, byte_size=byte_size)

    def put_bytes(self, content: bytes) -> ArchiveObject:
        return self.put_stream(io.BytesIO(content))

    def put_path(self, staging_root: str | Path, relative_path: str) -> ArchiveObject:
        path = normalized_staging_path(Path(staging_root), relative_path)
        with path.open("rb") as source:
            return self.put_stream(source)

    def open_object(self, content_hash: Hash | str) -> io.BytesIO:
        response = self.client.get_object(
            Bucket=self.configuration.bucket,
            Key=self.object_key(content_hash),
        )
        body = response["Body"]
        content = body.read() if hasattr(body, "read") else bytes(body)
        return io.BytesIO(content)

    def read_bytes(self, content_hash: Hash | str) -> bytes:
        with self.open_object(content_hash) as source:
            return source.read()

    def object_exists(self, content_hash: Hash | str) -> bool:
        try:
            self.client.head_object(
                Bucket=self.configuration.bucket,
                Key=self.object_key(content_hash),
            )
        except Exception as error:
            response = getattr(error, "response", None)
            if isinstance(response, dict) and response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                return False
            raise
        return True

    def object_size(self, content_hash: Hash | str) -> int:
        response = self.client.head_object(
            Bucket=self.configuration.bucket,
            Key=self.object_key(content_hash),
        )
        return int(response["ContentLength"])

    def _manifest_key(self, run_id: str) -> str:
        if not run_id or "/" in run_id or "\\" in run_id or run_id in {".", ".."}:
            raise ValueError("run_id must be a non-empty path-safe identifier")
        return self._key(f"manifests/{run_id}.canonical.json")

    def write_manifest(self, run_id: str, content: bytes) -> ArchiveObject:
        archived = self.put_bytes(content)
        key = self._manifest_key(run_id)
        try:
            self.client.put_object(
                Bucket=self.configuration.bucket,
                Key=key,
                Body=content,
                ContentLength=len(content),
                IfNoneMatch="*",
                Metadata={"sha256": archived.content_hash.hex},
                **self._retention_arguments(),
            )
        except Exception as error:
            if not _precondition_failed(error):
                raise
            existing = self.read_manifest(run_id)
            if existing != content:
                raise ImmutabilityError(f"manifest for run {run_id!r} already exists") from error
        return archived

    def read_manifest(self, run_id: str) -> bytes:
        response = self.client.get_object(
            Bucket=self.configuration.bucket,
            Key=self._manifest_key(run_id),
        )
        body = response["Body"]
        return body.read() if hasattr(body, "read") else bytes(body)

    def reject_immutable_operation(
        self, operation: str, archive_reference: str, requester: str
    ) -> None:
        operation = operation.lower()
        if operation not in {"modify", "overwrite", "delete"}:
            raise ValueError("operation must be modify, overwrite, or delete")
        if not requester.strip() or not archive_reference.strip():
            raise ValueError("requester and archive reference are required")
        if self.audit_store is not None:
            requested_at = self.clock()
            if isinstance(requested_at, datetime):
                requested_at = requested_at.replace(
                    microsecond=(requested_at.microsecond // 1000) * 1000
                )
                requested_at = UtcInstant(requested_at)
            self.audit_store.append(
                RecordType.AUDIT,
                "audit-record-v1",
                {
                    "event": "archive-immutable-operation-rejected",
                    "requester": requester,
                    "archive_reference": archive_reference,
                    "operation": operation,
                    "requested_at_utc": requested_at,
                },
                idempotency_key=f"archive-immutable-rejection:{uuid4()}",
            )
        raise ImmutabilityError("archived objects are immutable")

    def modify(self, archive_reference: str, requester: str, _value: object = None) -> None:
        self.reject_immutable_operation("modify", archive_reference, requester)

    def overwrite(self, archive_reference: str, requester: str, _value: object = None) -> None:
        self.reject_immutable_operation("overwrite", archive_reference, requester)

    def delete(self, archive_reference: str, requester: str) -> None:
        self.reject_immutable_operation("delete", archive_reference, requester)
