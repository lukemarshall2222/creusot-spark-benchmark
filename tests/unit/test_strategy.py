from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from scbench.adapters.evidence import LimitMeasure, LimitScope, SolverAttemptNode
from scbench.adapters.fake import (
    ConstrainedWhy3findFakeMode,
    FakeScenario,
    HarnessDrivenWhy3FakeMode,
    create_scenario_artifacts,
    normalize_artifacts,
)
from scbench.config.models import ControlledStrategyMode
from scbench.core import ExclusionFlagReason, ExperimentalCondition, Tool
from scbench.run.prestart import PreStartContext, PreStartEngine, registered_default_checks
from scbench.store import InMemoryResultsStore
from scbench.strategy import (
    CalibrationEvidence,
    CalibrationReferenceLimit,
    CalibrationRounding,
    EffectiveLimitEvidenceKind,
    RegisteredControlledStrategyMode,
    StrategyModeRegistry,
    derive_effective_limit,
    evaluate_solver_attempt_limits,
)
from tests.run_helpers import (
    TaskRegistryStub,
    adapter_registry,
    configuration_hash,
    request,
    run_configuration,
)


def _configured(registration: RegisteredControlledStrategyMode) -> ControlledStrategyMode:
    return ControlledStrategyMode(
        name=registration.name,
        adapter_id=registration.adapter_id,
        command_template=list(registration.command_template),
        effective_limit_evidence=registration.effective_limit_evidence.value,
        fixture_hash=registration.fixture_hash,
    )


def _selection_registry(*modes: RegisteredControlledStrategyMode) -> StrategyModeRegistry:
    registry = StrategyModeRegistry()
    for mode in modes:
        registry.register(mode)
    return registry


def _prestart_context(*, failed_fixtures: bool = False) -> PreStartContext:
    adapters, adapter = adapter_registry()
    if failed_fixtures:
        adapters.strategy_modes = _selection_registry(
            *(
                mode.model_copy(update={"fixture_passed": False})
                for mode in adapter.controlled_strategy_modes
            )
        )
    return PreStartContext(
        request=request(),
        configuration=run_configuration(),
        configuration_hash=configuration_hash(),
        results_store=InMemoryResultsStore(),
        task_registry=TaskRegistryStub(),
        participant_ids=frozenset({"P001"}),
        adapter_registry=adapters,
        adapter=adapter,
        commit_candidates=("a" * 40,),
    )


def _calibrated_run(tmp_path: Path):
    return normalize_artifacts(
        create_scenario_artifacts(FakeScenario.CALIBRATION_SCALED_LIMITS, tmp_path)
    )


def _first_attempt(run):
    node = run.root_goals[0].attempt_tree[0]
    assert isinstance(node, SolverAttemptNode)
    return node.attempt


def _calibration(run, **updates: object) -> CalibrationEvidence:
    attempt = _first_attempt(run)
    calibration_hash = attempt.calibration_data_hash.value.value
    assert calibration_hash is not None
    values: dict[str, object] = {
        "calibration_file_hash": calibration_hash,
        "velocity": Decimal("1.5"),
        "reference_limits": (
            CalibrationReferenceLimit(
                solver=attempt.solver.name,
                value=Decimal("1000"),
                measure=LimitMeasure.WALL_CLOCK,
                scope=LimitScope.SOLVER_CALL,
                unit="ms",
            ),
        ),
    }
    values.update(updates)
    return CalibrationEvidence(**values)


def test_selects_first_fixture_proven_mode_in_approved_order() -> None:
    constrained = ConstrainedWhy3findFakeMode().registration()
    harness = HarnessDrivenWhy3FakeMode().registration()
    registry = _selection_registry(constrained, harness)

    first = registry.select(
        tool=Tool.CREUSOT,
        adapter_id="scbench.fake",
        adapter_version="1.0",
        approved_modes=(_configured(harness), _configured(constrained)),
    )
    second = registry.select(
        tool=Tool.CREUSOT,
        adapter_id="scbench.fake",
        adapter_version="1.0",
        approved_modes=(_configured(constrained), _configured(harness)),
    )

    assert first.selected == harness
    assert second.selected == constrained


def test_prestart_records_selected_mode_and_fixture_in_assigned_settings() -> None:
    context = _prestart_context()

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context, required_checks=("controlled-strategy",)
    )

    assert outcome.passed
    selection = context.state["controlled_strategy_selection"]
    assert selection.selected is not None
    assert context.assigned_settings is not None
    assert context.assigned_settings.controlled_strategy_mode == selection.selected.name
    assert (
        context.assigned_settings.controlled_strategy_fixture_hash
        == selection.selected.fixture_hash
    )
    assert context.assigned_settings.verify_hash()


def test_prestart_refuses_when_every_fixture_failed_and_names_each_fixture() -> None:
    context = _prestart_context(failed_fixtures=True)

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context, required_checks=("controlled-strategy",)
    )

    assert not outcome.passed
    reasons = [reason for result in outcome.results for reason in result.reasons]
    fixture_failures = [
        reason for reason in reasons if reason.code == "strategy-capability-fixture-failed"
    ]
    configured = context.configuration.controlled_strategy_modes.value[Tool.CREUSOT]
    assert {failure.details["fixture_hash"] for failure in fixture_failures} == {
        mode.fixture_hash.hex for mode in configured
    }
    assert all("stock command fallback is forbidden" in failure.message for failure in fixture_failures)


