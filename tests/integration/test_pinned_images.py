from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from scbench.config.models import SolverIdentity
from scbench.core import Hash, Tool, Unavailable
from scbench.imagebuild import (
    ImageReleaseManifest,
    built_solver_identities,
    load_release_manifest,
    require_materialized_release,
    runtime_closure_digest,
)
from scbench.solvers.identity import (
    ControlledSolverIdentityEvidence,
    ToolSolverIdentityEvidence,
    compare_solver_identities,
)

pytestmark = pytest.mark.containers


def _prerequisites() -> tuple[ImageReleaseManifest, str, str, str]:
    if shutil.which("podman") is None:
        pytest.skip("container prerequisites unavailable: podman executable not found")
    manifest_path = os.environ.get("SCBENCH_RELEASE_MANIFEST")
    if not manifest_path:
        pytest.skip("container prerequisites unavailable: SCBENCH_RELEASE_MANIFEST is not set")
    gnat_image = os.environ.get("SCBENCH_GNATPROVE_IMAGE")
    if not gnat_image:
        pytest.skip("container prerequisites unavailable: SCBENCH_GNATPROVE_IMAGE is not set")
    creusot_image = os.environ.get("SCBENCH_CREUSOT_IMAGE")
    if not creusot_image:
        pytest.skip("container prerequisites unavailable: SCBENCH_CREUSOT_IMAGE is not set")
    info = subprocess.run(["podman", "info"], check=False, capture_output=True)
    if info.returncode != 0:
        pytest.skip(
            "container prerequisites unavailable: podman service is not reachable "
            f"(status {info.returncode})"
        )
    manifest = load_release_manifest(manifest_path)
    require_materialized_release(manifest, scored=True)
    target_platform = os.environ.get("SCBENCH_CONTAINER_PLATFORM", "linux/amd64")
    if target_platform not in manifest.platforms:
        pytest.skip(
            "container prerequisites unavailable: release manifest does not include "
            f"SCBENCH_CONTAINER_PLATFORM={target_platform}"
        )
    for label, reference in (("GNATprove", gnat_image), ("Creusot", creusot_image)):
        if "@sha256:" not in reference:
            pytest.fail(f"{label} integration image must be an immutable digest reference")
    return manifest, gnat_image, creusot_image, target_platform


def _run(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, check=False, capture_output=True)


def _hashes_in_image(image: str, paths: list[str], target_platform: str) -> dict[str, str]:
    result = _run(
        [
            "podman",
            "run",
            "--rm",
            "--network=none",
            "--platform",
            target_platform,
            "--entrypoint",
            "sha256sum",
            image,
            *paths,
        ]
    )
    if result.returncode != 0:
        pytest.fail(
            f"cannot hash shared Solver closure in {image}: status {result.returncode}; "
            f"stderr={result.stderr.decode(errors='replace')!r}"
        )
    hashes: dict[str, str] = {}
    for line in result.stdout.decode().splitlines():
        digest, path = line.split(maxsplit=1)
        hashes[path.lstrip("* ")] = digest
    return hashes


def _version_in_image(image: str, probe: tuple[str, ...], target_platform: str) -> str:
    result = _run(
        [
            "podman",
            "run",
            "--rm",
            "--network=none",
            "--platform",
            target_platform,
            "--entrypoint",
            probe[0],
            image,
            *probe[1:],
        ]
    )
    if result.returncode != 0:
        pytest.fail(f"Solver version probe {probe[0]} failed in {image}: status {result.returncode}")
    return (result.stdout.decode(errors="replace").strip() or result.stderr.decode(errors="replace").strip())


