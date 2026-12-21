"""Evidence collectors and normalizers."""

from scbench.collect.attempts import (
    AttemptCollection,
    GoalAttribution,
    SolverAttemptRecord,
    collect_attempts,
)
from scbench.collect.counts import GoalCounts, SplittingApplied, collect_counts
from scbench.collect.effective_settings import (
    EffectiveSettingsVerification,
    verify_effective_settings,
)
from scbench.collect.encoding import (
    EncodingCollection,
    EncodingCountingRules,
    EncodingPairing,
    SolverInputMetric,
    collect_encoding_metrics,
    pairing_predicate,
)
from scbench.collect.goal_identity import (
    AttemptNodeKey,
    DeterminismDiagnostic,
    RootGoalKey,
    attempt_node_id,
    diagnose_root_set,
    normalize_repo_path,
    normalize_root_formula,
    root_fingerprint,
    root_goal_id,
)
from scbench.collect.goals import (
    CheckRecord,
    CollectionFailure,
    GoalCollection,
    RootGoalRecord,
    collect_goals,
)
from scbench.collect.outcome import classify_task_outcome
from scbench.collect.pipeline import CollectionBundle, collect_run, detail_rows
from scbench.collect.smtlib import Atom, SExpression, SmtLibParseError, parse_smtlib2
from scbench.collect.timing import (
    TimeMeasurement,
    TimingCollection,
    TimingComparability,
    collect_timings,
    timing_comparability,
)

__all__ = [
    "Atom", "AttemptCollection", "AttemptNodeKey", "CheckRecord", "CollectionBundle",
    "CollectionFailure", "DeterminismDiagnostic", "EffectiveSettingsVerification",
    "EncodingCollection", "EncodingCountingRules", "EncodingPairing", "GoalAttribution",
    "GoalCollection", "GoalCounts", "RootGoalKey", "RootGoalRecord", "SExpression",
    "SmtLibParseError", "SolverAttemptRecord", "SolverInputMetric", "SplittingApplied",
    "TimeMeasurement", "TimingCollection", "TimingComparability", "attempt_node_id",
    "classify_task_outcome", "collect_attempts", "collect_counts", "collect_encoding_metrics",
    "collect_goals", "collect_run", "collect_timings", "detail_rows", "diagnose_root_set",
    "normalize_repo_path", "normalize_root_formula", "pairing_predicate", "parse_smtlib2",
    "root_fingerprint", "root_goal_id", "timing_comparability", "verify_effective_settings",
]
