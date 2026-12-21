"""Artifact manifests, expected-artifact checks, and source snapshots."""

from __future__ import annotations

import fnmatch
import hashlib
import subprocess
from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Self

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, UtcInstant, canonical_payload_bytes
from scbench.config.models import PathPortabilityRules
from scbench.controller.snapshot import load_git_portable_snapshot
from scbench.archive.fs import ArchiveObject, ArtifactArchive, normalized_staging_path

ARTIFACT_MANIFEST_SCHEMA_VERSION = "artifact-manifest-v1"


class ArtifactState(StrEnum):
    OBSERVED = "observed"
    MISSING = "missing"
    WRITE_FAILED = "write-failed"


class ArtifactExpectation(StrictModel):
    """One required or optional artifact instance expected from a run."""

    logical_kind: str = Field(min_length=1)
    path_pattern: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    required: bool = True
    producer_process: str | None = None
    producer_stage: str | None = None
    root_goal_id: str | None = None
    attempt_node_id: str | None = None
    solver_name: str | None = None
    solver_version: str | None = None
    solver_binary_hash: Hash | None = None

    @model_validator(mode="after")
    def validate_solver_input_identity(self) -> Self:
        if self.logical_kind == "Solver_Input" and self.required:
            missing = [
                name
                for name, value in (
                    ("root_goal_id", self.root_goal_id),
                    ("attempt_node_id", self.attempt_node_id),
                    ("solver_name", self.solver_name),
                )
                if value is None
            ]
            if missing:
                raise ValueError(
                    "required Solver_Input expectation needs " + ", ".join(missing)
                )
        _validate_pattern(self.path_pattern)
        return self


class ArtifactManifestEntry(StrictModel):
    logical_kind: str = Field(min_length=1)
    run_relative_path: str | None = None
    media_type: str = Field(min_length=1)
    byte_size: int | None = Field(default=None, ge=0)
    content_hash: Hash | None = None
    producer_process: str | None = None
    producer_stage: str | None = None
    root_goal_id: str | None = None
    attempt_node_id: str | None = None
    solver_name: str | None = None
    solver_version: str | None = None
    solver_binary_hash: Hash | None = None
    expected: bool
    state: ArtifactState
    missing_reason: str | None = None
    source_original_path: str | None = None
    source_canonical_key: str | None = None
    executable_file: bool | None = None

    @model_validator(mode="after")
    def validate_state(self) -> Self:
        if self.state == ArtifactState.OBSERVED:
            if self.run_relative_path is None or self.byte_size is None or self.content_hash is None:
                raise ValueError("observed artifacts require path, size, and content hash")
            if self.missing_reason is not None:
                raise ValueError("observed artifacts cannot have a missing reason")
        else:
            if self.byte_size is not None or self.content_hash is not None:
                raise ValueError("missing artifacts cannot identify a fabricated archive object")
            if not self.missing_reason:
                raise ValueError("missing artifacts require a reason")
        if self.logical_kind == "Solver_Input" and self.state != ArtifactState.OBSERVED:
            if not self.root_goal_id or not self.attempt_node_id or not self.solver_name:
                raise ValueError(
                    "missing Solver_Input must identify root goal, attempt node, and Solver"
                )
        if self.logical_kind == "Solution":
            if (
                self.source_original_path is None
                or self.source_canonical_key is None
                or self.executable_file is None
            ):
                raise ValueError(
                    "Solution snapshot entries require original path, canonical key, and executable designation"
                )
        elif any(
            value is not None
            for value in (
                self.source_original_path,
                self.source_canonical_key,
                self.executable_file,
            )
        ):
            raise ValueError("portable source fields belong only to Solution entries")
        if self.run_relative_path is not None:
            _validate_relative_path(self.run_relative_path)
        return self


class ArtifactManifest(StrictModel):
    schema_version: str = ARTIFACT_MANIFEST_SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    entries: tuple[ArtifactManifestEntry, ...]
    solution_commit_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{40,64}$")
    solution_committer_timestamp_utc: UtcInstant | None = None
    incomplete_artifacts: bool

    @model_validator(mode="after")
    def validate_exact_paths(self) -> Self:
        observed = [entry.run_relative_path for entry in self.entries if entry.state == ArtifactState.OBSERVED]
        if len(observed) != len(set(observed)):
            raise ValueError("an artifact path may occur only once in a manifest")
        expected_incomplete = any(
            entry.expected and entry.state != ArtifactState.OBSERVED for entry in self.entries
        )
        if self.incomplete_artifacts != expected_incomplete:
            raise ValueError("incomplete_artifacts must exactly reflect missing required entries")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_payload_bytes(self)


