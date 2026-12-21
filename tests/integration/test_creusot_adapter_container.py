from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from scbench.imagebuild import load_release_manifest, require_materialized_release

pytestmark = pytest.mark.containers


def _base_prerequisites() -> tuple[str, str]:
    if shutil.which("podman") is None:
        pytest.skip("Creusot container prerequisites unavailable: podman executable not found")
    manifest_path = os.environ.get("SCBENCH_RELEASE_MANIFEST")
    if not manifest_path:
        pytest.skip("Creusot container prerequisites unavailable: SCBENCH_RELEASE_MANIFEST is not set")
    image = os.environ.get("SCBENCH_CREUSOT_IMAGE")
    if not image:
        pytest.skip("Creusot container prerequisites unavailable: SCBENCH_CREUSOT_IMAGE is not set")
    if "@sha256:" not in image:
        pytest.fail("SCBENCH_CREUSOT_IMAGE must be an immutable name@sha256:digest reference")
    info = subprocess.run(["podman", "info"], check=False, capture_output=True)
    if info.returncode != 0:
        pytest.skip(f"Creusot container prerequisites unavailable: podman service is not reachable (status {info.returncode})")
    manifest = load_release_manifest(manifest_path)
    require_materialized_release(manifest, scored=True)
    platform = os.environ.get("SCBENCH_CONTAINER_PLATFORM", "linux/amd64")
    if platform not in manifest.platforms:
        pytest.skip(f"Creusot container prerequisites unavailable: release manifest does not include SCBENCH_CONTAINER_PLATFORM={platform}")
    return image, platform


def _fixture_prerequisites() -> tuple[str, str, Path]:
    image, platform = _base_prerequisites()
    value = os.environ.get("SCBENCH_CREUSOT_FIXTURE_ROOT")
    if not value:
        pytest.skip("Creusot fixture prerequisites unavailable: SCBENCH_CREUSOT_FIXTURE_ROOT is not set")
    root = Path(value).resolve()
    if not root.is_dir():
        pytest.skip(f"Creusot fixture prerequisites unavailable: SCBENCH_CREUSOT_FIXTURE_ROOT is not a directory: {root}")
    for relative in ("Cargo.toml", "Cargo.lock", "vendor"):
        if not (root / relative).exists():
            pytest.skip(f"Creusot fixture prerequisites unavailable: {root / relative} is missing")
    return image, platform, root


def _configured_command(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name)
    if not raw:
        pytest.skip(f"Creusot capability prerequisites unavailable: {name} is not set")
    command = tuple(shlex.split(raw))
    if not command:
        pytest.skip(f"Creusot capability prerequisites unavailable: {name} is empty")
    return command


