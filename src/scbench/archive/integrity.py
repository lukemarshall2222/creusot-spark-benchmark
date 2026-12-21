"""Streaming integrity checks for manifests, archive objects, and details."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from scbench.archive.detail import DetailObjectError, validate_detail_object
from scbench.archive.fs import ArtifactArchive
from scbench.archive.manifest import ArtifactManifest, ArtifactManifestRef, ArtifactState
from scbench.core import DetailObjectRef, Hash, StrictModel


class ArchiveIntegrityMismatch(StrictModel):
    kind: str
    archive_reference: str
    stored_hash: Hash | None = None
    recomputed_hash: Hash | None = None
    detail: str | None = None


class ArchiveIntegrityReport(StrictModel):
    manifests_checked: int
    objects_checked: int
    detail_objects_checked: int
    mismatches: tuple[ArchiveIntegrityMismatch, ...]
    valid: bool


def _rehash_object(archive: ArtifactArchive, digest: Hash) -> tuple[Hash, int]:
    hasher = hashlib.sha256()
    byte_size = 0
    with archive.open_object(digest) as source:
        while chunk := source.read(1024 * 1024):
            hasher.update(chunk)
            byte_size += len(chunk)
    return Hash.from_hex(hasher.hexdigest()), byte_size


def check_archive_integrity(
    archive: ArtifactArchive,
    manifest_refs: Iterable[ArtifactManifestRef],
    detail_refs: Iterable[DetailObjectRef] = (),
) -> ArchiveIntegrityReport:
    """Rehash every referenced object and validate every detail schema."""

    mismatches: list[ArchiveIntegrityMismatch] = []
    manifests_checked = 0
    objects_checked = 0
    detail_objects_checked = 0

    for reference in manifest_refs:
        manifests_checked += 1
        try:
            content = archive.read_manifest(reference.run_id)
        except (FileNotFoundError, KeyError, OSError) as error:
            mismatches.append(
                ArchiveIntegrityMismatch(
                    kind="manifest-absent",
                    archive_reference=f"manifest:{reference.run_id}",
                    stored_hash=reference.content_hash,
                    detail=str(error),
                )
            )
            continue
        actual_hash = Hash.from_hex(hashlib.sha256(content).hexdigest())
        if actual_hash != reference.content_hash or len(content) != reference.byte_size:
            mismatches.append(
                ArchiveIntegrityMismatch(
                    kind="manifest-corrupt",
                    archive_reference=f"manifest:{reference.run_id}",
                    stored_hash=reference.content_hash,
                    recomputed_hash=actual_hash,
                    detail=f"expected {reference.byte_size} bytes, found {len(content)}",
                )
            )
            continue
        try:
            manifest = ArtifactManifest.model_validate_json(content)
        except ValueError as error:
            mismatches.append(
                ArchiveIntegrityMismatch(
                    kind="manifest-schema",
                    archive_reference=f"manifest:{reference.run_id}",
                    stored_hash=reference.content_hash,
                    detail=str(error),
                )
            )
            continue
        if manifest.run_id != reference.run_id:
            mismatches.append(
                ArchiveIntegrityMismatch(
                    kind="manifest-run-id",
                    archive_reference=f"manifest:{reference.run_id}",
                    detail=f"manifest identifies run {manifest.run_id!r}",
                )
            )
        for entry in manifest.entries:
            if entry.state != ArtifactState.OBSERVED or entry.content_hash is None:
                continue
            objects_checked += 1
            archive_reference = entry.run_relative_path or entry.content_hash.hex
            try:
                actual, byte_size = _rehash_object(archive, entry.content_hash)
            except (FileNotFoundError, KeyError, OSError) as error:
                mismatches.append(
                    ArchiveIntegrityMismatch(
                        kind="object-absent",
                        archive_reference=archive_reference,
                        stored_hash=entry.content_hash,
                        detail=str(error),
                    )
                )
                continue
            if actual != entry.content_hash or byte_size != entry.byte_size:
                mismatches.append(
                    ArchiveIntegrityMismatch(
                        kind="object-corrupt",
                        archive_reference=archive_reference,
                        stored_hash=entry.content_hash,
                        recomputed_hash=actual,
                        detail=f"expected {entry.byte_size} bytes, found {byte_size}",
                    )
                )

    for reference in detail_refs:
        detail_objects_checked += 1
        try:
            validate_detail_object(archive, reference)
        except (DetailObjectError, FileNotFoundError, KeyError, OSError) as error:
            mismatches.append(
                ArchiveIntegrityMismatch(
                    kind="detail-object",
                    archive_reference=f"detail:{reference.role}:{reference.content_hash.hex}",
                    stored_hash=reference.content_hash,
                    detail=str(error),
                )
            )

    return ArchiveIntegrityReport(
        manifests_checked=manifests_checked,
        objects_checked=objects_checked,
        detail_objects_checked=detail_objects_checked,
        mismatches=tuple(mismatches),
        valid=not mismatches,
    )
