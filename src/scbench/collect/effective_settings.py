"""Post-run verification of effective proof settings and Solver launches."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from scbench.adapters.evidence import NormalizedRun
from scbench.core import ExclusionFlagReason, ExperimentalCondition, StrictModel
from scbench.strategy.limits import CalibrationEvidence, LimitEvaluation, evaluate_solver_attempt_limits, solver_attempts


class EffectiveSettingFinding(StrictModel):
    code: str = Field(min_length=1)
    category: Literal["invalid-settings", "incomplete-environment"]
    setting: str = Field(min_length=1)
    assigned_value: str | None = None
    effective_value: str | None = None
    detail: str = Field(min_length=1)


class LaunchVerification(StrictModel):
    executable_path: str
    executable_hash: str
    runtime_closure_hash: str | None = None
    launch_shim_path: str | None = None
    launch_shim_hash: str | None = None
    matched_solver: str | None = None
    valid: bool


class EffectiveSettingsVerification(StrictModel):
    findings: tuple[EffectiveSettingFinding, ...]
    limit_evaluation: LimitEvaluation
    launches: tuple[LaunchVerification, ...]
    effective_parallelism: int
    exclusion_flags: tuple[ExclusionFlagReason, ...]


def _explicit(value: Any) -> str | None:
    if value is None or getattr(value, "state", None) != "value":
        return None
    inner = value.value
    if hasattr(inner, "model_dump"):
        return str(inner.model_dump(mode="json"))
    return str(inner)


def _expected_settings(assigned: Any) -> dict[str, str]:
    settings = assigned.prover_settings
    values: dict[str, str] = {
        "solver-list": ",".join(settings.solvers),
    }
    for name, value in (
        ("per-goal-time-limit", settings.per_goal_time_limit),
        ("proof-strategy", settings.proof_strategy),
        ("goal-splitting", settings.goal_splitting),
        ("parallelism", settings.parallelism),
    ):
        rendered = _explicit(value)
        if rendered is not None:
            values[name] = rendered
    values.update({f"switch:{key}": str(value) for key, value in settings.proof_affecting_switch_values.items()})
    return values


def verify_effective_settings(
    run: NormalizedRun,
    assigned: Any,
    condition: ExperimentalCondition,
    *,
    defaults: Any | None = None,
    calibration: CalibrationEvidence | None = None,
    approved_controlled_calibration_hashes: tuple[Any, ...] = (),
) -> EffectiveSettingsVerification:
    findings: list[EffectiveSettingFinding] = []
    attempts = solver_attempts(run)
    called = {attempt.solver.name for attempt in attempts}
    allowed = set(assigned.prover_settings.solvers)
    for solver in sorted(called - allowed):
        findings.append(EffectiveSettingFinding(
            code="unexpected-solver",
            category="invalid-settings",
            setting="solver-list",
            assigned_value=",".join(sorted(allowed)),
            effective_value=solver,
            detail=f"Raw evidence shows a call to undeclared Solver {solver}",
        ))
    if not run.process_telemetry.complete:
        findings.append(EffectiveSettingFinding(
            code="solver-calls-undetermined",
            category="incomplete-environment",
            setting="solver-list",
            assigned_value=",".join(sorted(allowed)),
            detail="process telemetry is incomplete",
        ))

    expected = _expected_settings(assigned)
    if condition == ExperimentalCondition.OUT_OF_THE_BOX and defaults is not None:
        expected = _expected_settings(type("Defaults", (), {"prover_settings": defaults.settings})())
    observed = {item.name: item for item in run.effective_settings.settings}
    limit_setting_names = {"per-goal-time-limit", "per-goal-time-limit-ms"}
    for name, item in observed.items():
        # Effective per-call limits, including approved calibration scaling, are
        # compared structurally below. A raw string comparison here would mark
        # a valid out-of-the-box calibrated limit as an Assigned_Settings drift.
        if name in limit_setting_names:
            continue
        if item.effective_value.state != "value":
            findings.append(EffectiveSettingFinding(
                code="effective-setting-undetermined",
                category="incomplete-environment",
                setting=name,
                assigned_value=item.assigned_value,
                detail=item.effective_value.detail or item.effective_value.reason_code or "missing evidence",
            ))
            continue
        effective = item.effective_value.value
        declared = expected.get(name, item.assigned_value)
        if effective != declared:
            findings.append(EffectiveSettingFinding(
                code="effective-setting-difference",
                category="invalid-settings",
                setting=name,
                assigned_value=declared,
                effective_value=effective,
                detail=f"effective {name} differs from its assigned value",
            ))

    for name, declared in expected.items():
        if name in {"solver-list", "per-goal-time-limit"} or name in observed:
            continue
        findings.append(EffectiveSettingFinding(
            code="effective-setting-undetermined",
            category="incomplete-environment",
            setting=name,
            assigned_value=declared,
            detail="Raw evidence does not show the effective setting",
        ))

    assigned_parallelism = assigned.prover_settings.parallelism
    if assigned_parallelism.state == "value" and run.process_telemetry.maximum_parallel_processes > assigned_parallelism.value:
        findings.append(EffectiveSettingFinding(
            code="effective-parallelism-exceeded",
            category="invalid-settings",
            setting="parallelism",
            assigned_value=str(assigned_parallelism.value),
            effective_value=str(run.process_telemetry.maximum_parallel_processes),
            detail="maximum concurrent Solver processes exceeded Assigned_Settings",
        ))

    launches: list[LaunchVerification] = []
    solvers = {solver.executable_path: solver for solver in run.resolved_solvers}
    for launch in run.process_telemetry.launches:
        solver = solvers.get(launch.executable_path)
        closure_hash = getattr(launch, "runtime_closure_hash", None)
        shim_path = getattr(launch, "launch_shim_path", None)
        shim_hash = getattr(launch, "launch_shim_hash", None)
        valid = solver is not None and solver.executable_hash == launch.executable_hash
        if solver is not None and closure_hash is not None:
            valid = valid and solver.runtime_closure.closure_hash == closure_hash
        if solver is None:
            findings.append(EffectiveSettingFinding(
                code="unexpected-executable",
                category="invalid-settings",
                setting="solver-executable",
                effective_value=launch.executable_path,
                detail="traced Solver launch did not match a checked executable path",
            ))
        elif launch.executable_hash != solver.executable_hash or (
            closure_hash is not None and closure_hash != solver.runtime_closure.closure_hash
        ):
            findings.append(EffectiveSettingFinding(
                code="solver-identity-difference",
                category="invalid-settings",
                setting=f"solver-identity:{solver.name}",
                assigned_value=f"{solver.executable_hash.hex}/{solver.runtime_closure.closure_hash.hex}",
                effective_value=f"{launch.executable_hash.hex}/{getattr(closure_hash, 'hex', None)}",
                detail="traced executable or runtime closure differs from pre-start identity",
            ))
        elif closure_hash is None:
            findings.append(EffectiveSettingFinding(
                code="runtime-closure-undetermined",
                category="incomplete-environment",
                setting=f"solver-closure:{solver.name}",
                detail="traced launch lacks runtime-closure evidence",
            ))
        launches.append(LaunchVerification(
            executable_path=launch.executable_path,
            executable_hash=launch.executable_hash.hex,
            runtime_closure_hash=getattr(closure_hash, "hex", None),
            launch_shim_path=shim_path,
            launch_shim_hash=getattr(shim_hash, "hex", None),
            matched_solver=solver.name if solver is not None else None,
            valid=valid,
        ))

    limits = evaluate_solver_attempt_limits(
        run,
        condition,
        calibration=calibration,
        approved_controlled_calibration_hashes=approved_controlled_calibration_hashes,
    )
    flags = set(limits.exclusion_flags)
    if any(item.category == "invalid-settings" for item in findings):
        flags.add(ExclusionFlagReason.INVALID_SETTINGS)
    if any(item.category == "incomplete-environment" for item in findings):
        flags.add(ExclusionFlagReason.INCOMPLETE_ENVIRONMENT)
    return EffectiveSettingsVerification(
        findings=tuple(findings),
        limit_evaluation=limits,
        launches=tuple(launches),
        effective_parallelism=run.process_telemetry.maximum_parallel_processes,
        exclusion_flags=tuple(sorted(flags, key=str)),
    )