def test_missing_modes_invalid_templates_and_fixture_mismatch_fail_closed() -> None:
    constrained = ConstrainedWhy3findFakeMode().registration()
    registry = _selection_registry(constrained)

    missing = registry.select(
        tool=Tool.CREUSOT,
        adapter_id="scbench.fake",
        adapter_version="1.0",
        approved_modes=(),
    )
    command_mismatch = registry.select(
        tool=Tool.CREUSOT,
        adapter_id="scbench.fake",
        adapter_version="1.0",
        approved_modes=(
            _configured(constrained).model_copy(update={"command_template": ["stock-command"]}),
        ),
    )
    fixture_mismatch = registry.select(
        tool=Tool.CREUSOT,
        adapter_id="scbench.fake",
        adapter_version="1.0",
        approved_modes=(
            _configured(constrained).model_copy(
                update={"fixture_hash": HarnessDrivenWhy3FakeMode.fixture_hash}
            ),
        ),
    )

    assert missing.selected is None
    assert missing.rejected[0].code == "no-controlled-strategy-modes"
    assert command_mismatch.rejected[0].code == "strategy-command-template-mismatch"
    assert fixture_mismatch.rejected[0].code == "strategy-fixture-mismatch"
    with pytest.raises(ValidationError, match="unsupported command-template placeholder"):
        RegisteredControlledStrategyMode(
            adapter_id="fake",
            adapter_version="1",
            name="bad",
            command_template=("tool", "--limit={shell}"),
            effective_limit_evidence=EffectiveLimitEvidenceKind.LAUNCH_ARGV,
            fixture_hash=constrained.fixture_hash,
            fixture_passed=True,
        )


def test_calibration_scaled_limit_is_accepted_out_of_box_and_flagged_controlled(
    tmp_path: Path,
) -> None:
    run = _calibrated_run(tmp_path)
    calibration = _calibration(run)

    out_of_box = evaluate_solver_attempt_limits(
        run, ExperimentalCondition.OUT_OF_THE_BOX, calibration=calibration
    )
    controlled = evaluate_solver_attempt_limits(
        run, ExperimentalCondition.CONTROLLED, calibration=calibration
    )

    assert out_of_box.valid
    assert out_of_box.calibration_file_hashes == (calibration.calibration_file_hash,)
    assert controlled.exclusion_flags == (ExclusionFlagReason.INVALID_SETTINGS,)
    assert {finding.code for finding in controlled.findings} == {
        "unapproved-controlled-scaling"
    }
    assert all(finding.declared_limit is not None for finding in controlled.findings)
    assert all(finding.effective_limit is not None for finding in controlled.findings)


def test_rounding_boundaries_are_decimal_and_policy_driven(tmp_path: Path) -> None:
    run = _calibrated_run(tmp_path)
    declared = _first_attempt(run).declared_limits[0]
    base_reference = {
        "solver": "fake-solver",
        "value": Decimal("1000"),
        "measure": LimitMeasure.WALL_CLOCK,
        "scope": LimitScope.SOLVER_CALL,
        "unit": "ms",
        "rounding_quantum": Decimal("10"),
    }
    half_up = _calibration(
        run,
        velocity=Decimal("1.005"),
        reference_limits=(
            CalibrationReferenceLimit(**base_reference, rounding=CalibrationRounding.HALF_UP),
        ),
    )
    floor = half_up.model_copy(
        update={
            "reference_limits": (
                CalibrationReferenceLimit(**base_reference, rounding=CalibrationRounding.FLOOR),
            )
        }
    )

    assert derive_effective_limit(declared, half_up, "fake-solver") == Decimal("1010")
    assert derive_effective_limit(declared, floor, "fake-solver") == Decimal("1000")


def test_missing_calibration_and_unsupported_limit_kind_are_incomplete(
    tmp_path: Path,
) -> None:
    run = _calibrated_run(tmp_path)
    missing = evaluate_solver_attempt_limits(run, ExperimentalCondition.OUT_OF_THE_BOX)
    unsupported_calibration = _calibration(
        run,
        reference_limits=(
            CalibrationReferenceLimit(
                solver="fake-solver",
                value=Decimal("1000"),
                measure=LimitMeasure.CPU_TIME,
                scope=LimitScope.SOLVER_CALL,
                unit="ms",
            ),
        ),
    )
    unsupported = evaluate_solver_attempt_limits(
        run,
        ExperimentalCondition.OUT_OF_THE_BOX,
        calibration=unsupported_calibration,
    )

    assert {finding.code for finding in missing.findings} == {
        "missing-calibration-evidence"
    }
    assert ExclusionFlagReason.INCOMPLETE_ENVIRONMENT in missing.exclusion_flags
    assert {finding.code for finding in unsupported.findings} == {
        "unsupported-limit-kind"
    }
    assert ExclusionFlagReason.INCOMPLETE_ENVIRONMENT in unsupported.exclusion_flags
