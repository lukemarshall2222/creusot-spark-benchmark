"""Portable source snapshot manifests and exact round-trip verification."""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from scbench.config.models import PathPortabilityRules
from scbench.controller.paths import PathPortabilityService
from scbench.core import Hash, StrictModel, canonical_payload_bytes

PORTABLE_SNAPSHOT_SCHEMA_VERSION = "portable-source-snapshot-v1"


class PortableSourceFile(StrictModel):
    original_path: str = Field(min_length=1)
    content: bytes
    executable: bool = False


class PortableSnapshotEntry(StrictModel):
    original_path: str = Field(min_length=1)
    canonical_key: str = Field(min_length=1)
    content_hash: Hash
    byte_size: int = Field(ge=0)
    executable: bool


class PortableSnapshotManifest(StrictModel):
    schema_version: str = PORTABLE_SNAPSHOT_SCHEMA_VERSION
    portability_rule_id: str = Field(min_length=1)
    portability_rule_version: str = Field(min_length=1)
    entries: tuple[PortableSnapshotEntry, ...]

    @model_validator(mode="after")
    def unique_paths_and_keys(self) -> Self:
        paths = [item.original_path for item in self.entries]
        keys = [item.canonical_key for item in self.entries]
        if len(paths) != len(set(paths)):
            raise ValueError("snapshot paths must be unique")
        if len(keys) != len(set(keys)):
            raise ValueError("snapshot canonical keys must be unique")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_payload_bytes(self)


class PortableSnapshot(StrictModel):
    manifest: PortableSnapshotManifest
    files: tuple[PortableSourceFile, ...]

    @model_validator(mode="after")
    def manifest_matches_files(self) -> Self:
        if tuple(item.original_path for item in self.manifest.entries) != tuple(
            item.original_path for item in self.files
        ):
            raise ValueError("snapshot manifest and payload path order differ")
        return self


class SnapshotRoundTripViolation(StrictModel):
    code: str = Field(min_length=1)
    path: str
    message: str = Field(min_length=1)
    expected: str | int | bool | None = None
    observed: str | int | bool | None = None


class SnapshotRoundTripResult(StrictModel):
    violations: tuple[SnapshotRoundTripViolation, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.violations

    def require_valid(self) -> None:
        if self.violations:
            raise ValueError(
                "; ".join(f"{item.code}: {item.path!r}: {item.message}" for item in self.violations)
            )


def _hash_bytes(content: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(content).hexdigest())


def build_portable_snapshot(
    files: Iterable[PortableSourceFile],
    rules: PathPortabilityRules,
) -> PortableSnapshot:
    """Validate the complete input first, then create one immutable manifest."""

    supplied = tuple(files)
    service = PathPortabilityService(rules)
    validated = service.validate(item.original_path for item in supplied)
    portable = validated.require_valid()
    keys = {item.original_path: item.canonical_key for item in portable}
    ordered = tuple(sorted(supplied, key=lambda item: item.original_path.encode("utf-8")))
    entries = tuple(
        PortableSnapshotEntry(
            original_path=item.original_path,
            canonical_key=keys[item.original_path],
            content_hash=_hash_bytes(item.content),
            byte_size=len(item.content),
            executable=item.executable,
        )
        for item in ordered
    )
    manifest = PortableSnapshotManifest(
        portability_rule_id=rules.rule_id,
        portability_rule_version=rules.version,
        entries=entries,
    )
    return PortableSnapshot(manifest=manifest, files=ordered)


def verify_portable_snapshot_round_trip(
    manifest: PortableSnapshotManifest,
    returned_files: Iterable[PortableSourceFile],
    rules: PathPortabilityRules,
) -> SnapshotRoundTripResult:
    """Verify exact names, bytes/hashes, sizes, keys, and executable flags."""

    returned = tuple(returned_files)
    service = PathPortabilityService(rules)
    path_result = service.validate(item.original_path for item in returned)
    violations: list[SnapshotRoundTripViolation] = [
        SnapshotRoundTripViolation(
            code=item.code,
            path=item.path,
            message=item.message,
            expected=",".join(item.counterparts) if item.counterparts else None,
        )
        for item in path_result.violations
    ]
    if (
        manifest.portability_rule_id != rules.rule_id
        or manifest.portability_rule_version != rules.version
    ):
        violations.append(SnapshotRoundTripViolation(
            code="portability-rule-mismatch",
            path="",
            message="snapshot manifest names a different portability rule",
            expected=f"{manifest.portability_rule_id}@{manifest.portability_rule_version}",
            observed=f"{rules.rule_id}@{rules.version}",
        ))

    expected_by_path = {item.original_path: item for item in manifest.entries}
    returned_by_path: dict[str, PortableSourceFile] = {}
    for item in returned:
        if item.original_path in returned_by_path:
            violations.append(SnapshotRoundTripViolation(
                code="duplicate-returned-path",
                path=item.original_path,
                message="returned snapshot repeats a path identity",
            ))
        returned_by_path[item.original_path] = item

    for missing in sorted(set(expected_by_path) - set(returned_by_path)):
        violations.append(SnapshotRoundTripViolation(
            code="missing-returned-path",
            path=missing,
            message="returned snapshot omitted a manifest path",
        ))
    for extra in sorted(set(returned_by_path) - set(expected_by_path)):
        violations.append(SnapshotRoundTripViolation(
            code="unexpected-returned-path",
            path=extra,
            message="returned snapshot added a path absent from the manifest",
        ))

    for path in sorted(set(expected_by_path) & set(returned_by_path)):
        expected = expected_by_path[path]
        observed = returned_by_path[path]
        observed_hash = _hash_bytes(observed.content)
        observed_key = service.canonical_key(path)
        for code, message, wanted, actual in (
            ("canonical-key-mismatch", "comparison key differs", expected.canonical_key, observed_key),
            ("content-hash-mismatch", "file bytes differ", expected.content_hash.hex, observed_hash.hex),
            ("byte-size-mismatch", "file byte size differs", expected.byte_size, len(observed.content)),
            ("executable-mismatch", "executable designation differs", expected.executable, observed.executable),
        ):
            if wanted != actual:
                violations.append(SnapshotRoundTripViolation(
                    code=code,
                    path=path,
                    message=message,
                    expected=wanted,
                    observed=actual,
                ))

    return SnapshotRoundTripResult(violations=tuple(sorted(
        violations, key=lambda item: (item.path, item.code)
    )))


def load_git_portable_snapshot(
    repository: str | Path,
    commit: str,
    rules: PathPortabilityRules,
) -> PortableSnapshot:
    """Read path bytes and executable designations directly from one Git tree."""

    root = Path(repository)
    listing = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "-z", commit],
        check=True,
        capture_output=True,
    ).stdout
    files: list[PortableSourceFile] = []
    for raw_entry in listing.split(b"\0"):
        if not raw_entry:
            continue
        metadata, raw_path = raw_entry.split(b"\t", 1)
        mode, kind, _object_id = metadata.decode("ascii").split()
        if kind != "blob":
            raise ValueError(f"source snapshot contains unsupported Git object kind {kind!r}")
        path = raw_path.decode("utf-8", errors="strict")
        content = subprocess.run(
            ["git", "-C", str(root), "show", f"{commit}:{path}"],
            check=True,
            capture_output=True,
        ).stdout
        files.append(PortableSourceFile(
            original_path=path,
            content=content,
            executable=mode == "100755",
        ))
    return build_portable_snapshot(files, rules)
