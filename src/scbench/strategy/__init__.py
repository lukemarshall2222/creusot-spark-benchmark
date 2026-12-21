"""Controlled strategy selection and effective-limit evaluation."""

from scbench.strategy.limits import (
    CalibrationEvidence,
    CalibrationReferenceLimit,
    CalibrationRounding,
    LimitEvaluation,
    LimitFinding,
    derive_effective_limit,
    evaluate_solver_attempt_limits,
    solver_attempts,
)
from scbench.strategy.modes import (
    ControlledStrategySelection,
    EffectiveLimitEvidenceKind,
    ModeRejection,
    RegisteredControlledStrategyMode,
    StrategyModeRegistry,
    assign_selected_mode,
    controlled_strategy_failures,
    register_controlled_strategy_check,
)

__all__ = [
    "CalibrationEvidence",
    "CalibrationReferenceLimit",
    "CalibrationRounding",
    "ControlledStrategySelection",
    "EffectiveLimitEvidenceKind",
    "LimitEvaluation",
    "LimitFinding",
    "ModeRejection",
    "RegisteredControlledStrategyMode",
    "StrategyModeRegistry",
    "assign_selected_mode",
    "controlled_strategy_failures",
    "derive_effective_limit",
    "evaluate_solver_attempt_limits",
    "register_controlled_strategy_check",
    "solver_attempts",
]
