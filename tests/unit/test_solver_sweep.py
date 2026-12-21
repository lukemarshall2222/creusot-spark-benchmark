from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scbench.adapters.evidence import ProofMeans, SolverAttemptNode
from scbench.adapters.fake import (
    FakeScenario,
    FakeToolAdapter,
    create_scenario_artifacts,
    fake_capability_report,
    normalize_artifacts,
    probe_solver,
)
from scbench.adapters.fake.common import fake_hash, provenance
from scbench.config.models import SolverIdentity
from scbench.core import AttemptResult, EvidenceRef, GoalOutcome, Hash, Unavailable
from scbench.execution import FakeContainerRuntime, build_cold_plan
from scbench.run.models import AssignedSettings, RunKind
from scbench.run.settings import resolve_assigned_settings
from scbench.sweep import (
    DirectExecutionError,
    DirectExecutionPurpose,
    DirectSolverExecutor,
    DirectSolverRequest,
    NativeSweepInvocationResult,
    SweepMergeError,
    SweepPlanningError,
    derive_unique_solver_counts,
    merge_native_solver_sweep,
    plan_native_solver_sweep,
)
from tests.run_helpers import StoredTask, request, run_configuration


def _assigned(solvers: tuple[str, ...]) -> AssignedSettings:
    run_request = request(run_kind=RunKind.SOLVER_SWEEP)
    resolved = resolve_assigned_settings(
        run_request, run_configuration(), task_version=StoredTask()
    )
    assert resolved.settings is not None
    original = resolved.settings
    return AssignedSettings.create(
        prover_settings=original.prover_settings.model_copy(
            update={"solvers": list(solvers)}
        ),
        solver_identities=original.solver_identities,
        controlled_strategy_mode=original.controlled_strategy_mode,
        controlled_strategy_fixture_hash=original.controlled_strategy_fixture_hash,
        proof_certificate_mode=original.proof_certificate_mode,
        value_sources=original.value_sources,
    )


def _normalized(tmp_path: Path, solver: str, *, result: AttemptResult = AttemptResult.PROVED):
    root = tmp_path / solver
    run = normalize_artifacts(
        create_scenario_artifacts(
            FakeScenario.FULLY_PROVED, root, solver_name=solver
        )
    )
    updated_roots = []
    for goal in run.root_goals:
        node = goal.attempt_tree[0]
        assert isinstance(node, SolverAttemptNode)
        attempt = node.attempt.model_copy(
            update={
                "raw_result": result.value,
                "normalized_result": node.attempt.normalized_result.model_copy(
                    update={"value": Unavailable.with_value(result)}
                ),
                "proving": result == AttemptResult.PROVED,
            }
        )
        outcome = GoalOutcome.PROVED if result == AttemptResult.PROVED else GoalOutcome.UNPROVED
        updated_roots.append(
            goal.model_copy(
                update={
                    "outcome": goal.outcome.model_copy(
                        update={"value": Unavailable.with_value(outcome)}
                    ),
                    "attempt_tree": (node.model_copy(update={"attempt": attempt}),),
                }
            )
        )
    return run.model_copy(update={"root_goals": tuple(updated_roots)})


def test_native_plan_preserves_solver_order_limits_and_exact_cold_isolation() -> None:
    adapter = FakeToolAdapter()
    assigned = _assigned(("cvc5", "z3"))
    cold = build_cold_plan(
        RunKind.SOLVER_SWEEP,
        (),
        tool_name="Creusot",
        proof_certificate_mode=assigned.proof_certificate_mode,
    )

    plan = plan_native_solver_sweep(
        adapter,
        request(run_kind=RunKind.SOLVER_SWEEP),
        assigned,
        cold,
    )

    assert plan.solvers == ("cvc5", "z3")
    assert tuple(item.solver for item in plan.invocations) == plan.solvers
    assert all("--limit-ms=1000" in item.process_plan.stages[0].argv for item in plan.invocations)
    assert "--solver=cvc5" in plan.invocations[0].process_plan.stages[0].argv
    assert "--solver=z3" in plan.invocations[1].process_plan.stages[0].argv
    assert plan.cold_proof_plan.required
    assert plan.declared_settings_hash == assigned.settings_hash.hex

    non_cold = cold.model_copy(update={"required": False})
    with pytest.raises(SweepPlanningError, match="Cold proof isolation"):
        plan_native_solver_sweep(
            adapter,
            request(run_kind=RunKind.SOLVER_SWEEP),
            assigned,
            non_cold,
        )


