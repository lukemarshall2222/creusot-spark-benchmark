from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from scbench.imagebuild import (
    ClosureFilePin,
    ImageManifestError,
    ImageReleaseManifest,
    build_lock,
    load_release_manifest,
    record_oci_digests,
    release_validation_errors,
    runtime_closure_digest,
    verify_local_inputs,
    verify_solver_payload_archive,
)


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def release_payload(*, executable: bytes = b"solver", approved: bool = True) -> dict:
    digest = "1" * 64
    input_hash = _sha(b"input")
    return {
        "schema_version": "scbench-image-release-v1",
        "release_id": "fixture-v1",
        "approval_status": "approved" if approved else "template",
        "platforms": ["linux/amd64"],
        "solver_payload": {
            "builder_image": f"registry/builder@sha256:{digest}",
            "archive": {
                "input_id": "solver_payload",
                "kind": "local-secret",
                "sha256": input_hash,
            },
            "solvers": [
                {
                    "name": "Colibri",
                    "reported_version": "2.2",
                    "executable_path": "/opt/scbench/solvers/bin/colibri2",
                    "version_probe": [
                        "/opt/scbench/solvers/bin/colibri2",
                        "--version",
                    ],
                    "closure": [
                        {
                            "path": "/opt/scbench/solvers/bin/colibri2",
                            "role": "executable",
                            "sha256": _sha(executable),
                        }
                    ],
                }
            ],
        },
        "gnatprove": {
            "base_image": f"registry/gnat@sha256:{digest}",
            "spark_version": "25.0",
            "spark_distribution": {
                "input_id": "spark_distribution",
                "kind": "local-secret",
                "sha256": input_hash,
            },
            "libadalang_version": "25.0",
            "libadalang_build": {
                "input_id": "libadalang_build",
                "kind": "local-secret",
                "sha256": input_hash,
            },
        },
        "creusot": {
            "base_image": f"registry/creusot@sha256:{digest}",
            "creusot_version": "0.16.0",
            "creusot_source": {
                "input_id": "creusot_source",
                "kind": "local-secret",
                "sha256": input_hash,
            },
            "opam_version": "2.3.0",
            "opam_repository_url": "https://example.invalid/opam.git",
            "opam_repository_commit": "2" * 40,
            "ocaml_version": "5.3.0",
            "why3_version": "1.8.2",
            "why3find_version": "1.2.0",
            "rust_toolchain": "nightly-2025-01-01",
            "resolved_extraction_driver": {
                "input_id": "resolved_extraction_driver",
                "kind": "local-secret",
                "sha256": input_hash,
            },
        },
    }


def release(*, executable: bytes = b"solver") -> ImageReleaseManifest:
    return ImageReleaseManifest.model_validate(release_payload(executable=executable))


def test_scored_release_rejects_templates_placeholders_and_mutable_images() -> None:
    payload = release_payload(approved=False)
    payload["release_id"] = "REPLACE_ME"
    payload["gnatprove"]["base_image"] = "registry/gnat:latest"
    payload["solver_payload"]["archive"]["sha256"] = "0" * 64
    manifest = ImageReleaseManifest.model_validate(payload)

    errors = release_validation_errors(manifest, scored=True)

    assert "scored image builds require approval_status='approved'" in errors
    assert any("unapproved placeholder" in error for error in errors)
    assert any("immutable image reference" in error for error in errors)
    assert any("no approved SHA-256" in error for error in errors)


def test_checked_template_loads_but_is_not_buildable() -> None:
    path = Path(__file__).parents[2] / "images/release-manifest.template.json"

    manifest = load_release_manifest(path)

    assert manifest.approval_status == "template"
    assert release_validation_errors(manifest, scored=True)


def test_local_inputs_require_every_file_and_exact_hash(tmp_path: Path) -> None:
    manifest = release()
    good = tmp_path / "good.tar"
    bad = tmp_path / "bad.tar"
    good.write_bytes(b"input")
    bad.write_bytes(b"different")
    paths = {item.input_id: good for item in manifest.inputs()}
    paths["creusot_source"] = bad

    with pytest.raises(ImageManifestError, match="creusot_source.*SHA-256 mismatch"):
        verify_local_inputs(manifest, paths)

    del paths["spark_distribution"]
    with pytest.raises(ImageManifestError, match="spark_distribution.*unavailable"):
        verify_local_inputs(manifest, paths)


def _write_payload_archive(path: Path, payload: bytes, *, mode: int = 0o755) -> None:
    with tarfile.open(path, "w") as archive:
        info = tarfile.TarInfo("opt/scbench/solvers/bin/colibri2")
        info.size = len(payload)
        info.mode = mode
        archive.addfile(info, io.BytesIO(payload))


def test_solver_payload_archive_verifies_closure_hash_and_executable_mode(tmp_path: Path) -> None:
    archive = tmp_path / "solvers.tar"
    _write_payload_archive(archive, b"solver")

    verify_solver_payload_archive(release(), archive)

    _write_payload_archive(archive, b"changed")
    with pytest.raises(ImageManifestError, match="SHA-256 mismatch"):
        verify_solver_payload_archive(release(), archive)

    _write_payload_archive(archive, b"solver", mode=0o644)
    with pytest.raises(ImageManifestError, match="has no execute bit"):
        verify_solver_payload_archive(release(), archive)


def test_runtime_closure_hash_refuses_replaced_library_identity() -> None:
    executable = ClosureFilePin(
        path="/opt/scbench/solvers/bin/solver",
        role="executable",
        sha256="3" * 64,
    )
    original_library = ClosureFilePin(
        path="/opt/scbench/solvers/lib/libsolver.so",
        role="library",
        sha256="4" * 64,
    )
    replaced_library = original_library.model_copy(update={"sha256": "5" * 64})

    assert runtime_closure_digest((executable, original_library)) != runtime_closure_digest(
        (executable, replaced_library)
    )


def _manifest_document(config_digest: str) -> bytes:
    return json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {"digest": config_digest},
            "layers": [],
        },
        separators=(",", ":"),
    ).encode()


def test_platform_manifest_and_index_digests_are_recorded_separately() -> None:
    platform_manifest = _manifest_document("sha256:" + "6" * 64)
    platform_digest = hashlib.sha256(platform_manifest).hexdigest()
    raw_index = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [
                {
                    "digest": f"sha256:{platform_digest}",
                    "platform": {"os": "linux", "architecture": "amd64"},
                }
            ],
        },
        separators=(",", ":"),
    ).encode()

    indexed = record_oci_digests(raw_index, "linux/amd64")
    single = record_oci_digests(platform_manifest, "linux/amd64")

    assert indexed.manifest_digest.hex == platform_digest
    assert indexed.index_digest.hex == hashlib.sha256(raw_index).hexdigest()
    assert single.manifest_digest.hex == platform_digest
    assert single.index_digest is None

    lock = build_lock(
        release(),
        {
            "gnatprove": {"linux/amd64": raw_index},
            "creusot": {"linux/amd64": raw_index},
        },
    )
    assert lock.images["gnatprove"][0] == indexed
    assert lock.images["creusot"][0] == indexed
    assert lock.shared_solver_set[0].name == "Colibri"
