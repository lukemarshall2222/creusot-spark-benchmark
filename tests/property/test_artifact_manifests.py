from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

from scbench.archive import (
    ArtifactExpectation,
    ArtifactManifest,
    ArtifactState,
    FilesystemArchive,
    archive_expected_artifacts,
    build_manifest,
    commit_manifest,
)


_safe_name = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-",
    min_size=1,
    max_size=16,
).map(lambda value: f"artifacts/{value}.bin")


# Feature: spark-creusot-controlled-benchmark, Property 16: Artifact manifests are exact and content-addressed
# **Validates: Requirements 14.4, 14.5, 14.6, 14.8**
@settings(max_examples=100, deadline=None)
@given(
    present=st.dictionaries(_safe_name, st.binary(max_size=256), max_size=12),
    absent=st.sets(_safe_name, max_size=8),
)
def test_artifact_manifests_are_exact_and_content_addressed(
    present: dict[str, bytes],
    absent: set[str],
) -> None:
    absent -= present.keys()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        staging = root / "staging"
        staging.mkdir()
        for path, content in present.items():
            destination = staging / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)

        archive = FilesystemArchive(root / "archive")
        expectations = [
            ArtifactExpectation(
                logical_kind="generated",
                path_pattern=path,
                media_type="application/octet-stream",
            )
            for path in sorted(set(present) | absent)
        ]
        entries = archive_expected_artifacts(archive, staging, expectations)
        manifest = build_manifest("property-run", entries)
        reference = commit_manifest(archive, manifest)
        restored = ArtifactManifest.model_validate_json(archive.read_manifest("property-run"))

        assert restored == manifest
        assert reference.byte_size == len(manifest.canonical_bytes())
        assert reference.content_hash.hex == hashlib.sha256(manifest.canonical_bytes()).hexdigest()
        assert {entry.run_relative_path for entry in entries} == set(present) | absent
        assert manifest.incomplete_artifacts is bool(absent)

        by_path = {entry.run_relative_path: entry for entry in entries}
        for path, content in present.items():
            entry = by_path[path]
            assert entry.state == ArtifactState.OBSERVED
            assert entry.byte_size == len(content)
            assert entry.content_hash is not None
            assert entry.content_hash.hex == hashlib.sha256(content).hexdigest()
            assert archive.read_bytes(entry.content_hash) == content
        for path in absent:
            entry = by_path[path]
            assert entry.state == ArtifactState.MISSING
            assert entry.content_hash is None
            assert entry.byte_size is None