def test_merge_by_root_id_preserves_order_artifact_provenance_and_every_solver(
    tmp_path: Path,
) -> None:
    cvc5 = _normalized(tmp_path, "cvc5", result=AttemptResult.PROVED)
    z3 = _normalized(tmp_path, "z3", result=AttemptResult.UNKNOWN)
    cvc5_ref = EvidenceRef(artifact_hash=fake_hash("cvc5-results"), artifact_path="cvc5/results.json")
    z3_ref = EvidenceRef(artifact_hash=fake_hash("z3-results"), artifact_path="z3/results.json")

    merged = merge_native_solver_sweep(
        (
            NativeSweepInvocationResult(
                solver="cvc5", normalized_run=cvc5, artifact_refs=(cvc5_ref,)
            ),
            NativeSweepInvocationResult(
                solver="z3", normalized_run=z3, artifact_refs=(z3_ref,)
            ),
        ),
        ("cvc5", "z3"),
    )

    assert tuple(solver.name for solver in merged.resolved_solvers) == ("cvc5", "z3")
    assert [root.goal_id for root in merged.root_goals] == [
        root.goal_id for root in cvc5.root_goals
    ]
    for root in merged.root_goals:
        nodes = [node for node in root.attempt_tree if isinstance(node, SolverAttemptNode)]
        assert [node.attempt.solver.name for node in nodes] == ["cvc5", "z3"]
        assert len({node.attempt.attempt_id for node in nodes}) == 2
        assert root.outcome.value.value == GoalOutcome.PROVED
    assert cvc5_ref in merged.artifact_refs
    assert z3_ref in merged.artifact_refs


def test_merge_rejects_duplicate_or_identity_mismatched_roots(tmp_path: Path) -> None:
    first = _normalized(tmp_path, "cvc5")
    second = _normalized(tmp_path, "z3")
    bad_root = second.root_goals[0].model_copy(
        update={"normalized_root_fingerprint": fake_hash("mismatch")}
    )
    second = second.model_copy(update={"root_goals": (bad_root, *second.root_goals[1:])})

    with pytest.raises(SweepMergeError, match="mismatched identity metadata"):
        merge_native_solver_sweep(
            (
                NativeSweepInvocationResult(solver="cvc5", normalized_run=first),
                NativeSweepInvocationResult(solver="z3", normalized_run=second),
            ),
            ("cvc5", "z3"),
        )
    with pytest.raises(SweepMergeError, match="configured order"):
        merge_native_solver_sweep(
            (
                NativeSweepInvocationResult(solver="cvc5", normalized_run=first),
                NativeSweepInvocationResult(solver="cvc5", normalized_run=first),
            ),
            ("cvc5", "z3"),
        )


def test_failed_invocation_is_retained_and_makes_all_counts_unavailable(tmp_path: Path) -> None:
    first = _normalized(tmp_path, "cvc5")
    merged = merge_native_solver_sweep(
        (
            NativeSweepInvocationResult(solver="cvc5", normalized_run=first),
            NativeSweepInvocationResult(solver="z3", failure="process exited 2"),
        ),
        ("cvc5", "z3"),
    )

    counts = derive_unique_solver_counts(
        merged, ("cvc5", "z3"), is_solver_sweep=True
    )

    assert not counts.available
    assert {(item.root_goal_id, item.solver) for item in counts.missing_pairs} == {
        (root.goal_id, "z3") for root in merged.root_goals
    }
    assert all(value.reason_code == "incomplete-solver-sweep" for value in counts.solver_counts.values())
    assert any(issue.code == "solver-sweep-invocation-failed" for issue in merged.issues)


