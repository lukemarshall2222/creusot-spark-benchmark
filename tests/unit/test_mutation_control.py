from __future__ import annotations

import hashlib
from decimal import Decimal

from scbench.adapters.evidence import DeclaredLimit, LimitMeasure, LimitScope
from scbench.adapters.fake import fake_capability_report, probe_solver
from scbench.adapters.fake.common import provenance
from scbench.config.models import SolverIdentity
from scbench.core import AttemptResult, GoalOutcome, Hash, MutationKind, TaskOutcome
from scbench.execution import FakeContainerRuntime
from scbench.metrics import MutationGoalObservation, MutationRunObservation
from scbench.mutation import (
    BaseSolverPair,
    ControlReplayService,
    MutationDisposition,
    MutationPlan,
    MutationPlanEntry,
    MutationWorkflow,
    QueryMutationExecution,
)
from scbench.ops import InMemoryOperationsStore
from scbench.store import InMemoryResultsStore, RecordType
from scbench.sweep import DirectExecutionPurpose, DirectSolverExecutor, DirectSolverRequest


def direct_request(tmp_path, name: str, content: bytes = b"(assert true)\n(check-sat)\n"):
    path = tmp_path / f"{name}.smt2"
    path.write_bytes(content)
    solver = probe_solver("fake:image")
    assert solver.driver.value is not None
    identity = SolverIdentity(
        name=solver.name,
        reported_version=solver.reported_version,
        executable_hash=solver.executable_hash,
        runtime_closure_hash=solver.runtime_closure.closure_hash,
        runtime_closure=[],
        version_probe=[solver.executable_path, "--version"],
        version_probe_timeout="1s",
    )
    limit = DeclaredLimit(
        value=Decimal(1000), measure=LimitMeasure.WALL_CLOCK,
        scope=LimitScope.SOLVER_CALL, unit="ms", **provenance(name, "limit-rule")
    )
    return DirectSolverRequest(
        purpose=DirectExecutionPurpose.QUERY_MUTATION,
        input_path=str(path),
        input_hash=Hash.from_hex(hashlib.sha256(content).hexdigest()),
        solver=solver,
        expected_identity=identity,
        image_manifest_digest=solver.platform_image_manifest_digest,
        driver_name=solver.driver.value.name,
        driver_bundle_hash=solver.driver.value.bundle_hash,
        command_template=("{solver}", "--input", "{input}", "--timeout", "{time_limit_ms}"),
        declared_limits=(limit,), output_directory=str(tmp_path / f"out-{name}"),
        timeout_ms=1000, platform="linux/amd64",
    )


def test_control_replays_every_input_and_marks_only_reproduced_proved_pairs_comparable(tmp_path) -> None:
    runtime = FakeContainerRuntime()
    service = ControlReplayService(
        DirectSolverExecutor(runtime),
        classifier=lambda result: AttemptResult.PROVED if result.plan.input_path.endswith("good.smt2") else AttemptResult.UNKNOWN,
    )
    result = service.replay(
        base_run_id="base",
        pairs=(
            BaseSolverPair(root_goal_id="good", solver="fake-solver", base_attempt_result=AttemptResult.PROVED, request=direct_request(tmp_path, "good")),
            BaseSolverPair(root_goal_id="bad", solver="fake-solver", base_attempt_result=AttemptResult.PROVED, request=direct_request(tmp_path, "bad")),
        ),
        capabilities=fake_capability_report(),
    )
    assert len(runtime.requests) == 2
    assert result.record.kind == MutationKind.CONTROL
    assert not result.record.configured_mutation_count
    assert not result.record.stability_denominator
    assert result.record.comparability() == {
        ("good", "fake-solver"): True,
        ("bad", "fake-solver"): False,
    }
    assert result.record.outcomes[1].base_attempt_result == AttemptResult.PROVED
    assert result.record.outcomes[1].control_attempt_result == AttemptResult.UNKNOWN


def test_direct_executor_failure_becomes_noncomparable_control_evidence(tmp_path) -> None:
    request = direct_request(tmp_path, "broken")
    request = request.model_copy(update={"input_hash": Hash.from_hex("0" * 64)})
    service = ControlReplayService(DirectSolverExecutor(FakeContainerRuntime()))
    result = service.replay(
        base_run_id="base",
        pairs=(BaseSolverPair(root_goal_id="g", solver="fake-solver", base_attempt_result=AttemptResult.PROVED, request=request),),
        capabilities=fake_capability_report(),
    )
    outcome = result.record.outcomes[0]
    assert not outcome.comparable
    assert outcome.control_attempt_result == AttemptResult.ERROR
    assert "hash mismatch" in outcome.failure


def test_query_workflow_stores_control_first_and_schedules_stability(tmp_path) -> None:
    runtime = FakeContainerRuntime()
    store = InMemoryResultsStore()
    operations = InMemoryOperationsStore()
    control = ControlReplayService(DirectSolverExecutor(runtime), store=store)
    workflow = MutationWorkflow(control_service=control, results=store, operations=operations)
    entry = MutationPlanEntry(
        mutation_id="mutation-1", base_run_id="base",
        kind=MutationKind.SOLVER_SYMBOL_RENAMING, mutation_seed=1,
        generator_version="query-v1", ordinal=0,
    )
    plan = MutationPlan(
        base_run_id="base", entries=(entry,),
        configured_counts={MutationKind.SOLVER_SYMBOL_RENAMING: 1},
    )

    def execute_mutation(item, outcomes):
        assert len(runtime.requests) == 1  # mandatory control completed first
        return QueryMutationExecution(
            observation=MutationRunObservation(
                mutation_id=item.mutation_id, kind=item.kind,
                disposition=MutationDisposition.VALID,
                task_outcome=TaskOutcome.FULLY_VERIFIED, query_level=True,
                goals=(MutationGoalObservation(
                    base_goal_id="g", solver="fake-solver", mutation_goal_id="g",
                    outcome=GoalOutcome.PROVED,
                ),),
            ),
            full_evidence={"wall_time_ms": 4, "goal_outcomes": {"g": "proved"}},
        )

    result = workflow.execute_query_series(
        plan=plan,
        control_pairs=(BaseSolverPair(
            root_goal_id="g", solver="fake-solver",
            base_attempt_result=AttemptResult.PROVED,
            request=direct_request(tmp_path, "control"),
        ),),
        capabilities=fake_capability_report(), execute_mutation=execute_mutation,
    )
    records = store.records(RecordType.MUTATION_RUN)
    assert [item.schema_version for item in records] == [
        "mutation-control-run-v1", "mutation-run-v1"
    ]
    assert result.mutation_records[0].observation.goals[0].comparable
    assert len(operations.derivations()) == 1
    assert operations.derivations()[0].trigger == "mutation-run-appended:stability"