class ArtifactManifestRef(StrictModel):
    run_id: str = Field(min_length=1)
    schema_version: str = ARTIFACT_MANIFEST_SCHEMA_VERSION
    byte_size: int = Field(ge=0)
    content_hash: Hash


def _validate_relative_path(value: str) -> None:
    path = PurePosixPath(value)
    if not value or "\\" in value or path.is_absolute() or any(
        part in {"", ".", ".."} for part in path.parts
    ):
        raise ValueError("artifact path must be a normalized POSIX relative path")


def _validate_pattern(value: str) -> None:
    _validate_relative_path(value)


def _entry_from_expectation(
    expectation: ArtifactExpectation,
    *,
    path: str | None,
    state: ArtifactState,
    archived: ArchiveObject | None = None,
    reason: str | None = None,
) -> ArtifactManifestEntry:
    return ArtifactManifestEntry(
        logical_kind=expectation.logical_kind,
        run_relative_path=path,
        media_type=expectation.media_type,
        byte_size=archived.byte_size if archived else None,
        content_hash=archived.content_hash if archived else None,
        producer_process=expectation.producer_process,
        producer_stage=expectation.producer_stage,
        root_goal_id=expectation.root_goal_id,
        attempt_node_id=expectation.attempt_node_id,
        solver_name=expectation.solver_name,
        solver_version=expectation.solver_version,
        solver_binary_hash=expectation.solver_binary_hash,
        expected=expectation.required,
        state=state,
        missing_reason=reason,
    )


def archive_expected_artifacts(
    archive: ArtifactArchive,
    staging_root: str | Path,
    expectations: Sequence[ArtifactExpectation],
    *,
    observed_paths: Iterable[str] = (),
) -> tuple[ArtifactManifestEntry, ...]:
    """Archive exactly the expected matches plus explicitly observed artifacts.

    Required expectations with no matches and failed object writes become
    missing entries. A write failure never creates an empty placeholder.
    """

    root = Path(staging_root)
    all_files: list[str] = []
    for candidate in root.rglob("*"):
        if candidate.is_symlink() or candidate.is_file():
            try:
                relative = candidate.relative_to(root).as_posix()
                normalized_staging_path(root, relative)
            except (ValueError, FileNotFoundError):
                continue
            all_files.append(relative)
    all_files.sort()

    entries: list[ArtifactManifestEntry] = []
    claimed: set[str] = set()
    for expectation in expectations:
        matches = [path for path in all_files if fnmatch.fnmatchcase(path, expectation.path_pattern)]
        if not matches and expectation.required:
            entries.append(
                _entry_from_expectation(
                    expectation,
                    path=None if any(char in expectation.path_pattern for char in "*?[") else expectation.path_pattern,
                    state=ArtifactState.MISSING,
                    reason="expected artifact was absent at run end",
                )
            )
            continue
        for path in matches:
            if path in claimed:
                raise ValueError(f"artifact path {path!r} matches more than one expectation")
            claimed.add(path)
            try:
                if not hasattr(archive, "put_path"):
                    with normalized_staging_path(root, path).open("rb") as source:
                        archived = archive.put_stream(source)
                else:
                    archived = archive.put_path(root, path)  # type: ignore[attr-defined]
            except OSError as error:
                entries.append(
                    _entry_from_expectation(
                        expectation,
                        path=path,
                        state=ArtifactState.WRITE_FAILED,
                        reason=f"archive write failed: {error}",
                    )
                )
            else:
                entries.append(
                    _entry_from_expectation(
                        expectation,
                        path=path,
                        state=ArtifactState.OBSERVED,
                        archived=archived,
                    )
                )

    for path in sorted(set(observed_paths) - claimed):
        _validate_relative_path(path)
        expectation = ArtifactExpectation(
            logical_kind="observed-other",
            path_pattern=path,
            media_type="application/octet-stream",
            required=False,
            producer_stage="run",
        )
        try:
            if not hasattr(archive, "put_path"):
                with normalized_staging_path(root, path).open("rb") as source:
                    archived = archive.put_stream(source)
            else:
                archived = archive.put_path(root, path)  # type: ignore[attr-defined]
        except OSError as error:
            entries.append(
                _entry_from_expectation(
                    expectation,
                    path=path,
                    state=ArtifactState.WRITE_FAILED,
                    reason=f"archive write failed: {error}",
                )
            )
        else:
            entries.append(
                _entry_from_expectation(
                    expectation,
                    path=path,
                    state=ArtifactState.OBSERVED,
                    archived=archived,
                )
            )
    return tuple(sorted(entries, key=_entry_sort_key))


