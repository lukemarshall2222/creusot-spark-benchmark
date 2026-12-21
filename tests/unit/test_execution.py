from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scbench.adapters.fake import FakeToolAdapter
from scbench.config.models import ProofCertificateMode, TestConfiguration
from scbench.core import Hash, RunStatus, content_hash
from scbench.corpus.models import ConfigurationVersionReference, TestVector
from scbench.execution import (
    CallableTestExecutor,
    ExecutionEngine,
    ExecutionError,
    FakeContainerRuntime,
    FakeStageBehavior,
    LocationInspection,
    PinnedLaunchShim,
    ProofStateClass,
    TestBuildResult,
    TestResultStatus,
    TestVectorRunner,
    VectorObservation,
    build_cold_plan,
    cold_isolation_failures,
    derive_effective_parallelism,
    materialize_commit,
    read_cgroup_v2_totals,
)
from scbench.execution.observe import ProcessEvent, ProcessEventKind
from scbench.run.models import ExecutionPlan, ExecutionStage, MountPlan, RunKind
from scbench.core import Unavailable


def h(seed: str) -> Hash:
    return Hash.from_hex(content_hash("execution-test-v1", seed.encode()))


def git_repository(root: Path) -> str:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "P001"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "p001@example.invalid"], check=True)
    (root / "source.toy").write_text("fn demo\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "source.toy"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "fixture"], check=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def test_materialized_commit_is_verified_content_hashed_and_read_only(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    commit = git_repository(repo)
    source = materialize_commit(repo, commit, tmp_path / "materialized")
    assert source.verified and source.commit_hash == commit
    assert (Path(source.path) / "source.toy").read_text() == "fn demo\n"
    assert Path(source.path).stat().st_mode & 0o222 == 0
    assert (Path(source.path) / "source.toy").stat().st_mode & 0o222 == 0


def test_engine_stops_whole_execution_after_signal_and_preserves_partial_proof(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    commit = git_repository(repo)
    image = h("image")
    runtime = FakeContainerRuntime(
        {"prove": FakeStageBehavior(signal=15, artifacts={"partial.log": b"partial"})},
        available_images=(image,),
    )
    plan = ExecutionPlan.create(
        request_id=uuid4(),
        worker_execution_id=uuid4(), assigned_worker_identity="spiffe://scbench/worker/test",
        configuration=ConfigurationVersionReference(version="1", content_hash=h("config")),
        platform="linux/amd64", image_manifest_digest=image,
        stages=(ExecutionStage(
            stage_id="prove", argv=("fake",),
            mounts=(
                MountPlan(source="source", target="/scbench/source", read_only=True),
                MountPlan(source="proof", target="/scbench/proof", read_only=False),
            ),
        ),),
        tracer="fake", environment_allowlist=frozenset(),
    )
    result = ExecutionEngine(runtime).execute(
        plan, execution_id="run-1", repository=repo, commit=commit,
        workspace=tmp_path / "work", budget_ms=100,
    )
    assert result.abnormal_exit and not result.timed_out
    assert "run-1" in runtime.stopped_executions
    assert (Path(result.proof_root) / "partial.log").read_bytes() == b"partial"
    assert result.started_at.root.microsecond % 1000 == 0
    assert result.ended_at.root.microsecond % 1000 == 0


def test_engine_refuses_frontend_proof_writer() -> None:
    image = h("image")
    plan = ExecutionPlan.create(
        request_id=uuid4(), worker_execution_id=uuid4(),
        assigned_worker_identity="spiffe://scbench/worker/test",
        configuration=ConfigurationVersionReference(version="1", content_hash=h("config")),
        platform="linux/amd64", image_manifest_digest=image,
        stages=(ExecutionStage(stage_id="translate", argv=("fake",), mounts=(MountPlan(source="proof", target="/proof", read_only=False),)),),
        tracer="fake",
    )
    with pytest.raises(ExecutionError, match="may not write proof evidence"):
        from scbench.execution.engine import validate_stage_isolation
        validate_stage_isolation(plan.stages)


def test_cgroup_totals_and_parallelism_are_derived_from_primary_sources(tmp_path: Path) -> None:
    (tmp_path / "cpu.stat").write_text("usage_usec 12500\n", encoding="ascii")
    (tmp_path / "memory.peak").write_text("4096\n", encoding="ascii")
    totals = read_cgroup_v2_totals(tmp_path)
    assert totals.cpu_time.value.root == 12
    assert totals.peak_memory_bytes.value == 4096
    events = (
        ProcessEvent(kind=ProcessEventKind.LAUNCH, process_id="a", monotonic_ns=1),
        ProcessEvent(kind=ProcessEventKind.LAUNCH, process_id="b", monotonic_ns=2),
        ProcessEvent(kind=ProcessEventKind.EXIT, process_id="a", monotonic_ns=3),
        ProcessEvent(kind=ProcessEventKind.EXIT, process_id="b", monotonic_ns=4),
    )
    assert derive_effective_parallelism(events).maximum_parallel_processes == 2


def test_launch_shim_preserves_argv_environment_and_records_hashes(tmp_path: Path) -> None:
    executable = tmp_path / "solver"
    executable.write_text("#!/bin/sh\nprintf '%s|%s' \"$1\" \"$ONLY_ALLOWED\"\n", encoding="utf-8")
    executable.chmod(0o755)
    expected = Hash.from_hex(hashlib.sha256(executable.read_bytes()).hexdigest())
    shim = PinnedLaunchShim(expected)
    environment = {"PATH": os.environ.get("PATH", ""), "ONLY_ALLOWED": "kept"}
    result = shim.launch((str(executable), "argument with spaces"), environment=environment, cwd=tmp_path, timeout_ms=1000)
    assert result.stdout == b"argument with spaces|kept"
    assert result.argv == (str(executable), "argument with spaces")
    assert result.environment == environment
    assert result.final_executable_hash == expected
    assert result.shim_hash != expected


def test_cold_plan_keeps_certificate_read_only_and_refuses_unshadowable_cache(tmp_path: Path) -> None:
    inspections = (
        LocationInspection(
            location_id="cache", path=".", proof_state_class=ProofStateClass.CACHE,
            inspected=True, had_content=Unavailable.with_value(True), shadowable=False,
            belongs_to_solution=True,
        ),
        LocationInspection(
            location_id="certificate", path="proof.json", proof_state_class=ProofStateClass.CERTIFICATE,
            inspected=True, had_content=Unavailable.with_value(True), shadowable=True,
            belongs_to_solution=True,
        ),
    )
    mode = ProofCertificateMode(creusot_mode="why3find-force", gnatprove_session_hints="ignore", gnatprove_manifest_hints="ignore")
    plan = build_cold_plan(RunKind.COLD_RUN, inspections, tool_name="Creusot", proof_certificate_mode=mode)
    assert "--no-cache" in plan.extra_argv
    assert any(action.location_id == "certificate" and action.read_only for action in plan.mount_actions)
    assert cold_isolation_failures(RunKind.COLD_RUN, inspections)[0].code == "proof-cache-unshadowable"


def test_test_vector_runner_continues_after_failure_and_records_build_settings(tmp_path: Path) -> None:
    vectors = tuple(
        TestVector.model_validate({
            "test_vector_id": key, "input": {"kind": "json", "value": key},
            "expected_output": {"kind": "json", "value": key}, "expected_error": None,
        })
        for key in ("first", "second", "third")
    )
    seen: list[str] = []
    executor = CallableTestExecutor(
        lambda plan, config, root: TestBuildResult(succeeded=True, compiler_output=b"compiler", executable="fake"),
        lambda build, vector, timeout, root: (
            seen.append(vector.test_vector_id) or VectorObservation(
                completed=True,
                output={"kind": "json", "value": "wrong"} if vector.test_vector_id == "first" else vector.expected_output,
            )
        ),
    )
    configuration = TestConfiguration.model_validate({
        "tool": "Creusot", "build": {"compiler": "rustc", "compiler_version": "1.80", "flags": ["-O"], "optimization_level": "2"},
        "runtime_checks_enabled": True, "per_vector_time_limit": 100,
        "output_comparison": {"kind": "exact-json", "absolute_tolerance": None, "relative_tolerance": None},
        "error_comparison_rule": "exact",
    })
    result = TestVectorRunner(FakeToolAdapter(), executor).run(
        task=SimpleNamespace(), solution=SimpleNamespace(), vectors=vectors,
        configuration=configuration, verification_status=RunStatus.COMPLETED, output_root=tmp_path,
    )
    assert seen == ["first", "second", "third"]
    assert [item.status for item in result.results] == [TestResultStatus.FAIL, TestResultStatus.PASS, TestResultStatus.PASS]
    assert result.compiler_version == "1.80" and result.compiler_flags == ("-O",)
    assert Path(result.compiler_output_path).read_bytes() == b"compiler"
