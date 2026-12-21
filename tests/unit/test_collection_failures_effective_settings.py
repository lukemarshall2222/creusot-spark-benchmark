from __future__ import annotations

from decimal import Decimal
from tempfile import TemporaryDirectory

import pytest

from scbench.adapters.fake import (
    FakeNormalizationError,
    FakeScenario,
    create_scenario_artifacts,
    normalize_artifacts,
)
from scbench.adapters.fake.common import fake_hash, fake_rule
from scbench.collect import collect_goals, diagnose_root_set, verify_effective_settings
from scbench.core import ExperimentalCondition, ExclusionFlagReason, Unavailable
from scbench.run.models import AssignedSettings
from scbench.run.settings import resolve_assigned_settings
from scbench.strategy import CalibrationEvidence, CalibrationReferenceLimit
from tests.run_helpers import request, run_configuration


def _run(scenario: FakeScenario, *, split_variant: str = "split-success"):
    with TemporaryDirectory() as directory:
        artifacts = create_scenario_artifacts(
            scenario,
            directory,
            split_variant=split_variant,
        )
        return normalize_artifacts(artifacts)


def _assigned_for_fake_solver() -> AssignedSettings:
    resolved = resolve_assigned_settings(request(), run_configuration()).settings
    assert resolved is not None
    prover_settings = resolved.prover_settings.model_copy(
        update={"solvers": ["fake-solver"]}
    )
    return AssignedSettings.create(
        prover_settings=prover_settings,
        solver_identities=resolved.solver_identities,
        controlled_strategy_mode=resolved.controlled_strategy_mode,
        controlled_strategy_fixture_hash=resolved.controlled_strategy_fixture_hash,
        proof_certificate_mode=resolved.proof_certificate_mode,
        value_sources=resolved.value_sources,
    )


def _calibration(run) -> CalibrationEvidence:
    attempt = run.root_goals[0].attempt_tree[0].attempt
    calibration_hash = attempt.calibration_data_hash.value.value
    assert calibration_hash is not None
    declared = attempt.declared_limits[0]
    return CalibrationEvidence(
        calibration_file_hash=calibration_hash,
        velocity=Decimal("1.5"),
        reference_limits=(
            CalibrationReferenceLimit(
                solver=attempt.solver.name,
                value=declared.value,
                measure=declared.measure,
                scope=declared.scope,
                unit=declared.unit,
            ),
        ),
    )


@pytest.mark.parametrize(
    "scenario",
    (FakeScenario.MISSING_ARTIFACT, FakeScenario.MALFORMED_ARTIFACT),
)
def test_unreadable_or_absent_result_artifact_fails_collection(
    scenario: FakeScenario,
) -> None:
    with TemporaryDirectory() as directory:
        artifacts = create_scenario_artifacts(scenario, directory)
        with pytest.raises(FakeNormalizationError):
            normalize_artifacts(artifacts)


def test_missing_and_unmapped_goal_statuses_are_collection_failures() -> None:
    missing = collect_goals(
        _run(FakeScenario.TOOL_ERROR),
        outcome_mapping=fake_rule("unit-goal-outcomes"),
    )
    unmapped = collect_goals(
        _run(FakeScenario.UNKNOWN_STATUS),
        outcome_mapping=fake_rule("unit-goal-outcomes"),
    )

    assert "missing-goal-status" in {failure.code for failure in missing.failures}
    assert "unknown-goal-status" in {failure.code for failure in unmapped.failures}
    assert all(
        failure.source_location is not None
        for failure in (*missing.failures, *unmapped.failures)
        if failure.affected_id and failure.code != "adapter-collection-failed"
    )


def test_missing_check_status_and_zero_roots_are_collection_failures() -> None:
    flow_run = _run(FakeScenario.FLOW_FAILURE)
    check = flow_run.flow_initialization_checks[0]
    missing_result = check.result.model_copy(
        update={"value": Unavailable.unavailable("missing-check-status", "no status")}
    )
    flow_run = flow_run.model_copy(
        update={
            "flow_initialization_checks": (
                check.model_copy(update={"result": missing_result}),
            )
        }
    )
    missing_check = collect_goals(
        flow_run, outcome_mapping=fake_rule("unit-goal-outcomes")
    )
    zero = collect_goals(
        _run(FakeScenario.ZERO_ROOT_GOALS),
        outcome_mapping=fake_rule("unit-goal-outcomes"),
    )

    assert "missing-check-status" in {failure.code for failure in missing_check.failures}
    assert "zero-root-goals" in {failure.code for failure in zero.failures}


