"""Immutable content-addressed filesystem artifact archive."""

from __future__ import annotations

import hashlib
import io
import os
import stat
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Protocol
from uuid import uuid4

from scbench.core import Hash, UtcInstant
from scbench.store.client import ImmutabilityError, RecordType, ResultsStore, _utc_now_ms


@dataclass(frozen=True, slots=True)
class ArchiveObject:
    """Address and size of one immutable archive object."""

    content_hash: Hash
    byte_size: int

    @property
    def archive_reference(self) -> str:
        return f"sha256:{self.content_hash.hex}"


class ArtifactArchive(Protocol):
    """Interface shared by filesystem and S3-compatible archives."""

    def put_stream(self, source: BinaryIO) -> ArchiveObject: ...

    def put_bytes(self, content: bytes) -> ArchiveObject: ...

    def put_path(self, staging_root: str | Path, relative_path: str) -> ArchiveObject: ...

    def open_object(self, content_hash: Hash | str) -> BinaryIO: ...

    def object_exists(self, content_hash: Hash | str) -> bool: ...

    def object_size(self, content_hash: Hash | str) -> int: ...

    def write_manifest(self, run_id: str, content: bytes) -> ArchiveObject: ...

    def read_manifest(self, run_id: str) -> bytes: ...

    def reject_immutable_operation(
        self, operation: str, archive_reference: str, requester: str
    ) -> None: ...


def _hash_hex(value: Hash | str) -> str:
    digest = value.hex if isinstance(value, Hash) else value
    return Hash.from_hex(digest).hex


def normalized_staging_path(staging_root: Path, relative_path: str) -> Path:
    """Resolve a safe regular file under ``staging_root``.

    Absolute paths, parent traversal, escaping symlinks, and non-regular files
    are rejected before any bytes are archived.
    """

    if not relative_path or "\\" in relative_path:
        raise ValueError("artifact path must be a non-empty POSIX relative path")
    logical = PurePosixPath(relative_path)
    if logical.is_absolute() or any(part in {"", ".", ".."} for part in logical.parts):
        raise ValueError("artifact path must be normalized beneath the staging root")

    root = staging_root.resolve(strict=True)
    candidate = staging_root.joinpath(*logical.parts)
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as error:
        raise FileNotFoundError(f"artifact does not exist: {relative_path}") from error
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError("artifact path or symbolic link escapes the staging root") from error

    mode = resolved.stat().st_mode
    if stat.S_ISSOCK(mode):
        raise ValueError("socket artifacts are not accepted")
    if stat.S_ISCHR(mode) or stat.S_ISBLK(mode):
        raise ValueError("device artifacts are not accepted")
    if not stat.S_ISREG(mode):
        raise ValueError("artifact must resolve to a regular file")
    return resolved


def _write_all(destination: BinaryIO, data: bytes) -> None:
    """Handle file-like objects that perform short writes."""

    view = memoryview(data)
    while view:
        written = destination.write(view)
        if written is None:
            written = len(view)
        if written <= 0:
            raise OSError("archive temporary object made no write progress")
        view = view[written:]


