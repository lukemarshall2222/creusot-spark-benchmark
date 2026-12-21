"""Declared and effective Solver limit evaluation with calibration evidence."""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from scbench.adapters.evidence import (
    AttemptTreeNode,
    DeclaredLimit,
    EffectiveLimit,
    LimitMeasure,
    LimitScope,
    NormalizedRun,
    SolverAttempt,
    SolverAttemptNode,
)
from scbench.core import ExclusionFlagReason, ExperimentalCondition, Hash, StrictModel


class CalibrationRounding(StrEnum):
    FLOOR = "floor"
    CEILING = "ceiling"
    HALF_UP = "half-up"


class CalibrationReferenceLimit(StrictModel):
    solver: str | None = None
    value: Decimal = Field(ge=0)
    measure: LimitMeasure
    scope: LimitScope
    unit: str = Field(min_length=1)
    rounding_quantum: Decimal = Decimal("1")
    rounding: CalibrationRounding = CalibrationRounding.HALF_UP

    @field_validator("rounding_quantum")
    @classmethod
    def positive_quantum(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("calibration rounding quantum must be positive")
        return value


class CalibrationEvidence(StrictModel):
    """Archived calibration file and values used to derive effective limits."""

    calibration_file_hash: Hash
    velocity: Decimal = Field(gt=0)
    reference_limits: tuple[CalibrationReferenceLimit, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_references(self) -> Self:
        keys = [
            (item.solver, item.measure, item.scope, item.unit)
            for item in self.reference_limits
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("calibration reference limits must be unique by Solver and limit kind")
        return self


class LimitFinding(StrictModel):
    """Evidence for one invalid or undetermined effective setting."""

    code: str = Field(min_length=1)
    category: Literal["invalid-settings", "incomplete-environment"]
    attempt_id: str = Field(min_length=1)
    solver: str = Field(min_length=1)
    declared_limit: DeclaredLimit | None = None
    effective_limit: EffectiveLimit | None = None
    expected_effective_value: Decimal | None = None
    detail: str = Field(min_length=1)


class LimitEvaluation(StrictModel):
    condition: ExperimentalCondition
    findings: tuple[LimitFinding, ...]
    calibration_file_hashes: tuple[Hash, ...]
    exclusion_flags: tuple[ExclusionFlagReason, ...]

    @property
    def valid(self) -> bool:
        return not self.findings


def _round_scaled(value: Decimal, quantum: Decimal, rounding: CalibrationRounding) -> Decimal:
    rounding_mode = {
        CalibrationRounding.FLOOR: ROUND_FLOOR,
        CalibrationRounding.CEILING: ROUND_CEILING,
        CalibrationRounding.HALF_UP: ROUND_HALF_UP,
    }[rounding]
    units = (value / quantum).to_integral_value(rounding=rounding_mode)
    return units * quantum


def derive_effective_limit(
    declared: DeclaredLimit,
    calibration: CalibrationEvidence,
    solver: str,
) -> Decimal:
    """Derive the calibrated effective value for one declared default.

    A Solver-specific reference takes precedence over a wildcard reference. The
    declared limit must match the recorded reference value, measure, scope, and
    unit, so calibration cannot silently replace a different configured default.
    """

    matches = [
        item
        for item in calibration.reference_limits
        if item.solver in {None, solver}
        and item.measure == declared.measure
        and item.scope == declared.scope
        and item.unit == declared.unit
    ]
    specific = [item for item in matches if item.solver == solver]
    if specific:
        matches = specific
    if len(matches) != 1:
        raise ValueError(
            f"no unique calibration reference for {solver} {declared.measure.value}/"
            f"{declared.scope.value}/{declared.unit}"
        )
    reference = matches[0]
    if reference.value != declared.value:
        raise ValueError(
            f"declared value {declared.value} differs from calibration reference {reference.value}"
        )
    return _round_scaled(
        reference.value * calibration.velocity,
        reference.rounding_quantum,
        reference.rounding,
    )


def _attempts(nodes: tuple[AttemptTreeNode, ...]) -> list[SolverAttempt]:
    values: list[SolverAttempt] = []
    for node in nodes:
        if isinstance(node, SolverAttemptNode):
            values.append(node.attempt)
        else:
            values.extend(_attempts(node.children))
    return values


def solver_attempts(run: NormalizedRun) -> tuple[SolverAttempt, ...]:
    values: list[SolverAttempt] = []
    for goal in run.root_goals:
        values.extend(_attempts(goal.attempt_tree))
    return tuple(values)


def _key(limit: DeclaredLimit | EffectiveLimit) -> tuple[LimitMeasure, LimitScope, str]:
    return (limit.measure, limit.scope, limit.unit)


def _finding(
    *,
    code: str,
    category: Literal["invalid-settings", "incomplete-environment"],
    attempt: SolverAttempt,
    detail: str,
    declared: DeclaredLimit | None = None,
    effective: EffectiveLimit | None = None,
    expected: Decimal | None = None,
) -> LimitFinding:
    return LimitFinding(
        code=code,
        category=category,
        attempt_id=attempt.attempt_id,
        solver=attempt.solver.name,
        declared_limit=declared,
        effective_limit=effective,
        expected_effective_value=expected,
        detail=detail,
    )


def evaluate_solver_attempt_limits(
    run: NormalizedRun,
    condition: ExperimentalCondition,
    *,
    calibration: CalibrationEvidence | None = None,
    approved_controlled_calibration_hashes: tuple[Hash, ...] = (),
) -> LimitEvaluation:
    """Compare every declared limit with launch evidence for its effective limit."""

    findings: list[LimitFinding] = []
    recorded_hashes: dict[str, Hash] = {}
    for attempt in solver_attempts(run):
        calibration_state = attempt.calibration_data_hash.value
        attempt_hash: Hash | None = None
        if calibration_state.state == "value":
            attempt_hash = calibration_state.value
            assert attempt_hash is not None
            recorded_hashes[attempt_hash.hex] = attempt_hash
        elif calibration_state.state == "unavailable":
            findings.append(
                _finding(
                    code="missing-calibration-hash",
                    category="incomplete-environment",
                    attempt=attempt,
                    detail="Solver attempt does not show whether calibration changed its limits",
                )
            )

        declared_by_key: dict[tuple[LimitMeasure, LimitScope, str], DeclaredLimit] = {}
        duplicate_declared: set[tuple[LimitMeasure, LimitScope, str]] = set()
        for declared in attempt.declared_limits:
            key = _key(declared)
            if key in declared_by_key:
                duplicate_declared.add(key)
            declared_by_key[key] = declared
        effective_by_key: dict[tuple[LimitMeasure, LimitScope, str], EffectiveLimit] = {}
        duplicate_effective: set[tuple[LimitMeasure, LimitScope, str]] = set()
        for effective in attempt.effective_limits:
            key = _key(effective)
            if key in effective_by_key:
                duplicate_effective.add(key)
            effective_by_key[key] = effective
        for key in sorted(duplicate_declared | duplicate_effective, key=str):
            findings.append(
                _finding(
                    code="ambiguous-limit-evidence",
                    category="incomplete-environment",
                    attempt=attempt,
                    detail=f"multiple limits use the same measure, scope, and unit: {key}",
                    declared=declared_by_key.get(key),
                    effective=effective_by_key.get(key),
                )
            )

        for key, declared in declared_by_key.items():
            effective = effective_by_key.get(key)
            if effective is None:
                findings.append(
                    _finding(
                        code="missing-effective-limit",
                        category="incomplete-environment",
                        attempt=attempt,
                        declared=declared,
                        detail="Raw evidence does not show the effective limit passed to the Solver",
                    )
                )
                continue

            expected = declared.value
            if condition == ExperimentalCondition.CONTROLLED:
                if attempt_hash is not None:
                    approved = attempt_hash in approved_controlled_calibration_hashes
                    if not approved:
                        findings.append(
                            _finding(
                                code="unapproved-controlled-scaling",
                                category="invalid-settings",
                                attempt=attempt,
                                declared=declared,
                                effective=effective,
                                expected=declared.value,
                                detail=(
                                    f"Controlled Solver {attempt.solver.name} used unapproved calibration "
                                    f"{attempt_hash.hex}"
                                ),
                            )
                        )
                        continue
                    if calibration is None or calibration.calibration_file_hash != attempt_hash:
                        findings.append(
                            _finding(
                                code="missing-calibration-evidence",
                                category="incomplete-environment",
                                attempt=attempt,
                                declared=declared,
                                effective=effective,
                                detail="Approved calibration hash has no matching velocity/reference evidence",
                            )
                        )
                        continue
                    try:
                        expected = derive_effective_limit(declared, calibration, attempt.solver.name)
                    except ValueError as error:
                        findings.append(
                            _finding(
                                code="unsupported-limit-kind",
                                category="incomplete-environment",
                                attempt=attempt,
                                declared=declared,
                                effective=effective,
                                detail=str(error),
                            )
                        )
                        continue
            elif attempt_hash is not None:
                if calibration is None:
                    findings.append(
                        _finding(
                            code="missing-calibration-evidence",
                            category="incomplete-environment",
                            attempt=attempt,
                            declared=declared,
                            effective=effective,
                            detail="Calibration hash is recorded but velocity/reference evidence is missing",
                        )
                    )
                    continue
                if calibration.calibration_file_hash != attempt_hash:
                    findings.append(
                        _finding(
                            code="calibration-hash-mismatch",
                            category="incomplete-environment",
                            attempt=attempt,
                            declared=declared,
                            effective=effective,
                            detail=(
                                f"attempt calibration hash {attempt_hash.hex} differs from recorded file "
                                f"hash {calibration.calibration_file_hash.hex}"
                            ),
                        )
                    )
                    continue
                try:
                    expected = derive_effective_limit(declared, calibration, attempt.solver.name)
                except ValueError as error:
                    findings.append(
                        _finding(
                            code="unsupported-limit-kind",
                            category="incomplete-environment",
                            attempt=attempt,
                            declared=declared,
                            effective=effective,
                            detail=str(error),
                        )
                    )
                    continue

            if effective.value != expected:
                findings.append(
                    _finding(
                        code="effective-limit-difference",
                        category="invalid-settings",
                        attempt=attempt,
                        declared=declared,
                        effective=effective,
                        expected=expected,
                        detail=(
                            f"Solver {attempt.solver.name} effective limit {effective.value} differs "
                            f"from expected {expected}"
                        ),
                    )
                )

        for key, effective in effective_by_key.items():
            if key not in declared_by_key:
                findings.append(
                    _finding(
                        code="undeclared-effective-limit",
                        category="invalid-settings",
                        attempt=attempt,
                        effective=effective,
                        detail="Solver call used a limit kind for which no limit was declared",
                    )
                )

    flags: list[ExclusionFlagReason] = []
    if any(item.category == "invalid-settings" for item in findings):
        flags.append(ExclusionFlagReason.INVALID_SETTINGS)
    if any(item.category == "incomplete-environment" for item in findings):
        flags.append(ExclusionFlagReason.INCOMPLETE_ENVIRONMENT)
    return LimitEvaluation(
        condition=condition,
        findings=tuple(findings),
        calibration_file_hashes=tuple(recorded_hashes[key] for key in sorted(recorded_hashes)),
        exclusion_flags=tuple(flags),
    )