def test_split_tree_variation_under_fixed_roots_is_not_collection_failure() -> None:
    early = collect_goals(
        _run(FakeScenario.RESULT_DEPENDENT_SPLIT_TREES, split_variant="early-success"),
        outcome_mapping=fake_rule("unit-goal-outcomes"),
    )
    split = collect_goals(
        _run(FakeScenario.RESULT_DEPENDENT_SPLIT_TREES, split_variant="split-success"),
        outcome_mapping=fake_rule("unit-goal-outcomes"),
    )

    diagnostic = diagnose_root_set(
        tuple(root.goal_id for root in early.roots),
        tuple(root.goal_id for root in split.roots),
        identical_inputs=True,
    )

    assert not diagnostic.collection_failed
    assert not diagnostic.root_set_changed


def test_out_of_box_calibration_scaling_is_not_reported_as_setting_drift() -> None:
    run = _run(FakeScenario.CALIBRATION_SCALED_LIMITS)

    result = verify_effective_settings(
        run,
        _assigned_for_fake_solver(),
        ExperimentalCondition.OUT_OF_THE_BOX,
        calibration=_calibration(run),
    )

    assert result.limit_evaluation.valid
    assert not any(
        finding.code in {"effective-setting-difference", "effective-limit-difference"}
        for finding in result.findings
    )
    assert ExclusionFlagReason.INVALID_SETTINGS not in result.exclusion_flags


def test_launch_closure_mismatch_is_invalid_and_shim_is_recorded_separately() -> None:
    run = _run(FakeScenario.FULLY_PROVED)
    launch = run.process_telemetry.launches[0].model_copy(
        update={"runtime_closure_hash": fake_hash("different-runtime-closure")}
    )
    run = run.model_copy(
        update={
            "process_telemetry": run.process_telemetry.model_copy(
                update={"launches": (launch,)}
            )
        }
    )

    result = verify_effective_settings(
        run,
        _assigned_for_fake_solver(),
        ExperimentalCondition.CONTROLLED,
    )

    assert "solver-identity-difference" in {finding.code for finding in result.findings}
    assert ExclusionFlagReason.INVALID_SETTINGS in result.exclusion_flags
    verified_launch = result.launches[0]
    assert not verified_launch.valid
    assert verified_launch.matched_solver == "fake-solver"
    assert verified_launch.executable_path != verified_launch.launch_shim_path
    assert verified_launch.launch_shim_hash == launch.launch_shim_hash.hex


def test_missing_effective_settings_are_recorded_as_incomplete() -> None:
    run = _run(FakeScenario.FULLY_PROVED)
    run = run.model_copy(
        update={
            "effective_settings": run.effective_settings.model_copy(
                update={"settings": ()}
            )
        }
    )

    result = verify_effective_settings(
        run,
        _assigned_for_fake_solver(),
        ExperimentalCondition.CONTROLLED,
    )

    missing = {
        finding.setting
        for finding in result.findings
        if finding.code == "effective-setting-undetermined"
    }
    assert {"proof-strategy", "goal-splitting", "parallelism"} <= missing
    assert ExclusionFlagReason.INCOMPLETE_ENVIRONMENT in result.exclusion_flags


@pytest.mark.parametrize("maximum_parallelism, exceeds", ((0, False), (1, False), (2, True)))
def test_effective_parallelism_respects_assigned_bound(
    maximum_parallelism: int,
    exceeds: bool,
) -> None:
    run = _run(FakeScenario.FULLY_PROVED)
    run = run.model_copy(
        update={
            "process_telemetry": run.process_telemetry.model_copy(
                update={"maximum_parallel_processes": maximum_parallelism}
            )
        }
    )

    result = verify_effective_settings(
        run,
        _assigned_for_fake_solver(),
        ExperimentalCondition.CONTROLLED,
    )

    has_exceeded_finding = "effective-parallelism-exceeded" in {
        finding.code for finding in result.findings
    }
    assert has_exceeded_finding == exceeds