def test_internal_roots_are_outside_matrix_and_interrupted_attempt_is_missing(tmp_path: Path) -> None:
    run = _normalized(tmp_path, "z3", result=AttemptResult.INTERRUPTED)
    internal = run.root_goals[0].model_copy(
        update={
            "attempt_tree": (),
            "outcome": run.root_goals[0].outcome.model_copy(
                update={"value": Unavailable.with_value(GoalOutcome.PROVED)}
            ),
            "proof_means": (
                ProofMeans(
                    kind="front-end",
                    detail="range check",
                    **provenance("internal/results.json", "internal-proof"),
                ),
            ),
        }
    )
    run = run.model_copy(update={"root_goals": (internal, run.root_goals[1])})

    counts = derive_unique_solver_counts(run, ("z3",), is_solver_sweep=True)

    assert not counts.available
    assert counts.applicable_root_goal_count == 1
    assert [(item.root_goal_id, item.solver, item.reason) for item in counts.missing_pairs] == [
        (run.root_goals[1].goal_id, "z3", "only-interrupted-attempts")
    ]


def _direct_request(tmp_path: Path) -> DirectSolverRequest:
    input_path = tmp_path / "goal.smt2"
    input_path.write_text("(assert true)\n(check-sat)\n", encoding="utf-8")
    solver = probe_solver("fake:image")
    identity = SolverIdentity(
        name=solver.name,
        reported_version=solver.reported_version,
        executable_hash=solver.executable_hash,
        runtime_closure_hash=solver.runtime_closure.closure_hash,
        runtime_closure=[],
        version_probe=[solver.executable_path, "--version"],
        version_probe_timeout="1s",
    )
    assert solver.driver.value is not None
    return DirectSolverRequest(
        purpose=DirectExecutionPurpose.SOLVER_SWEEP,
        input_path=str(input_path),
        input_hash=Hash.from_hex(hashlib.sha256(input_path.read_bytes()).hexdigest()),
        solver=solver,
        expected_identity=identity,
        image_manifest_digest=solver.platform_image_manifest_digest,
        driver_name=solver.driver.value.name,
        driver_bundle_hash=solver.driver.value.bundle_hash,
        command_template=("{solver}", "--input", "{input}", "--timeout", "{time_limit_ms}"),
        declared_limits=_normalized(tmp_path, "fake-solver").root_goals[0].attempt_tree[0].attempt.declared_limits,
        output_directory=str(tmp_path / "direct-output"),
        timeout_ms=1000,
        platform="linux/amd64",
    )


def test_direct_sweep_refuses_missing_capability_and_identity_mismatch(tmp_path: Path) -> None:
    request_value = _direct_request(tmp_path)
    executor = DirectSolverExecutor(FakeContainerRuntime())
    capabilities = fake_capability_report().model_copy(
        update={"direct_execution_equivalence": False}
    )
    with pytest.raises(DirectExecutionError, match="equivalence fixture"):
        executor.plan(request_value, capabilities)

    mismatch = request_value.model_copy(
        update={
            "expected_identity": request_value.expected_identity.model_copy(
                update={"executable_hash": fake_hash("wrong-binary")}
            )
        }
    )
    with pytest.raises(DirectExecutionError, match="identity mismatch"):
        executor.plan(mismatch, fake_capability_report())


def test_direct_executor_uses_pinned_image_driver_input_and_limits(tmp_path: Path) -> None:
    request_value = _direct_request(tmp_path)
    runtime = FakeContainerRuntime()
    result = DirectSolverExecutor(runtime).execute(
        request_value, fake_capability_report(), execution_id="direct-test"
    )

    assert result.process.exit_status == 0
    assert len(runtime.requests) == 1
    launched = runtime.requests[0]
    assert launched.image_manifest_digest == request_value.image_manifest_digest
    assert launched.network_allowed is False
    assert launched.stage.argv[0] == request_value.solver.executable_path
    assert "/scbench/input/goal.smt2" in launched.stage.argv
    assert "1000" in launched.stage.argv
    assert launched.stage.mounts[0].read_only


def test_unique_counts_are_unavailable_for_non_sweep_run(tmp_path: Path) -> None:
    run = _normalized(tmp_path, "z3")
    counts = derive_unique_solver_counts(run, ("z3",), is_solver_sweep=False)
    assert counts.solver_counts["z3"].reason_code == "not-solver-sweep"
    assert counts.internally_proved_without_solver.reason_code == "not-solver-sweep"
