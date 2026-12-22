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

from scbench.archive import (
    ArtifactManifest,
    ArtifactManifestEntry,
    ArtifactManifestRef,
    ArtifactState,
    FilesystemArchive,
    build_manifest,
    commit_manifest,
)
from scbench.core import Hash, StrictModel, canonical_payload_bytes
from scbench.store import PostgreSQLResultsStore, RecordType, check_integrity
from scbench.store.corrections import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    original_value_hash,
)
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


class BackupCorrectionChain(StrictModel):
    target_record_id: str
    correction_record_ids: tuple[str, ...]


class PersistenceSmokeEvidence(StrictModel):
    smoke_id: str
    domain_record_id: str
    correction_record_id: str
    archive_index_record_id: str
    artifact_hash: Hash
    artifact_manifest_hash: Hash
    artifact_manifest_run_id: str
    created_record_count: int = Field(ge=3)
    created_artifact_count: int = Field(ge=1)


class StudyBackupManifest(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-services-backup-manifest-v1"
    schema_version: str = "study-services-backup-manifest-v1"
    postgres_server_version: int = Field(ge=180000)
    database_dump: BackupObject
    archive_bundle: BackupObject
    archive_objects: tuple[BackupObject, ...]
    artifact_manifests: tuple[BackupObject, ...] = ()
    records: tuple[BackupRecord, ...]
    correction_record_ids: tuple[str, ...]
    correction_chains: tuple[BackupCorrectionChain, ...] = ()
    highest_write_sequence: int = Field(ge=0)


class RestoreResult(StrictModel):
    records_match: bool
    sequences_match: bool
    corrections_match: bool
    archive_objects_match: bool
    artifact_manifests_match: bool
    migration_ledger_replayed: bool
    schema_ownership_valid: bool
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
                self.artifact_manifests_match,
                self.migration_ledger_replayed,
                self.schema_ownership_valid,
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


def _correction_chains(records: tuple[Any, ...]) -> tuple[BackupCorrectionChain, ...]:
    by_target: dict[str, list[str]] = {}
    for item in records:
        if item.record_type != RecordType.CORRECTION:
            continue
        payload = item.decoded_payload()
        target = str(payload["target_record_id"])
        by_target.setdefault(target, []).append(str(item.record_id))
    return tuple(
        BackupCorrectionChain(
            target_record_id=target,
            correction_record_ids=tuple(correction_ids),
        )
        for target, correction_ids in sorted(by_target.items())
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

    def create_persistence_smoke(self, smoke_id: str) -> PersistenceSmokeEvidence:
        """Append non-empty records, a Correction chain, and an artifact manifest."""

        if not smoke_id or "/" in smoke_id or "\\" in smoke_id:
            raise ValueError("smoke_id must be a non-empty path-safe identifier")
        domain = self.results.append(
            RecordType.TASK_VERSION,
            "wireup-persistence-domain-v1",
            {
                "smoke_id": smoke_id,
                "kind": "wireup-persistence-domain",
                "label": "before-correction",
            },
            idempotency_key=f"wireup-persistence-domain:{smoke_id}",
        )
        correction = CorrectionService(self.results).submit(
            CorrectionRecordPayload(
                target_record_id=domain.record_id,
                changes=(
                    CorrectionChange(
                        field="/label",
                        original_value_hash=original_value_hash("before-correction"),
                        replacement="after-correction",
                    ),
                ),
                reason="exercise immutable Correction chain during backup and restore",
                corrector="wireup-check",
                authorization="Task 3 persistence smoke",
            ),
            idempotency_key=f"wireup-persistence-correction:{smoke_id}",
        )
        archive = FilesystemArchive(self.archive_root, audit_store=self.results)
        content = f"scbench Task 3 persistence artifact {smoke_id}\n".encode()
        artifact = archive.put_bytes(content)
        manifest = build_manifest(
            smoke_id,
            (
                ArtifactManifestEntry(
                    logical_kind="WireUp_Evidence",
                    run_relative_path="wireup/evidence.txt",
                    media_type="text/plain",
                    byte_size=artifact.byte_size,
                    content_hash=artifact.content_hash,
                    producer_process="scbench",
                    producer_stage="wireup-persistence-smoke",
                    expected=True,
                    state=ArtifactState.OBSERVED,
                ),
            ),
        )
        manifest_ref = commit_manifest(archive, manifest)
        archive_index = self.results.append(
            RecordType.AUDIT,
            "wireup-archive-index-v1",
            {
                "smoke_id": smoke_id,
                "artifact_hash": artifact.content_hash.hex,
                "artifact_size": artifact.byte_size,
                "manifest_run_id": manifest_ref.run_id,
                "manifest_hash": manifest_ref.content_hash.hex,
                "manifest_size": manifest_ref.byte_size,
                "real_tool_evidence": False,
            },
            idempotency_key=f"wireup-persistence-archive:{smoke_id}",
        )
        return PersistenceSmokeEvidence(
            smoke_id=smoke_id,
            domain_record_id=str(domain.record_id),
            correction_record_id=str(correction.record_id),
            archive_index_record_id=str(archive_index.record_id),
            artifact_hash=artifact.content_hash,
            artifact_manifest_hash=manifest_ref.content_hash,
            artifact_manifest_run_id=manifest_ref.run_id,
            created_record_count=3,
            created_artifact_count=1,
        )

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
                artifact_manifests=tuple(
                    item for item in archive_objects if item.path.startswith("manifests/")
                ),
                records=records,
                correction_record_ids=tuple(
                    item.record_id for item in records if item.record_type == "correction-record"
                ),
                correction_chains=_correction_chains(snapshot),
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
        # The dump contains the source migration ledger.  Remove only that ledger
        # before replaying idempotent migrations so ownership and ACL statements
        # are applied to the restore target instead of being skipped as already run.
        with psycopg.connect(target_dsn, autocommit=True) as connection:
            connection.execute("DROP SCHEMA IF EXISTS scbench_migrations CASCADE")
        MigrationRunner(target_dsn, self.source_root).apply()
        migration_runner = MigrationRunner(target_dsn, self.source_root)
        with psycopg.connect(target_dsn, autocommit=True) as connection:
            expected_migrations = len(migration_runner.discover())
            installed_migrations = connection.execute(
                "SELECT count(*) FROM scbench_migrations.schema_versions"
            ).fetchone()[0]
            migration_ledger_replayed = installed_migrations == expected_migrations
            ownership = dict(
                connection.execute(
                    "SELECT nspname, pg_get_userbyid(nspowner) FROM pg_namespace "
                    "WHERE nspname IN ('results_store','operations') ORDER BY nspname"
                ).fetchall()
            )
            acl_checks = (
                connection.execute(
                    "SELECT has_schema_privilege('scbench_app','results_store','USAGE')"
                ).fetchone()[0],
                connection.execute(
                    "SELECT has_schema_privilege('scbench_operations','operations','USAGE')"
                ).fetchone()[0],
                not connection.execute(
                    "SELECT has_schema_privilege('public','results_store','USAGE')"
                ).fetchone()[0],
                not connection.execute(
                    "SELECT has_schema_privilege('public','operations','USAGE')"
                ).fetchone()[0],
            )
            schema_ownership_valid = ownership == {
                "operations": "scbench_operations",
                "results_store": "scbench_store_owner",
            } and all(acl_checks)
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
            restored_correction_ids = tuple(
                item.record_id for item in restored_records if item.record_type == "correction-record"
            )
            corrections_match = (
                restored_correction_ids == manifest.correction_record_ids
                and _correction_chains(restored) == manifest.correction_chains
            )
            restored_archive_objects = _archive_files(target_archive_root)
            archive_match = restored_archive_objects == manifest.archive_objects
            restored_manifests = tuple(
                item for item in restored_archive_objects if item.path.startswith("manifests/")
            )
            manifests_match = restored_manifests == manifest.artifact_manifests
            manifest_refs: list[ArtifactManifestRef] = []
            for item in restored_manifests:
                content = (target_archive_root / item.path).read_bytes()
                parsed = ArtifactManifest.model_validate_json(content)
                manifest_refs.append(
                    ArtifactManifestRef(
                        run_id=parsed.run_id,
                        byte_size=item.byte_size,
                        content_hash=item.sha256,
                    )
                )
            integrity = check_integrity(
                restored_store,
                archive=FilesystemArchive(target_archive_root),
                artifact_manifest_refs=tuple(manifest_refs),
            ).report.valid

        result = RestoreResult(
            records_match=records_match,
            sequences_match=sequences_match,
            corrections_match=corrections_match,
            archive_objects_match=archive_match,
            artifact_manifests_match=manifests_match,
            migration_ledger_replayed=migration_ledger_replayed,
            schema_ownership_valid=schema_ownership_valid,
            integrity_valid=integrity,
            restored_record_count=len(restored_records),
        )
        if not result.valid:
            raise RuntimeError(f"restored services differ from backup: {result.model_dump(mode='json')}")
        return result