def _entry_sort_key(entry: ArtifactManifestEntry) -> tuple[str, ...]:
    return (
        entry.run_relative_path or "",
        entry.logical_kind,
        entry.root_goal_id or "",
        entry.attempt_node_id or "",
        entry.solver_name or "",
    )


def archive_solution_commit(
    archive: ArtifactArchive,
    repository: str | Path,
    commit: str,
    *,
    portability_rules: PathPortabilityRules | None = None,
) -> tuple[str, UtcInstant, tuple[ArtifactManifestEntry, ...]]:
    """Archive every tracked file after atomic portable-snapshot validation."""

    repo = Path(repository)
    full_commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{commit}^{{commit}}"],
        check=True,
        capture_output=True,
    ).stdout.decode("ascii").strip()
    if len(full_commit) < 40:
        raise ValueError("Git did not return a full commit hash")
    timestamp_text = subprocess.run(
        ["git", "-C", str(repo), "show", "-s", "--format=%cI", full_commit],
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8").strip()
    timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00")).astimezone(timezone.utc)
    timestamp = timestamp.replace(microsecond=(timestamp.microsecond // 1000) * 1000)
    committer_timestamp = UtcInstant(timestamp)

    rules = portability_rules or PathPortabilityRules(
        rule_id="portable-posix-default",
        version="1",
        unicode_normalization="NFC",
        linux_incompatible_names=frozenset(),
    )
    # Read and validate the complete tree before writing any archive object.
    snapshot = load_git_portable_snapshot(repo, full_commit, rules)
    entries: list[ArtifactManifestEntry] = []
    for manifest_entry, source_file in zip(
        snapshot.manifest.entries, snapshot.files, strict=True
    ):
        archived = archive.put_bytes(source_file.content)
        if (
            archived.content_hash != manifest_entry.content_hash
            or archived.byte_size != manifest_entry.byte_size
        ):
            raise ValueError(
                f"archive changed source snapshot bytes for {source_file.original_path!r}"
            )
        entries.append(
            ArtifactManifestEntry(
                logical_kind="Solution",
                run_relative_path=f"solution/{source_file.original_path}",
                media_type="application/octet-stream",
                byte_size=archived.byte_size,
                content_hash=archived.content_hash,
                producer_process="git",
                producer_stage="source-snapshot",
                expected=True,
                state=ArtifactState.OBSERVED,
                source_original_path=source_file.original_path,
                source_canonical_key=manifest_entry.canonical_key,
                executable_file=source_file.executable,
            )
        )
    return full_commit, committer_timestamp, tuple(sorted(entries, key=_entry_sort_key))


def build_manifest(
    run_id: str,
    entries: Iterable[ArtifactManifestEntry],
    *,
    solution_commit_hash: str | None = None,
    solution_committer_timestamp_utc: UtcInstant | None = None,
) -> ArtifactManifest:
    ordered = tuple(sorted(entries, key=_entry_sort_key))
    return ArtifactManifest(
        run_id=run_id,
        entries=ordered,
        solution_commit_hash=solution_commit_hash,
        solution_committer_timestamp_utc=solution_committer_timestamp_utc,
        incomplete_artifacts=any(
            entry.expected and entry.state != ArtifactState.OBSERVED for entry in ordered
        ),
    )


def commit_manifest(archive: ArtifactArchive, manifest: ArtifactManifest) -> ArtifactManifestRef:
    content = manifest.canonical_bytes()
    stored = archive.write_manifest(manifest.run_id, content)
    return ArtifactManifestRef(
        run_id=manifest.run_id,
        byte_size=stored.byte_size,
        content_hash=stored.content_hash,
    )


def manifest_digest(manifest: ArtifactManifest) -> Hash:
    return Hash.from_hex(hashlib.sha256(manifest.canonical_bytes()).hexdigest())
