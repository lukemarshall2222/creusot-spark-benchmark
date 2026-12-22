"""Fail-closed PostgreSQL and filesystem archive backup/restore services."""

from __future__ import annotations

import hashlib
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import Field

from scbench.archive import FilesystemArchive
from scbench.core import Hash, StrictModel, canonical_payload_bytes
from scbench.store import PostgreSQLResultsStore, check_integrity
from scbench.study.models import ContentAddressedModel
from scbench.study.runtime import MigrationRunner, PrerequisiteUnavailable


class BackupObject(StrictModel):
    path: str = Field(min_length=1)
    byte_size: int = Field(ge=0)
    sha256: Hash


class BackupRecord(StrictModel):
    record_id: str
    record_type: str
    write_sequence: int = Field(ge=1)
    payload_hash: Hash
    content_hash: Hash


class StudyBackupManifest(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-services-backup-manifest-v1"
    schema_version: str = "study-services-backup-manifest-v1"
    postgres_server_version: int = Field(ge=180000)
    database_dump: BackupObject
    archive_bundle: BackupObject
    archive_objects: tuple[BackupObject, ...]
    records: tuple[BackupRecord, ...]
    correction_record_ids: tuple[str, ...]
    highest_write_sequence: int = Field(ge=0)


class RestoreResult(StrictModel):
    records_match: bool
    sequences_match: bool
    corrections_match: bool
    archive_objects_match: bool
    integrity_valid: bool
    restored_record_count: int = Field(ge=0)

    @property
    def valid(self) -> bool:
        return all(
            (
                self.records_match,
                self.sequences_match,
                self.corrections_match,
                self.archive_objects_match,
                self.integrity_valid,
            )
        )


def _sha256(path: Path) -> Hash:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return Hash.from_hex(digest.hexdigest())


def _file(path: Path, logical_path: str) -> BackupObject:
    return BackupObject(path=logical_path, byte_size=path.stat().st_size, sha256=_sha256(path))


def _archive_files(root: Path) -> tuple[BackupObject, ...]:
    if not root.is_dir():
        return ()
    return tuple(
        _file(path, path.relative_to(root).as_posix())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    )


def _write_archive_bundle(root: Path, destination: Path) -> None:
    with tarfile.open(destination, "w:gz", format=tarfile.PAX_FORMAT) as bundle:
        for path in sorted(root.rglob("*")) if root.is_dir() else ():
            if not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            info = bundle.gettarinfo(str(path), arcname=relative)
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = 0
            info.mode = 0o444
            with path.open("rb") as source:
                bundle.addfile(info, source)


def _safe_pg_invocation(dsn: str) -> tuple[str, dict[str, str]]:
    values = conninfo_to_dict(dsn)
    password = values.pop("password", None)
    environment = dict(os.environ)
    if password is not None:
        environment["PGPASSWORD"] = password
    return make_conninfo(**values), environment


def _run_pg_tool(executable: str, dsn: str, arguments: tuple[str, ...]) -> None:
    if not shutil_which(executable):
        raise PrerequisiteUnavailable(f"required PostgreSQL client executable is unavailable: {executable}")
    safe_dsn, environment = _safe_pg_invocation(dsn)
    result = subprocess.run(
        (executable, f"--dbname={safe_dsn}", *arguments),
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"{executable} failed"
        raise RuntimeError(detail)


def shutil_which(executable: str) -> str | None:
    import shutil

    return shutil.which(executable)


class BackupRestoreService:
    """Back up and restore exact database/archive state with hash comparison."""

    def __init__(
        self,
        *,
        admin_dsn: str | None,
        results: Any,
        archive_root: Path,
        source_root: Path,
    ) -> None:
        self.admin_dsn = admin_dsn
        self.results = results
        self.archive_root = archive_root
        self.source_root = source_root

    def _dsn(self) -> str:
        if self.admin_dsn is None:
            raise PrerequisiteUnavailable("SCBENCH_POSTGRES_ADMIN_DSN is required for backup/restore")
        return self.admin_dsn

    def backup(self, destination: Path) -> StudyBackupManifest:
        destination = destination.resolve()
        if destination.exists():
            manifest_path = destination / "manifest.json"
            if manifest_path.is_file():
                return self.verify_backup(destination)
            raise FileExistsError(f"backup destination already exists without a valid manifest: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".{destination.name}-", dir=destination.parent))
        try:
            dump = temporary / "database.dump"
            bundle = temporary / "archive.tar.gz"
            _run_pg_tool(
                "pg_dump",
                self._dsn(),
                ("--format=custom", "--no-owner", "--no-privileges", f"--file={dump}"),
            )
            _write_archive_bundle(self.archive_root, bundle)
            snapshot = self.results.records()
            records = tuple(
                BackupRecord(
                    record_id=str(item.record_id),
                    record_type=item.record_type.value,
                    write_sequence=item.write_sequence,
                    payload_hash=item.payload_hash,
                    content_hash=item.content_hash,
                )
                for item in snapshot
            )
            with psycopg.connect(self._dsn(), autocommit=True) as connection:
                version = connection.info.server_version
            if version < 180000:
                raise PrerequisiteUnavailable(
                    f"PostgreSQL 18 or later is required; observed server_version={version}"
                )
            archive_objects = _archive_files(self.archive_root)
            manifest = StudyBackupManifest(
                postgres_server_version=version,
                database_dump=_file(dump, "database.dump"),
                archive_bundle=_file(bundle, "archive.tar.gz"),
                archive_objects=archive_objects,
                records=records,
                correction_record_ids=tuple(
                    item.record_id for item in records if item.record_type == "correction-record"
                ),
                highest_write_sequence=max((item.write_sequence for item in records), default=0),
            )
            (temporary / "manifest.json").write_bytes(
                canonical_payload_bytes(manifest.model_dump(mode="json"))
            )
            os.replace(temporary, destination)
            return manifest
        except Exception:
            import shutil

            shutil.rmtree(temporary, ignore_errors=True)
            raise

    def verify_backup(self, backup: Path) -> StudyBackupManifest:
        manifest_path = backup / "manifest.json"
        manifest = StudyBackupManifest.model_validate_json(manifest_path.read_bytes())
        for item in (manifest.database_dump, manifest.archive_bundle):
            path = backup / item.path
            if not path.is_file() or path.stat().st_size != item.byte_size or _sha256(path) != item.sha256:
                raise ValueError(f"backup object hash/size mismatch: {item.path}")
        with tarfile.open(backup / manifest.archive_bundle.path, "r:gz") as bundle:
            members = tuple(member for member in bundle.getmembers() if member.isfile())
            actual_paths = {member.name for member in members}
            expected_paths = {item.path for item in manifest.archive_objects}
            if actual_paths != expected_paths:
                raise ValueError("archive bundle paths differ from backup manifest")
            expected = {item.path: item for item in manifest.archive_objects}
            for member in members:
                logical = PurePosixPath(member.name)
                if logical.is_absolute() or ".." in logical.parts:
                    raise ValueError(f"unsafe archive bundle path: {member.name}")
                stream = bundle.extractfile(member)
                assert stream is not None
                content = stream.read()
                item = expected[member.name]
                if len(content) != item.byte_size or Hash.from_hex(hashlib.sha256(content).hexdigest()) != item.sha256:
                    raise ValueError(f"archive bundle object mismatch: {member.name}")
        return manifest

    @staticmethod
    def _require_clean_database(dsn: str) -> None:
        with psycopg.connect(dsn, autocommit=True) as connection:
            if connection.info.server_version < 180000:
                raise PrerequisiteUnavailable("restore target must be PostgreSQL 18 or later")
            schemas = {
                row[0]
                for row in connection.execute(
                    "SELECT schema_name FROM information_schema.schemata "
                    "WHERE schema_name IN ('results_store','operations')"
                ).fetchall()
            }
            if "results_store" in schemas:
                count = connection.execute("SELECT count(*) FROM results_store.records").fetchone()[0]
                if count:
                    raise RuntimeError("restore target Results Store is not clean")
            if "operations" in schemas:
                count = connection.execute("SELECT count(*) FROM operations.run_queue").fetchone()[0]
                if count:
                    raise RuntimeError("restore target operations store is not clean")

    def restore(self, backup: Path, *, target_dsn: str, target_archive_root: Path) -> RestoreResult:
        manifest = self.verify_backup(backup)
        self._require_clean_database(target_dsn)
        if target_archive_root.exists() and any(target_archive_root.iterdir()):
            raise RuntimeError("restore target archive is not clean")
        target_archive_root.mkdir(parents=True, exist_ok=True)

        _run_pg_tool(
            "pg_restore",
            target_dsn,
            (
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                str(backup / manifest.database_dump.path),
            ),
        )
        MigrationRunner(target_dsn, self.source_root).apply()
        with tarfile.open(backup / manifest.archive_bundle.path, "r:gz") as bundle:
            for member in bundle.getmembers():
                if not member.isfile():
                    continue
                logical = PurePosixPath(member.name)
                if logical.is_absolute() or ".." in logical.parts:
                    raise ValueError(f"unsafe archive bundle path: {member.name}")
                destination = target_archive_root.joinpath(*logical.parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                stream = bundle.extractfile(member)
                assert stream is not None
                destination.write_bytes(stream.read())
                destination.chmod(0o444)

        with psycopg.connect(target_dsn, autocommit=True) as connection:
            connection.execute("SET ROLE scbench_app")
            restored_store = PostgreSQLResultsStore(connection)
            restored = restored_store.records()
            restored_records = tuple(
                BackupRecord(
                    record_id=str(item.record_id),
                    record_type=item.record_type.value,
                    write_sequence=item.write_sequence,
                    payload_hash=item.payload_hash,
                    content_hash=item.content_hash,
                )
                for item in restored
            )
            records_match = restored_records == manifest.records
            sequences_match = tuple(item.write_sequence for item in restored_records) == tuple(
                range(1, manifest.highest_write_sequence + 1)
            )
            corrections_match = tuple(
                item.record_id for item in restored_records if item.record_type == "correction-record"
            ) == manifest.correction_record_ids
            archive_match = _archive_files(target_archive_root) == manifest.archive_objects
            integrity = check_integrity(
                restored_store,
                archive=FilesystemArchive(target_archive_root),
            ).report.valid

        result = RestoreResult(
            records_match=records_match,
            sequences_match=sequences_match,
            corrections_match=corrections_match,
            archive_objects_match=archive_match,
            integrity_valid=integrity,
            restored_record_count=len(restored_records),
        )
        if not result.valid:
            raise RuntimeError(f"restored services differ from backup: {result.model_dump(mode='json')}")
        return result
