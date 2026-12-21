from __future__ import annotations

import json
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from scbench.adapters.fake import FakeScenario, FakeToolAdapter, create_scenario_artifacts
from scbench.archive import FilesystemArchive, read_detail_object
from scbench.core import Hash, RunStatus, content_hash
from scbench.corpus.models import ConfigurationVersionReference, TaskVersion
from scbench.execution import (
    CallableTestExecutor,
    ExecutionEngine,
    FakeContainerRuntime,
    FakeStageBehavior,
    TestBuildResult,
    TestVectorRunner,
    VectorObservation,
)
from scbench.ops import InMemoryOperationsStore, OperationState
from scbench.run.models import RunKind
from scbench.run.orchestrator import PipelineRegistry, RunExecutionInputs, RunOrchestrator
from scbench.run.settings import resolve_assigned_settings
from scbench.store import InMemoryResultsStore, RecordType
from tests.corpus_helpers import task_data
from tests.run_helpers import configuration_hash, request, run_configuration


def git_repository(root: Path) -> str:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "P001"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "p001@example.invalid"], check=True)
    (root / "source.toy").write_text("fn participant_source\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "source.toy"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "solution"], check=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def registered_task(config_hash: Hash, *, vector_count: int = 1) -> TaskVersion:
    values = task_data()
    values["test_vectors"] = [
        {
            "test_vector_id": f"v{index}",
            "input": {"kind": "json", "value": index},
            "expected_output": {"kind": "json", "value": index},
            "expected_error": None,
        }
        for index in range(vector_count)
    ]
    values.update({
        "registration_configuration": {"version": "study-1", "content_hash": config_hash.model_dump(mode="json")},
        "content_hash": {"algorithm": "sha256", "hex": content_hash("task-v1", b"task")},
    })
    return TaskVersion.model_validate(values)


def scenario_artifacts(tmp_path: Path) -> dict[str, bytes]:
    root = tmp_path / "scenario"
    create_scenario_artifacts(FakeScenario.FULLY_PROVED, root)
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def orchestrator_fixture(
    tmp_path: Path,
    behavior: FakeStageBehavior,
    *,
    vector_count: int = 1,
    test_runner: TestVectorRunner | None = None,
    run_kind: RunKind = RunKind.NORMAL,
):
    repository = tmp_path / "repo"
    repository.mkdir()
    commit = git_repository(repository)
    configuration = run_configuration()
    digest = configuration_hash()
    task = registered_task(digest, vector_count=vector_count)
    run_request = request(commit=commit, run_kind=run_kind)
    settings = resolve_assigned_settings(run_request, configuration, task_version=task).settings
    assert settings is not None
    runtime = FakeContainerRuntime({
        "translate": FakeStageBehavior(artifacts={"results.json": b'{"forged":true}'}),
        "prove": behavior,
    })
    results = InMemoryResultsStore()
    operations = InMemoryOperationsStore()
    archive = FilesystemArchive(tmp_path / "archive", audit_store=results)
    orchestrator = RunOrchestrator(
        engine=ExecutionEngine(runtime), operations=operations, results=results, archive=archive,
    )
    inputs = RunExecutionInputs(
        request=run_request, task=task, configuration=configuration,
        configuration_hash=digest, assigned_settings=settings, adapter=FakeToolAdapter(),
        repository=repository, workspace=tmp_path / "workspace", test_runner=test_runner,
    )
    return orchestrator, inputs, runtime, results, operations, archive


@pytest.mark.parametrize(
    ("behavior", "expected"),
    [
        (FakeStageBehavior(exit_status=2, artifacts={"partial.log": b"partial"}), RunStatus.TOOL_ERROR),
        (FakeStageBehavior(signal=15, artifacts={"partial.log": b"partial"}), RunStatus.TOOL_ERROR),
        (FakeStageBehavior(duration_ms=20_000, artifacts={"partial.log": b"partial"}), RunStatus.RUN_TIMEOUT),
    ],
)
def test_fake_pipeline_finalizes_abnormal_and_timeout_runs_with_partial_artifacts(
    tmp_path: Path, behavior: FakeStageBehavior, expected: RunStatus
) -> None:
    orchestrator, inputs, runtime, results, operations, archive = orchestrator_fixture(tmp_path, behavior)
    execution_id = uuid4()
    outcome = orchestrator.execute(inputs, execution_id=execution_id)
    assert outcome.record.run_status == expected
    assert outcome.record.task_outcome is None
    assert len(results.records(RecordType.RUN)) == 1
    assert operations.get(execution_id).state == OperationState.TERMINAL
    manifest = json.loads(archive.read_manifest(str(execution_id)))
    assert any(entry["run_relative_path"] == "partial.log" for entry in manifest["entries"])
    assert str(execution_id) in runtime.stopped_executions


def test_frontend_forgery_is_not_collected_and_test_vectors_continue(tmp_path: Path) -> None:
    artifacts = scenario_artifacts(tmp_path)
    seen: list[str] = []
    test_executor = CallableTestExecutor(
        lambda plan, config, root: TestBuildResult(succeeded=True, compiler_output=b"compiled", executable="fake"),
        lambda build, vector, timeout, root: (
            seen.append(vector.test_vector_id) or VectorObservation(
                completed=True,
                output={"kind": "json", "value": -1} if vector.test_vector_id == "v0" else vector.expected_output,
            )
        ),
    )
    test_runner = TestVectorRunner(FakeToolAdapter(), test_executor)
    orchestrator, inputs, runtime, results, operations, archive = orchestrator_fixture(
        tmp_path, FakeStageBehavior(artifacts=artifacts), vector_count=3, test_runner=test_runner
    )
    execution_id = uuid4()
    outcome = orchestrator.execute(inputs, execution_id=execution_id)
    assert outcome.record.run_status == RunStatus.COMPLETED
    assert seen == ["v0", "v1", "v2"]
    assert [item["status"] for item in outcome.record.execution_evidence.test_vector_results] == ["fail", "pass", "pass"]
    manifest = json.loads(archive.read_manifest(str(execution_id)))
    forged_hash = __import__("hashlib").sha256(b'{"forged":true}').hexdigest()
    forged_entries = [
        entry for entry in manifest["entries"]
        if entry.get("content_hash", {}).get("hex") == forged_hash
    ]
    assert len(forged_entries) == 1
    assert forged_entries[0]["logical_kind"] == "stage-evidence"
    assert forged_entries[0]["producer_stage"] == "front-end"
    assert any(entry["logical_kind"] == "fake-results" and entry.get("content_hash", {}).get("hex") != forged_hash for entry in manifest["entries"])
    assert len(results.records(RecordType.RUN)) == 1
    assert set(outcome.record.detail_objects) == {
        "root-goals", "attempt-trees", "solver-attempts", "solver-inputs"
    }
    assert read_detail_object(archive, outcome.record.detail_objects["root-goals"]).height == 2
    assert read_detail_object(archive, outcome.record.detail_objects["solver-attempts"]).height == 2
    assert outcome.record.mapping_versions["goal_category"].version == "1"
    assert outcome.record.source_analysis is not None
    assert outcome.record.source_analysis.lines.counts.state == "value"
    assert outcome.record.source_analysis.escape_hatches.catalog is not None
    assert outcome.record.source_analysis.interactive_proof.rules is not None


def test_restart_recovery_finalizes_one_tool_error_record(tmp_path: Path) -> None:
    orchestrator, inputs, runtime, results, operations, archive = orchestrator_fixture(
        tmp_path, FakeStageBehavior()
    )
    execution_id = uuid4()
    operations.enqueue(
        execution_id,
        inputs.request.model_dump(mode="json"),
        idempotency_key=f"execution:{execution_id}",
    )
    operations.transition(execution_id, OperationState.RUNNING, "running")
    restarted = RunOrchestrator(
        engine=orchestrator.engine,
        operations=operations,
        results=results,
        archive=archive,
        recovery_input_resolver=lambda entry: inputs,
    )
    first = restarted.recover_interrupted(execution_id)
    second = restarted.recover_interrupted(execution_id)
    assert first.record.run_status == RunStatus.TOOL_ERROR
    assert first.record.execution_evidence.interruption_reason is not None
    assert first.envelope.record_id == second.envelope.record_id
    assert len(results.records(RecordType.RUN)) == 1


def test_execution_id_retry_returns_the_same_terminal_record(tmp_path: Path) -> None:
    orchestrator, inputs, runtime, results, operations, archive = orchestrator_fixture(
        tmp_path, FakeStageBehavior(artifacts=scenario_artifacts(tmp_path))
    )
    execution_id = uuid4()
    first = orchestrator.execute(inputs, execution_id=execution_id)
    second = orchestrator.execute(inputs, execution_id=execution_id)
    assert first.envelope.record_id == second.envelope.record_id
    assert len(results.records(RecordType.RUN)) == 1
    assert len(results.records(RecordType.TASK_START)) == 1
    assert len(operations.derivations()) == 1
    assert operations.derivations()[0].source_record_id == first.envelope.record_id


def test_solver_sweep_uses_cold_native_plan_and_records_complete_attribution(
    tmp_path: Path,
) -> None:
    scenario_root = tmp_path / "sweep-scenario"
    create_scenario_artifacts(
        FakeScenario.FULLY_PROVED, scenario_root, solver_name="z3"
    )
    artifacts = {
        path.relative_to(scenario_root).as_posix(): path.read_bytes()
        for path in scenario_root.rglob("*")
        if path.is_file()
    }
    orchestrator, inputs, runtime, _results, _operations, archive = orchestrator_fixture(
        tmp_path,
        FakeStageBehavior(artifacts=artifacts),
        run_kind=RunKind.SOLVER_SWEEP,
    )

    outcome = orchestrator.execute(inputs)

    assert outcome.record.is_solver_sweep
    assert outcome.record.request.run_kind == RunKind.SOLVER_SWEEP
    assert outcome.record.collection_summary.get("is_solver_sweep") is True, outcome.record.collection_diagnostics
    unique = outcome.record.collection_summary["unique_solver_counts"]
    assert unique["solver_counts"]["z3"] == {
        "state": "value", "value": 2, "reason_code": None, "detail": None
    }
    assert len(runtime.requests) == 1
    assert "--solver=z3" in runtime.requests[0].stage.argv
    assert "--limit-ms=1000" in runtime.requests[0].stage.argv
    manifest = json.loads(archive.read_manifest(str(outcome.record.execution_id)))
    sweep_entries = [
        entry for entry in manifest["entries"]
        if entry.get("run_relative_path", "").startswith("solver-sweep/000-z3/")
    ]
    assert sweep_entries
    solver_inputs = [entry for entry in sweep_entries if entry["logical_kind"] == "Solver_Input"]
    assert len(solver_inputs) == 2
    assert all(entry["solver_name"] == "z3" for entry in solver_inputs)
    assert len({entry["root_goal_id"] for entry in solver_inputs}) == 2


def test_gate_stage_runs_after_normalization_and_before_recording(tmp_path: Path) -> None:
    orchestrator, inputs, runtime, results, operations, archive = orchestrator_fixture(
        tmp_path, FakeStageBehavior(artifacts=scenario_artifacts(tmp_path))
    )
    events: list[str] = []
    pipeline = PipelineRegistry()
    pipeline.register(
        "normalize",
        lambda context: events.append(
            "normalize-with-evidence" if context.normalized is not None else "normalize-missing"
        ),
    )
    pipeline.register("gate", lambda context: events.append("gate"))
    pipeline.register("record", lambda context: events.append("record"))
    orchestrator.pipeline = pipeline

    outcome = orchestrator.execute(inputs)

    assert events == ["normalize-with-evidence", "gate", "record"]
    assert outcome.record.exclusion_flags
    assert outcome.record.eligibility_snapshot_at_finalization.exclusion_reason_codes == tuple(
        flag.reason_code.value for flag in outcome.record.exclusion_flags
    )