def _run(
    image: str,
    platform: str,
    root: Path | None,
    argv: tuple[str, ...],
    *,
    read_only: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    command = ["podman", "run", "--rm", "--network=none", "--platform", platform]
    if root is not None:
        mode = "ro" if read_only else "rw"
        command += ["--mount", f"type=bind,src={root},target=/work,{mode}", "--workdir", "/work"]
    command += [image, *argv]
    return subprocess.run(command, check=False, capture_output=True, timeout=300)


def _read_capability_evidence(root: Path, mode: str) -> dict[str, object]:
    path = root / ".scbench" / f"{mode}-capability.json"
    if not path.is_file():
        pytest.fail(f"real Creusot fixture produced no capability evidence: {path}")
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document.get("pinned_binary_capture") is True
    assert document.get("mode") == mode
    assert document.get("complete_root_goal_match") is True
    assert document.get("effective_limit_matches") is True
    return document


def test_real_pinned_creusot_rustc_and_why3find_version_probes() -> None:
    image, platform = _base_prerequisites()
    for argv in (("cargo", "creusot", "--version"), ("rustc", "--version", "--verbose"), ("why3find", "--version")):
        result = _run(image, platform, None, argv)
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        assert result.stdout.strip() or result.stderr.strip()


def test_real_pinned_only_coma_and_only_prove_use_separate_read_only_handoff(tmp_path: Path) -> None:
    image, platform, fixture = _fixture_prerequisites()
    work = tmp_path / "fixture"
    shutil.copytree(fixture, work)
    frontend = _run(image, platform, work, ("cargo", "creusot", "--only=coma"))
    assert frontend.returncode == 0, frontend.stderr.decode(errors="replace")
    coma = sorted(work.rglob("*.coma"))
    assert coma, "real Creusot front-end produced no Coma file"
    before = {path.relative_to(work).as_posix(): path.read_bytes() for path in coma}

    prove_command = _configured_command("SCBENCH_CREUSOT_ONLY_PROVE_COMMAND")
    proving = _run(image, platform, work, prove_command, read_only=True)
    assert proving.returncode == 0, proving.stderr.decode(errors="replace")
    after = {path.relative_to(work).as_posix(): path.read_bytes() for path in coma}
    assert after == before, "proving stage changed read-only Coma handoff"


def test_real_pinned_both_controlled_modes_record_effective_limits_and_complete_roots(tmp_path: Path) -> None:
    image, platform, fixture = _fixture_prerequisites()
    for mode, variable in (
        ("constrained-why3find", "SCBENCH_CREUSOT_CONSTRAINED_COMMAND"),
        ("harness-driven-why3", "SCBENCH_CREUSOT_HARNESS_WHY3_COMMAND"),
    ):
        work = tmp_path / mode
        shutil.copytree(fixture, work)
        result = _run(image, platform, work, _configured_command(variable))
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        evidence = _read_capability_evidence(work, mode)
        assert evidence.get("solver_count") == 1
        assert evidence.get("round_count") == 1
        assert evidence.get("tactics_enabled") is False
        assert evidence.get("splitting_enabled") is False


def test_real_pinned_cold_cache_isolation_and_tool_native_solver_order(tmp_path: Path) -> None:
    image, platform, fixture = _fixture_prerequisites()
    work = tmp_path / "cold"
    shutil.copytree(fixture, work)
    cache = work / ".why3find"
    cache.mkdir(exist_ok=True)
    sentinel = cache / "prepopulated-sentinel"
    sentinel.write_text("must not be read\n", encoding="utf-8")
    command = _configured_command("SCBENCH_CREUSOT_COLD_SWEEP_COMMAND")
    result = _run(image, platform, work, command)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    evidence_path = work / ".scbench" / "cold-sweep-capability.json"
    if not evidence_path.is_file():
        pytest.fail(f"real Creusot fixture produced no cold/sweep evidence: {evidence_path}")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence.get("prepopulated_cache_read") is False
    expected = [item.strip() for item in os.environ.get("SCBENCH_CREUSOT_SWEEP_SOLVERS", "").split(",") if item.strip()]
    if not expected:
        pytest.skip("Creusot sweep prerequisites unavailable: SCBENCH_CREUSOT_SWEEP_SOLVERS is not set")
    assert evidence.get("solver_order") == expected
    assert evidence.get("one_noninterrupted_pass_per_solver") is True
    assert evidence.get("actual_solver_inputs_captured") is True


def test_real_pinned_offline_build_test_vectors_and_compiler_resolved_source_analysis() -> None:
    image, platform, fixture = _fixture_prerequisites()
    build = _run(image, platform, fixture, ("cargo", "test", "--offline", "--no-run"))
    assert build.returncode == 0, build.stderr.decode(errors="replace")
    analysis_command = _configured_command("SCBENCH_CREUSOT_SOURCE_ANALYSIS_COMMAND")
    analysis = _run(image, platform, fixture, analysis_command)
    assert analysis.returncode == 0, analysis.stderr.decode(errors="replace")
    evidence = fixture / ".scbench" / "creusot-resolved-source.json"
    assert evidence.is_file(), "real Creusot source analysis produced no compiler-resolved evidence"
    document = json.loads(evidence.read_text(encoding="utf-8"))
    assert document.get("schema_version") == "creusot-resolved-source-v1"
    assert isinstance(document.get("elements"), list)
    assert isinstance(document.get("trusted_items"), list)
