from __future__ import annotations

import sys
from pathlib import Path

import pytest

from scbench.adapters.evidence import SolverAttemptNode
from scbench.adapters.fake import (
    FakeLaunchShim,
    FakeNormalizationError,
    FakeScenario,
    FakeToolAdapter,
    create_scenario_artifacts,
    extract_specification,
    mutate_source,
    normalize_artifacts,
)
from scbench.adapters.protocol import ControlledStrategyModeKind
from scbench.core import MutationKind, ProofCacheState


def test_missing_and_malformed_result_artifacts_fail_closed(tmp_path: Path) -> None:
    missing = create_scenario_artifacts(FakeScenario.MISSING_ARTIFACT, tmp_path / "missing")
    malformed = create_scenario_artifacts(FakeScenario.MALFORMED_ARTIFACT, tmp_path / "malformed")

    with pytest.raises(FakeNormalizationError, match="missing"):
        normalize_artifacts(missing)
    with pytest.raises(FakeNormalizationError, match="malformed"):
        normalize_artifacts(malformed)


def test_cache_calibration_and_unmatched_justification_scenarios(tmp_path: Path) -> None:
    cache = normalize_artifacts(
        create_scenario_artifacts(FakeScenario.CACHE_HIT, tmp_path / "cache")
    )
    calibrated = normalize_artifacts(
        create_scenario_artifacts(
            FakeScenario.CALIBRATION_SCALED_LIMITS, tmp_path / "calibrated"
        )
    )
    unmatched = normalize_artifacts(
        create_scenario_artifacts(
            FakeScenario.UNMATCHED_TOOL_JUSTIFICATION, tmp_path / "unmatched"
        )
    )

    assert cache.proof_cache.state.value == ProofCacheState.AVAILABLE
    assert next(goal for goal in cache.root_goals if goal.goal_id == "goal-assert").attempt_tree == ()
    attempt_node = calibrated.root_goals[0].attempt_tree[0]
    assert isinstance(attempt_node, SolverAttemptNode)
    assert attempt_node.attempt.declared_limits[0].value == 1000
    assert attempt_node.attempt.effective_limits[0].value == 1500
    assert attempt_node.attempt.calibration_data_hash.value.state == "value"
    assert calibrated.effective_settings.settings[0].effective_value.value == "1500"
    assert len(unmatched.tool_reported_trusted_items) == 1
    assert unmatched.tool_reported_trusted_items[0].matched_candidate_id is None


def test_toy_name_resolution_fails_hash_on_unresolved_dependency() -> None:
    resolved_source = {
        "main.toy": "contract main uses helper: result\nlemma helper: true\n"
    }
    unresolved_source = {
        "main.toy": "contract main uses missing: result\nlemma helper: true\n"
    }

    resolved = extract_specification(resolved_source)
    unresolved = extract_specification(unresolved_source)

    assert resolved.specification_hash.state == "value"
    assert resolved.unresolved_dependencies == ()
    assert unresolved.specification_hash.state == "unavailable"
    assert unresolved.unresolved_dependencies == ("missing",)
    main = next(element for element in unresolved.elements if element.qualified_identity == "main")
    dependency = main.dependencies[0]
    assert dependency.target_identity == "missing"
    assert not dependency.resolved


def test_toy_constructs_classification_and_escape_hatches() -> None:
    adapter = FakeToolAdapter()
    source = {
        "main.toy": """\
contract demo uses helper: result
lemma helper: true
invariant inv: true
assertion check: true
trusted-region bypass
external-spec ext uses helper: trusted
transformation goal split
fn body
"""
    }

    classification = adapter.classify_lines(source, {})
    hatches = adapter.detect_escape_hatches(source, {})
    interactive = adapter.detect_interactive_proof(source, (), {})

    assert {span.construct_kind for span in classification.spans} == {
        "contract",
        "lemma",
        "invariant",
        "assertion",
        "trusted-region",
        "external-spec",
        "transformation",
    }
    assert {hatch.kind for hatch in hatches} == {"trusted-region", "external-specification"}
    assert interactive.transformation_names == ("split",)


def test_toy_mutations_are_deterministic_and_preserve_resolution() -> None:
    source = {
        "main.toy": "contract main uses helper: result\nlemma helper: true\nassertion check uses helper: true\n"
    }

    first = mutate_source(source, MutationKind.SOURCE_IDENTIFIER_RENAMING, 17)
    second = mutate_source(source, MutationKind.SOURCE_IDENTIFIER_RENAMING, 17)
    reordered = mutate_source(source, MutationKind.SOURCE_DECLARATION_REORDERING, 11)

    assert first == second
    assert first.files != source
    assert extract_specification(first.files).unresolved_dependencies == ()
    assert (
        extract_specification(reordered.files).specification_hash
        == extract_specification(source).specification_hash
    )


def test_fake_probes_launch_shim_and_runtime_closure(tmp_path: Path) -> None:
    adapter = FakeToolAdapter()
    environment = adapter.probe_environment("fake:image")
    solver = adapter.probe_solvers("fake:image", {})[0]
    closure = adapter.resolve_runtime_closure("fake:image", solver.executable_path)
    shim = FakeLaunchShim()
    launched = shim.launch(
        [sys.executable, "-c", "print('fake launch')"],
        cwd=tmp_path,
    )

    assert environment.component_versions["tool"] == "1.0"
    assert environment.host_attributes["cpu_architecture"] == "fake64"
    assert closure == solver.runtime_closure
    assert launched.argv[0] == sys.executable
    assert launched.stdout == b"fake launch\n"
    assert launched.exit_status == 0
    assert shim.records == [launched]


def test_both_controlled_modes_and_solver_sweep_are_explicit() -> None:
    adapter = FakeToolAdapter()
    constrained = adapter.plan_controlled_strategy(
        None,
        {"mode": ControlledStrategyModeKind.CONSTRAINED_WHY3FIND, "limit_ms": 700},
    )
    harness = adapter.plan_controlled_strategy(
        None,
        {"mode": ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3, "limit_ms": 900},
    )
    sweep = adapter.plan_solver_sweep(
        None,
        {"solvers": ("fake-solver", "second-fake-solver"), "limit_ms": 500},
    )

    assert constrained.mode == ControlledStrategyModeKind.CONSTRAINED_WHY3FIND
    assert "--calibration-velocity=1" in constrained.stages[1].argv
    assert harness.mode == ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3
    assert "--direct" in harness.stages[1].argv
    assert not constrained.transformations_enabled and not harness.splitting_enabled
    assert [plan.plan_id for plan in sweep] == [
        "fake-sweep-fake-solver",
        "fake-sweep-second-fake-solver",
    ]
    assert all("--limit-ms=500" in plan.stages[0].argv for plan in sweep)


def test_fake_adapter_cache_plan_clears_only_required_run_kinds() -> None:
    adapter = FakeToolAdapter()

    assert adapter.proof_cache_plan(".", "solver-sweep").clear_locations == (".fake-cache",)
    assert adapter.proof_cache_plan(".", "normal").clear_locations == ()
