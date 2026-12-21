"""Immutable raw-artifact archives and deterministic detail objects."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from scbench.archive.detail import (
    DETAIL_SCHEMAS,
    DetailObjectError,
    DetailRole,
    deterministic_parquet_bytes,
    read_detail_object,
    validate_detail_object,
    write_detail_object,
)
from scbench.archive.fs import (
    ArchiveObject,
    ArtifactArchive,
    FilesystemArchive,
    normalized_staging_path,
)
from scbench.archive.integrity import (
    ArchiveIntegrityMismatch,
    ArchiveIntegrityReport,
    check_archive_integrity,
)
from scbench.archive.manifest import (
    ARTIFACT_MANIFEST_SCHEMA_VERSION,
    ArtifactExpectation,
    ArtifactManifest,
    ArtifactManifestEntry,
    ArtifactManifestRef,
    ArtifactState,
    archive_expected_artifacts,
    archive_solution_commit,
    build_manifest,
    commit_manifest,
    manifest_digest,
)
from scbench.archive.s3 import (
    S3Archive,
    S3ArchiveConfiguration,
    S3Client,
    S3ObjectLockRetention,
)
from scbench.core import StrictModel
from scbench.store.client import ResultsStore


class FilesystemArchiveConfiguration(StrictModel):
    backend: Literal["filesystem"] = "filesystem"
    root: str = Field(min_length=1)


class S3BackendConfiguration(S3ArchiveConfiguration):
    backend: Literal["s3"] = "s3"


ArchiveBackendConfiguration = Annotated[
    FilesystemArchiveConfiguration | S3BackendConfiguration,
    Field(discriminator="backend"),
]


def create_archive(
    configuration: FilesystemArchiveConfiguration | S3BackendConfiguration,
    *,
    s3_client: S3Client | None = None,
    audit_store: ResultsStore | None = None,
) -> FilesystemArchive | S3Archive:
    """Select the configured archive backend without an implicit fallback."""

    if isinstance(configuration, FilesystemArchiveConfiguration):
        return FilesystemArchive(Path(configuration.root), audit_store=audit_store)
    if s3_client is None:
        raise ValueError("the S3 archive backend requires an S3-compatible client")
    return S3Archive(s3_client, configuration, audit_store=audit_store)


__all__ = [
    "ARTIFACT_MANIFEST_SCHEMA_VERSION",
    "DETAIL_SCHEMAS",
    "ArchiveBackendConfiguration",
    "ArchiveIntegrityMismatch",
    "ArchiveIntegrityReport",
    "ArchiveObject",
    "ArtifactArchive",
    "ArtifactExpectation",
    "ArtifactManifest",
    "ArtifactManifestEntry",
    "ArtifactManifestRef",
    "ArtifactState",
    "DetailObjectError",
    "DetailRole",
    "FilesystemArchive",
    "FilesystemArchiveConfiguration",
    "S3Archive",
    "S3ArchiveConfiguration",
    "S3BackendConfiguration",
    "S3Client",
    "S3ObjectLockRetention",
    "archive_expected_artifacts",
    "archive_solution_commit",
    "build_manifest",
    "check_archive_integrity",
    "commit_manifest",
    "create_archive",
    "deterministic_parquet_bytes",
    "manifest_digest",
    "normalized_staging_path",
    "read_detail_object",
    "validate_detail_object",
    "write_detail_object",
]
