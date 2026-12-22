from __future__ import annotations

import hashlib
import tarfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from scbench.core import Hash, canonical_payload_bytes
from scbench.study.backup import BackupObject, BackupRestoreService, StudyBackupManifest

ROOT = Path(__file__).resolve().parents[2]


def digest(content: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(content).hexdigest())


def make_backup(tmp_path: Path) -> tuple[Path, StudyBackupManifest]:
    backup = tmp_path / "backup"
    backup.mkdir()
    dump = b"postgres-custom-dump"
    archived = b"artifact-bytes"
    (backup / "database.dump").write_bytes(dump)
    source = tmp_path / "source-object"
    source.write_bytes(archived)
    with tarfile.open(backup / "archive.tar.gz", "w:gz") as bundle:
        bundle.add(source, arcname="objects/sha256/aa/object")
    archive_bundle = (backup / "archive.tar.gz").read_bytes()
    manifest = StudyBackupManifest(
        postgres_server_version=180001,
        database_dump=BackupObject(
            path="database.dump", byte_size=len(dump), sha256=digest(dump)
        ),
        archive_bundle=BackupObject(
            path="archive.tar.gz",
            byte_size=len(archive_bundle),
            sha256=digest(archive_bundle),
        ),
        archive_objects=(
            BackupObject(
                path="objects/sha256/aa/object",
                byte_size=len(archived),
                sha256=digest(archived),
            ),
        ),
        records=(),
        correction_record_ids=(),
        highest_write_sequence=0,
    )
    (backup / "manifest.json").write_bytes(
        canonical_payload_bytes(manifest.model_dump(mode="json"))
    )
    return backup, manifest


def service() -> BackupRestoreService:
    return BackupRestoreService(
        admin_dsn=None,
        results=object(),
        archive_root=Path("/unused"),
        source_root=ROOT / "src/scbench",
    )


def test_backup_manifest_verifies_database_bundle_and_each_archive_object(tmp_path: Path) -> None:
    backup, expected = make_backup(tmp_path)

    observed = service().verify_backup(backup)

    assert observed == expected
    assert observed.content_hash is not None


def test_backup_manifest_content_hash_rejects_field_substitution(tmp_path: Path) -> None:
    _backup, manifest = make_backup(tmp_path)
    payload = manifest.model_dump(mode="json")
    payload["highest_write_sequence"] = 1

    with pytest.raises(ValidationError, match="content_hash"):
        StudyBackupManifest.model_validate(payload)


def test_restore_fails_closed_on_archive_mismatch_before_touching_target(tmp_path: Path) -> None:
    backup, _manifest = make_backup(tmp_path)
    with (backup / "archive.tar.gz").open("ab") as stream:
        stream.write(b"corruption")
    target = tmp_path / "target-archive"

    with pytest.raises(ValueError, match="hash/size mismatch"):
        service().restore(
            backup,
            target_dsn="postgresql://127.0.0.1:1/never-contact",
            target_archive_root=target,
        )

    assert not target.exists()
