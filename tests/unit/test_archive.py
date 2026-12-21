from __future__ import annotations

import hashlib
import io
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import polars as pl
import pytest

from scbench.archive import (
    ArtifactExpectation,
    ArtifactState,
    DetailObjectError,
    DetailRole,
    FilesystemArchive,
    S3Archive,
    S3ArchiveConfiguration,
    S3ObjectLockRetention,
    archive_expected_artifacts,
    archive_solution_commit,
    build_manifest,
    check_archive_integrity,
    commit_manifest,
    create_archive,
    deterministic_parquet_bytes,
    normalized_staging_path,
    read_detail_object,
    write_detail_object,
)
from scbench.archive.fs import _write_all
from scbench.core import Hash
from scbench.store import ImmutabilityError, InMemoryResultsStore, RecordType, check_integrity


class ShortWriter(io.BytesIO):
    def write(self, data: bytes | memoryview) -> int:
        return super().write(bytes(data[: max(1, len(data) // 3)]))


def test_filesystem_archive_streams_short_writes_and_deduplicates(tmp_path: Path) -> None:
    writer = ShortWriter()
    _write_all(writer, b"abcdefghijk")
    assert writer.getvalue() == b"abcdefghijk"

    archive = FilesystemArchive(tmp_path / "archive")
    first = archive.put_stream(io.BytesIO(b"same content"))
    object_path = archive.object_path(first.content_hash)
    inode = object_path.stat().st_ino
    second = archive.put_bytes(b"same content")

    assert first == second
    assert object_path.stat().st_ino == inode
    assert archive.read_bytes(first.content_hash) == b"same content"
    assert object_path == (
        tmp_path
        / "archive"
        / "objects"
        / "sha256"
        / first.content_hash.hex[:2]
        / first.content_hash.hex[2:4]
        / first.content_hash.hex
    )


def test_staging_paths_reject_escape_links_devices_and_sockets(tmp_path: Path) -> None:
    root = tmp_path / "staging"
    root.mkdir()
    (root / "good.txt").write_text("ok")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    (root / "escape").symlink_to(outside)

    assert normalized_staging_path(root, "good.txt") == (root / "good.txt").resolve()
    for invalid in ("/etc/passwd", "../outside.txt", "escape"):
        with pytest.raises(ValueError):
            normalized_staging_path(root, invalid)

    fifo = root / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="regular file"):
        normalized_staging_path(root, "fifo")


def test_archive_immutable_request_appends_audit_record(tmp_path: Path) -> None:
    store = InMemoryResultsStore()
    archive = FilesystemArchive(tmp_path, audit_store=store)
    archived = archive.put_bytes(b"immutable")

    with pytest.raises(ImmutabilityError, match="immutable"):
        archive.delete(archived.archive_reference, "reviewer-1")

    assert archive.read_bytes(archived.content_hash) == b"immutable"
    audit = store.records(RecordType.AUDIT)[0].decoded_payload()
    assert audit["requester"] == "reviewer-1"
    assert audit["archive_reference"] == archived.archive_reference
    assert audit["operation"] == "delete"


def test_expected_artifacts_record_missing_and_failed_writes_without_placeholders(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "tool.log").write_bytes(b"log")

    class PermissionArchive(FilesystemArchive):
        def put_path(self, staging_root: str | Path, relative_path: str):  # type: ignore[no-untyped-def]
            raise PermissionError("denied")

    archive = PermissionArchive(tmp_path / "archive")
    entries = archive_expected_artifacts(
        archive,
        staging,
        [
            ArtifactExpectation(
                logical_kind="log",
                path_pattern="tool.log",
                media_type="text/plain",
                producer_process="tool",
                producer_stage="verification",
            ),
            ArtifactExpectation(
                logical_kind="Solver_Input",
                path_pattern="solver.smt2",
                media_type="application/smtlib2",
                root_goal_id="g1",
                attempt_node_id="n1",
                solver_name="z3",
            ),
        ],
    )

    assert [entry.state for entry in entries] == [ArtifactState.MISSING, ArtifactState.WRITE_FAILED]
    assert all(entry.content_hash is None and entry.byte_size is None for entry in entries)
    missing_solver = next(entry for entry in entries if entry.logical_kind == "Solver_Input")
    assert (missing_solver.root_goal_id, missing_solver.attempt_node_id, missing_solver.solver_name) == (
        "g1",
        "n1",
        "z3",
    )


def test_solution_snapshot_archives_tracked_commit_without_git_identities(tmp_path: Path) -> None:
    repository = tmp_path / "repo"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    (repository / "tracked.txt").write_text("tracked\n")
    (repository / "tracked.txt").chmod(0o755)
    (repository / "untracked.txt").write_text("not archived\n")
    subprocess.run(["git", "-C", str(repository), "add", "tracked.txt"], check=True)
    environment = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Participant P1",
        "GIT_AUTHOR_EMAIL": "p1@example.invalid",
        "GIT_COMMITTER_NAME": "Participant P1",
        "GIT_COMMITTER_EMAIL": "p1@example.invalid",
        "GIT_AUTHOR_DATE": "2025-01-02T03:04:05+00:00",
        "GIT_COMMITTER_DATE": "2025-01-02T03:04:05+00:00",
    }
    subprocess.run(
        ["git", "-C", str(repository), "commit", "-q", "-m", "snapshot"],
        check=True,
        env=environment,
    )
    archive = FilesystemArchive(tmp_path / "archive")

    commit, timestamp, entries = archive_solution_commit(archive, repository, "HEAD")
    manifest = build_manifest(
        "run-source",
        entries,
        solution_commit_hash=commit,
        solution_committer_timestamp_utc=timestamp,
    )

    assert len(commit) == 40
    assert str(timestamp) == "2025-01-02T03:04:05.000Z"
    assert [entry.run_relative_path for entry in entries] == ["solution/tracked.txt"]
    assert entries[0].source_original_path == "tracked.txt"
    assert entries[0].source_canonical_key == "tracked.txt"
    assert entries[0].executable_file is True
    serialized = manifest.canonical_bytes()
    assert b"Participant P1" not in serialized
    assert b"example.invalid" not in serialized


def _root_goal_rows() -> list[dict[str, object]]:
    return [
        {
            "run_id": "run-1",
            "goal_id": "g2",
            "source_path": "src/main.rs",
            "source_line": 20,
            "category": "assertion",
            "outcome": "proved",
        },
        {
            "run_id": "run-1",
            "goal_id": "g1",
            "source_path": "src/main.rs",
            "source_line": 10,
            "category": "postcondition",
            "outcome": "unproved",
        },
    ]


def test_detail_objects_are_byte_identical_sorted_and_readable(tmp_path: Path) -> None:
    archive = FilesystemArchive(tmp_path / "archive")
    forward = _root_goal_rows()
    reverse = list(reversed(forward))

    first_bytes, _, _ = deterministic_parquet_bytes(DetailRole.ROOT_GOALS, forward)
    second_bytes, _, _ = deterministic_parquet_bytes(DetailRole.ROOT_GOALS, reverse)
    first = write_detail_object(archive, DetailRole.ROOT_GOALS, forward)
    second = write_detail_object(archive, DetailRole.ROOT_GOALS, reverse)
    frame = read_detail_object(archive, first)

    assert first_bytes == second_bytes
    assert first == second
    assert frame["goal_id"].to_list() == ["g1", "g2"]
    assert frame.columns[0:4] == ["run_id", "goal_id", "native_id", "source_path"]


def test_archive_integrity_finds_missing_bits_manifest_and_detail_corruption(
    tmp_path: Path,
) -> None:
    archive = FilesystemArchive(tmp_path / "archive")
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "tool.log").write_bytes(b"evidence")
    entries = archive_expected_artifacts(
        archive,
        staging,
        [ArtifactExpectation(logical_kind="log", path_pattern="tool.log", media_type="text/plain")],
    )
    manifest = build_manifest("run-1", entries)
    manifest_ref = commit_manifest(archive, manifest)
    detail_ref = write_detail_object(archive, DetailRole.ROOT_GOALS, _root_goal_rows())

    clean = check_archive_integrity(archive, [manifest_ref], [detail_ref])
    assert clean.valid

    object_path = archive.object_path(entries[0].content_hash)
    object_path.write_bytes(b"tampered")
    corrupted = check_archive_integrity(archive, [manifest_ref], [detail_ref])
    assert {item.kind for item in corrupted.mismatches} == {"object-corrupt"}

    object_path.unlink()
    missing = check_archive_integrity(archive, [manifest_ref], [detail_ref])
    assert {item.kind for item in missing.mismatches} == {"object-absent"}

    detail_path = archive.object_path(detail_ref.content_hash)
    detail_path.write_bytes(b"not parquet")
    detail_corrupt = check_archive_integrity(archive, [manifest_ref], [detail_ref])
    assert "detail-object" in {item.kind for item in detail_corrupt.mismatches}
    with pytest.raises(DetailObjectError):
        read_detail_object(archive, detail_ref)

    archive._manifest_path("run-1").write_bytes(b"{}")
    manifest_corrupt = check_archive_integrity(archive, [manifest_ref], [detail_ref])
    assert "manifest-corrupt" in {item.kind for item in manifest_corrupt.mismatches}


def test_store_integrity_includes_archive_and_detail_results(tmp_path: Path) -> None:
    store = InMemoryResultsStore()
    store.append(RecordType.RUN, "v1", {"status": "complete"}, idempotency_key="run")
    archive = FilesystemArchive(tmp_path / "archive")
    manifest = build_manifest("run", ())
    manifest_ref = commit_manifest(archive, manifest)
    detail_ref = write_detail_object(archive, DetailRole.ROOT_GOALS, _root_goal_rows())

    result = check_integrity(
        store,
        archive=archive,
        artifact_manifest_refs=[manifest_ref],
        detail_object_refs=[detail_ref],
    )

    assert result.report.valid
    assert result.report.archive_manifests_checked == 1
    assert result.report.detail_objects_checked == 1


class PreconditionFailed(Exception):
    def __init__(self) -> None:
        self.response = {
            "Error": {"Code": "PreconditionFailed"},
            "ResponseMetadata": {"HTTPStatusCode": 412},
        }


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.put_calls: list[dict[str, object]] = []

    def put_object(self, **kwargs: object) -> None:
        key = (str(kwargs["Bucket"]), str(kwargs["Key"]))
        if kwargs.get("IfNoneMatch") == "*" and key in self.objects:
            raise PreconditionFailed()
        body = kwargs["Body"]
        self.objects[key] = body.read() if hasattr(body, "read") else bytes(body)  # type: ignore[arg-type]
        self.put_calls.append(kwargs)

    def get_object(self, **kwargs: object) -> dict[str, io.BytesIO]:
        return {"Body": io.BytesIO(self.objects[(str(kwargs["Bucket"]), str(kwargs["Key"]))])}

    def head_object(self, **kwargs: object) -> dict[str, int]:
        return {"ContentLength": len(self.objects[(str(kwargs["Bucket"]), str(kwargs["Key"]))])}


def test_s3_backend_conditionally_creates_and_applies_configured_object_lock() -> None:
    client = FakeS3Client()
    configuration = S3ArchiveConfiguration(
        bucket="evidence",
        prefix="study",
        object_lock=S3ObjectLockRetention(mode="COMPLIANCE", retention_days=30),
    )
    archive = S3Archive(
        client,
        configuration,
        clock=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
    )

    first = archive.put_bytes(b"object")
    second = archive.put_bytes(b"object")

    assert first == second
    assert len(client.objects) == 1
    assert client.put_calls[0]["IfNoneMatch"] == "*"
    assert client.put_calls[0]["ObjectLockMode"] == "COMPLIANCE"
    assert archive.read_bytes(first.content_hash) == b"object"