class FilesystemArchive:
    """A local SHA-256 archive that atomically creates and never overwrites."""

    def __init__(self, root: str | Path, *, audit_store: ResultsStore | None = None) -> None:
        self.root = Path(root)
        self.objects_root = self.root / "objects" / "sha256"
        self.manifests_root = self.root / "manifests"
        self.temporary_root = self.root / ".tmp"
        self.objects_root.mkdir(parents=True, exist_ok=True)
        self.manifests_root.mkdir(parents=True, exist_ok=True)
        self.temporary_root.mkdir(parents=True, exist_ok=True)
        self.audit_store = audit_store

    def object_path(self, content_hash: Hash | str) -> Path:
        digest = _hash_hex(content_hash)
        return self.objects_root / digest[:2] / digest[2:4] / digest

    def put_stream(self, source: BinaryIO) -> ArchiveObject:
        digest = hashlib.sha256()
        byte_size = 0
        descriptor, temporary_name = tempfile.mkstemp(prefix="object-", dir=self.temporary_root)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as destination:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    if not isinstance(chunk, bytes):
                        raise TypeError("artifact streams must produce bytes")
                    digest.update(chunk)
                    byte_size += len(chunk)
                    _write_all(destination, chunk)
                destination.flush()
                os.fsync(destination.fileno())

            object_hash = Hash.from_hex(digest.hexdigest())
            final = self.object_path(object_hash)
            final.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(temporary, final)
            except FileExistsError:
                # The key is the digest. Existing content is never opened for writing.
                if final.stat().st_size != byte_size:
                    raise OSError(f"existing archive object has wrong size: {object_hash.hex}")
            else:
                try:
                    directory_fd = os.open(final.parent, os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    # Some filesystems do not permit directory fsync. The atomic link
                    # still provides create-if-absent semantics.
                    pass
            return ArchiveObject(content_hash=object_hash, byte_size=byte_size)
        finally:
            temporary.unlink(missing_ok=True)

    def put_bytes(self, content: bytes) -> ArchiveObject:
        return self.put_stream(io.BytesIO(content))

    def put_path(self, staging_root: str | Path, relative_path: str) -> ArchiveObject:
        path = normalized_staging_path(Path(staging_root), relative_path)
        with path.open("rb") as source:
            return self.put_stream(source)

    def open_object(self, content_hash: Hash | str) -> BinaryIO:
        return self.object_path(content_hash).open("rb")

    def read_bytes(self, content_hash: Hash | str) -> bytes:
        with self.open_object(content_hash) as source:
            return source.read()

    def object_exists(self, content_hash: Hash | str) -> bool:
        return self.object_path(content_hash).is_file()

    def object_size(self, content_hash: Hash | str) -> int:
        return self.object_path(content_hash).stat().st_size

    def iter_object_chunks(
        self, content_hash: Hash | str, *, chunk_size: int = 1024 * 1024
    ) -> Iterator[bytes]:
        with self.open_object(content_hash) as source:
            while chunk := source.read(chunk_size):
                yield chunk

    def _manifest_path(self, run_id: str) -> Path:
        if not run_id or "/" in run_id or "\\" in run_id or run_id in {".", ".."}:
            raise ValueError("run_id must be a non-empty path-safe identifier")
        return self.manifests_root / f"{run_id}.canonical.json"

    def write_manifest(self, run_id: str, content: bytes) -> ArchiveObject:
        reference = self.put_bytes(content)
        path = self._manifest_path(run_id)
        descriptor, temporary_name = tempfile.mkstemp(prefix="manifest-", dir=self.temporary_root)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as destination:
                _write_all(destination, content)
                destination.flush()
                os.fsync(destination.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                existing = path.read_bytes()
                if existing != content:
                    raise ImmutabilityError(f"manifest for run {run_id!r} already exists")
            return reference
        finally:
            temporary.unlink(missing_ok=True)

    def read_manifest(self, run_id: str) -> bytes:
        return self._manifest_path(run_id).read_bytes()

    def reject_immutable_operation(
        self, operation: str, archive_reference: str, requester: str
    ) -> None:
        operation = operation.lower()
        if operation not in {"modify", "overwrite", "delete"}:
            raise ValueError("operation must be modify, overwrite, or delete")
        if not requester.strip() or not archive_reference.strip():
            raise ValueError("requester and archive reference are required")
        if self.audit_store is not None:
            self.audit_store.append(
                RecordType.AUDIT,
                "audit-record-v1",
                {
                    "event": "archive-immutable-operation-rejected",
                    "requester": requester,
                    "archive_reference": archive_reference,
                    "operation": operation,
                    "requested_at_utc": UtcInstant(_utc_now_ms()),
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
