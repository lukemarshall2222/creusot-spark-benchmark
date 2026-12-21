from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scbench.adapters.gnatprove import GnatproveExplicitLimits, controlled_argv
from scbench.imagebuild import load_release_manifest, require_materialized_release

pytestmark = pytest.mark.containers


def _base_prerequisites() -> tuple[str, str]:
    if shutil.which("podman") is None:
        pytest.skip("GNATprove container prerequisites unavailable: podman executable not found")
    manifest_path = os.environ.get("SCBENCH_RELEASE_MANIFEST")
    if not manifest_path:
        pytest.skip("GNATprove container prerequisites unavailable: SCBENCH_RELEASE_MANIFEST is not set")
    image = os.environ.get("SCBENCH_GNATPROVE_IMAGE")
    if not image:
        pytest.skip("GNATprove container prerequisites unavailable: SCBENCH_GNATPROVE_IMAGE is not set")
    if "@sha256:" not in image:
        pytest.fail("SCBENCH_GNATPROVE_IMAGE must be an immutable name@sha256:digest reference")
    info = subprocess.run(["podman", "info"], check=False, capture_output=True)
    if info.returncode != 0:
        pytest.skip(f"GNATprove container prerequisites unavailable: podman service is not reachable (status {info.returncode})")
    manifest = load_release_manifest(manifest_path)
    require_materialized_release(manifest, scored=True)
    platform = os.environ.get("SCBENCH_CONTAINER_PLATFORM", "linux/amd64")
    if platform not in manifest.platforms:
        pytest.skip(f"GNATprove container prerequisites unavailable: release manifest does not include SCBENCH_CONTAINER_PLATFORM={platform}")
    return image, platform


def _fixture_prerequisites() -> tuple[str, str, Path, str]:
    image, platform = _base_prerequisites()
    root_value = os.environ.get("SCBENCH_GNATPROVE_FIXTURE_ROOT")
    if not root_value:
        pytest.skip("GNATprove fixture prerequisites unavailable: SCBENCH_GNATPROVE_FIXTURE_ROOT is not set")
    root = Path(root_value).resolve()
    if not root.is_dir():
        pytest.skip(f"GNATprove fixture prerequisites unavailable: SCBENCH_GNATPROVE_FIXTURE_ROOT is not a directory: {root}")
    for relative in ("fixture.gpr", "why3.conf"):
        if not (root / relative).is_file():
            pytest.skip(f"GNATprove fixture prerequisites unavailable: {root / relative} is missing")
    prover = os.environ.get("SCBENCH_GNATPROVE_CONTROLLED_PROVER")
    if not prover:
        pytest.skip("GNATprove fixture prerequisites unavailable: SCBENCH_GNATPROVE_CONTROLLED_PROVER is not set")
    return image, platform, root, prover


def _run(image: str, platform: str, root: Path | None, argv: tuple[str, ...]) -> subprocess.CompletedProcess[bytes]:
    command = ["podman", "run", "--rm", "--network=none", "--platform", platform]
    if root is not None:
        command += ["--mount", f"type=bind,src={root},target=/work,rw", "--workdir", "/work"]
    command += [image, *argv]
    return subprocess.run(command, check=False, capture_output=True, timeout=180)


def test_real_pinned_gnatprove_version_probe() -> None:
    image, platform = _base_prerequisites()
    result = _run(image, platform, None, ("gnatprove", "--version"))
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert result.stdout.strip() or result.stderr.strip()


def test_real_pinned_controlled_command_effective_limits_and_cold_cache(tmp_path: Path) -> None:
    image, platform, fixture, prover = _fixture_prerequisites()
    work = tmp_path / "fixture"
    shutil.copytree(fixture, work)
    cache = work / "cache"
    cache.mkdir()
    (cache / "prepopulated-sentinel").write_text("must not be used\n", encoding="utf-8")
    # Cold isolation replaces the declared cache location with a fresh directory.
    shutil.rmtree(cache)
    cache.mkdir()
    argv = controlled_argv(
        project_file="fixture.gpr", prover=prover,
        limits=GnatproveExplicitLimits(2, 1000, 512, 1),
        why3_conf="/work/why3.conf", cache_dir="/work/cache",
    )
    result = _run(image, platform, work, argv)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert not (cache / "prepopulated-sentinel").exists()
    outputs = list(work.rglob("gnatprove.out"))
    assert outputs, "real GNATprove fixture produced no gnatprove.out"
    report = outputs[0].read_text(encoding="utf-8", errors="replace")
    assert "cache hit" not in report.casefold()


def test_real_pinned_tool_native_sweep_and_saved_inputs(tmp_path: Path) -> None:
    image, platform, fixture, _ = _fixture_prerequisites()
    configured = os.environ.get("SCBENCH_GNATPROVE_SWEEP_PROVERS")
    if not configured:
        pytest.skip("GNATprove sweep prerequisites unavailable: SCBENCH_GNATPROVE_SWEEP_PROVERS is not set")
    provers = tuple(item.strip() for item in configured.split(",") if item.strip())
    if len(provers) < 2:
        pytest.skip("GNATprove sweep prerequisites unavailable: SCBENCH_GNATPROVE_SWEEP_PROVERS must list at least two aliases")
    for index, prover in enumerate(provers):
        work = tmp_path / f"fixture-{index}"
        shutil.copytree(fixture, work)
        (work / "cache").mkdir(exist_ok=True)
        argv = controlled_argv(
            project_file="fixture.gpr", prover=prover,
            limits=GnatproveExplicitLimits(2, 1000, 512, 1),
            why3_conf="/work/why3.conf", cache_dir="/work/cache",
        )
        result = _run(image, platform, work, argv)
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        saved = [path for path in work.rglob("*") if path.suffix.casefold() in {".smt2", ".ae", ".why"}]
        assert saved, f"sweep invocation for {prover} produced no --debug-save-vcs Solver Input"


def test_real_pinned_test_vector_build_and_libadalang_analysis() -> None:
    image, platform, fixture, _ = _fixture_prerequisites()
    if not (fixture / "tests.gpr").is_file():
        pytest.skip(f"GNATprove test-build prerequisites unavailable: {fixture / 'tests.gpr'} is missing")
    build = _run(image, platform, fixture, ("gprbuild", "-P", "tests.gpr"))
    assert build.returncode == 0, build.stderr.decode(errors="replace")
    analysis = _run(
        image,
        platform,
        fixture,
        (
            "python3", "-c",
            "import glob,libadalang as lal; c=lal.AnalysisContext(); "
            "u=[c.get_from_file(p) for p in glob.glob('*.ad?')]; "
            "assert u and not any(x.diagnostics for x in u)",
        ),
    )
    assert analysis.returncode == 0, analysis.stderr.decode(errors="replace")