def _evidence_for_image(
    manifest: ImageReleaseManifest,
    image: str,
    tool: Tool,
    target_platform: str,
    *,
    probe_versions: bool = True,
    image_digest: Hash | None = None,
) -> list[ToolSolverIdentityEvidence]:
    digest = image_digest or Hash.from_hex(image.rsplit("@sha256:", 1)[1])
    entries: list[ToolSolverIdentityEvidence] = []
    for solver in manifest.solver_payload.solvers:
        paths = [item.path for item in solver.closure]
        hashes = _hashes_in_image(image, paths, target_platform)
        actual_closure = tuple(
            item.model_copy(update={"sha256": hashes[item.path]}) for item in solver.closure
        )
        executable_hash = next(
            Hash.from_hex(item.sha256)
            for item in actual_closure
            if item.role == "executable" and item.path == solver.executable_path
        )
        version = (
            _version_in_image(image, solver.version_probe, target_platform)
            if probe_versions
            else solver.reported_version
        )
        entries.append(
            ToolSolverIdentityEvidence(
                tool=tool,
                solver=solver.name,
                platform_image_manifest_digest=digest,
                configured_path=solver.executable_path,
                resolved_path=Unavailable.with_value(solver.executable_path),
                reported_version=Unavailable.with_value(version),
                executable_hash=Unavailable.with_value(executable_hash),
                closure_hash=Unavailable.with_value(runtime_closure_digest(actual_closure)),
                driver=Unavailable.unavailable(
                    "integration-driver-not-probed",
                    "Task 26 checks the shared payload; adapter drivers are added in Tasks 27 and 28",
                ),
                closure_resolved=True,
            )
        )
    return entries


def _expected(manifest: ImageReleaseManifest) -> dict[str, SolverIdentity]:
    return {
        solver.name: SolverIdentity(
            name=solver.name,
            reported_version=solver.reported_version,
            executable_hash=solver.executable_hash,
            runtime_closure_hash=solver.runtime_closure_hash,
            runtime_closure=[
                {"path": item.path, "content_hash": Hash.from_hex(item.sha256)}
                for item in solver.runtime_closure
            ],
            version_probe=list(solver.version_probe),
            version_probe_timeout=1000,
        )
        for solver in built_solver_identities(manifest)
    }


def test_both_images_resolve_identical_shared_solver_executable_and_closure_hashes() -> None:
    manifest, gnat_image, creusot_image, target_platform = _prerequisites()
    evidence = ControlledSolverIdentityEvidence(
        entries=tuple(
            _evidence_for_image(manifest, gnat_image, Tool.GNATPROVE, target_platform)
            + _evidence_for_image(manifest, creusot_image, Tool.CREUSOT, target_platform)
        )
    )

    failures = compare_solver_identities(
        [solver.name for solver in manifest.solver_payload.solvers],
        _expected(manifest),
        evidence,
    )

    assert failures == ()


def test_replacing_one_shared_library_makes_identity_check_refuse(tmp_path: Path) -> None:
    manifest, gnat_image, creusot_image, target_platform = _prerequisites()
    selected = next(
        (
            (solver, item)
            for solver in manifest.solver_payload.solvers
            for item in solver.closure
            if item.role == "library"
        ),
        None,
    )
    if selected is None:
        pytest.fail(
            "approved shared Solver payload has no declared library entry for the required closure-mismatch test"
        )
    _, library = selected
    replacement = tmp_path / "replacement-library"
    replacement.write_bytes(b"deliberately changed shared library\n")
    containerfile = tmp_path / "Containerfile"
    containerfile.write_text(
        f"FROM {gnat_image}\nCOPY replacement-library {library.path}\n",
        encoding="utf-8",
    )
    tag = f"localhost/scbench-closure-mismatch-{uuid.uuid4().hex}"
    built = _run(
        [
            "podman",
            "build",
            "--pull=never",
            "--platform",
            target_platform,
            "--tag",
            tag,
            "--file",
            str(containerfile),
            str(tmp_path),
        ]
    )
    if built.returncode != 0:
        pytest.fail(
            f"could not build closure-mismatch fixture image: status {built.returncode}; "
            f"stderr={built.stderr.decode(errors='replace')!r}"
        )
    try:
        original_digest = Hash.from_hex(gnat_image.rsplit("@sha256:", 1)[1])
        mutated_entries = _evidence_for_image(
            manifest,
            tag,
            Tool.GNATPROVE,
            target_platform,
            probe_versions=False,
            image_digest=original_digest,
        )
        evidence = ControlledSolverIdentityEvidence(
            entries=tuple(
                mutated_entries
                + _evidence_for_image(
                    manifest, creusot_image, Tool.CREUSOT, target_platform
                )
            )
        )
        failures = compare_solver_identities(
            [solver.name for solver in manifest.solver_payload.solvers],
            _expected(manifest),
            evidence,
        )
        assert any(
            failure.code in {
                "cross-tool-solver-identity-mismatch",
                "expected-solver-identity-mismatch",
            }
            and failure.details.get("field") == "closure_hash"
            for failure in failures
        )
    finally:
        _run(["podman", "image", "rm", tag])
