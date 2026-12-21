"""Solver-input linkage, SMT-LIB metrics, and cross-Tool pairing."""

from __future__ import annotations

import hashlib
from pathlib import Path

from pydantic import Field

from scbench.adapters.evidence import NormalizedRun, SolverAttempt, SolverAttemptNode
from scbench.core import StrictModel, Unavailable, VersionedRuleRef
from scbench.collect.attempts import AttemptCollection
from scbench.collect.goals import GoalCollection
from scbench.collect.smtlib import SmtLibParseError, count_heads, head, parse_smtlib2
from scbench.strategy.limits import solver_attempts


class EncodingCountingRules(StrictModel):
    language: str = Field(min_length=1)
    rule: VersionedRuleRef
    assertion_commands: frozenset[str] = frozenset({"assert"})
    quantifier_heads: frozenset[str] = frozenset({"forall", "exists"})
    declaration_commands: frozenset[str] = frozenset({
        "declare-const", "declare-fun", "declare-sort", "declare-datatype",
        "define-const", "define-fun", "define-fun-rec", "define-sort",
    })


class SolverInputMetric(StrictModel):
    input_id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    attempt_node_id: str = Field(min_length=1)
    root_goal_id: str = Field(min_length=1)
    solver_name: str = Field(min_length=1)
    solver_version: str = Field(min_length=1)
    solver_binary_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    language: str = Field(min_length=1)
    byte_size: Unavailable[int]
    assertion_count: Unavailable[int]
    quantified_formula_count: Unavailable[int]
    declared_symbol_count: Unavailable[int]
    counting_rules_version: str | None = None
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    artifact_path: str | None = None


class MissingSolverInput(StrictModel):
    attempt_id: str
    attempt_node_id: str
    root_goal_id: str
    solver_name: str
    reason: str


class EncodingCollection(StrictModel):
    inputs: tuple[SolverInputMetric, ...]
    missing_inputs: tuple[MissingSolverInput, ...]
    root_goals_without_attempts: int = Field(ge=0)


def _unavailable(reason: str, detail: str | None = None) -> Unavailable[int]:
    return Unavailable.unavailable(reason, detail)


def _structural_counts(content: bytes, rules: EncodingCountingRules) -> tuple[Unavailable[int], Unavailable[int], Unavailable[int]]:
    normalized_language = rules.language.lower().replace("_", "-").replace(" ", "-")
    if normalized_language not in {"smt-lib-2", "smtlib-2", "smt-lib2", "smtlib2"}:
        missing = _unavailable("unsupported-solver-input-language", rules.language)
        return missing, missing, missing
    try:
        script = content.decode("utf-8")
        expressions = parse_smtlib2(script)
    except (UnicodeDecodeError, SmtLibParseError) as error:
        missing = _unavailable("nonconforming-solver-input", str(error))
        return missing, missing, missing
    assertions = sum(1 for expression in expressions if head(expression) in rules.assertion_commands)
    quantifiers = count_heads(expressions, rules.quantifier_heads)
    declarations = sum(1 for expression in expressions if head(expression) in rules.declaration_commands)
    return (
        Unavailable.with_value(assertions),
        Unavailable.with_value(quantifiers),
        Unavailable.with_value(declarations),
    )


def collect_encoding_metrics(
    run: NormalizedRun,
    goals: GoalCollection,
    attempts: AttemptCollection,
    *,
    rules_by_language: dict[str, EncodingCountingRules],
) -> EncodingCollection:
    records_by_attempt = {record.attempt_id: record for record in attempts.attempts}
    metrics: list[SolverInputMetric] = []
    missing: list[MissingSolverInput] = []
    for attempt in solver_attempts(run):
        record = records_by_attempt[attempt.attempt_id]
        reference_state = attempt.solver_input
        if reference_state.state != "value":
            reason = reference_state.reason_code or "missing-solver-input"
            missing.append(MissingSolverInput(
                attempt_id=attempt.attempt_id,
                attempt_node_id=record.attempt_node_id,
                root_goal_id=record.root_goal_id,
                solver_name=attempt.solver.name,
                reason=reason,
            ))
            metric_missing = _unavailable("missing-solver-input", reference_state.detail)
            metrics.append(SolverInputMetric(
                input_id=f"input:{attempt.attempt_id}",
                attempt_id=attempt.attempt_id,
                attempt_node_id=record.attempt_node_id,
                root_goal_id=record.root_goal_id,
                solver_name=attempt.solver.name,
                solver_version=attempt.solver.reported_version,
                solver_binary_hash=attempt.solver.executable_hash.hex,
                language="unknown",
                byte_size=metric_missing,
                assertion_count=metric_missing,
                quantified_formula_count=metric_missing,
                declared_symbol_count=metric_missing,
            ))
            continue
        reference = reference_state.value
        assert reference is not None
        path = reference.artifact.artifact_path
        content: bytes | None = None
        read_error: str | None = None
        if path is None:
            read_error = "Solver_Input evidence has no artifact path"
        else:
            try:
                content = Path(path).read_bytes()
            except OSError as error:
                read_error = str(error)
        rules = rules_by_language.get(reference.language)
        if content is None:
            size = _unavailable("unreadable-solver-input", read_error)
            structural = (size, size, size)
            artifact_hash = reference.content_hash.hex
        else:
            size = Unavailable.with_value(len(content))
            actual_hash = hashlib.sha256(content).hexdigest()
            artifact_hash = actual_hash
            if actual_hash != reference.content_hash.hex:
                structural_missing = _unavailable(
                    "solver-input-hash-mismatch",
                    f"expected {reference.content_hash.hex}, got {actual_hash}",
                )
                structural = (structural_missing, structural_missing, structural_missing)
            elif rules is None:
                structural_missing = _unavailable(
                    "unsupported-solver-input-language", reference.language
                )
                structural = (structural_missing, structural_missing, structural_missing)
            else:
                structural = _structural_counts(content, rules)
        metrics.append(SolverInputMetric(
            input_id=f"input:{attempt.attempt_id}",
            attempt_id=attempt.attempt_id,
            attempt_node_id=record.attempt_node_id,
            root_goal_id=record.root_goal_id,
            solver_name=attempt.solver.name,
            solver_version=attempt.solver.reported_version,
            solver_binary_hash=attempt.solver.executable_hash.hex,
            language=reference.language,
            byte_size=size,
            assertion_count=structural[0],
            quantified_formula_count=structural[1],
            declared_symbol_count=structural[2],
            counting_rules_version=rules.rule.version if rules is not None else None,
            artifact_hash=artifact_hash,
            artifact_path=path,
        ))
    attempted_roots = {record.root_goal_id for record in attempts.attempts}
    return EncodingCollection(
        inputs=tuple(metrics),
        missing_inputs=tuple(missing),
        root_goals_without_attempts=sum(1 for root in goals.roots if root.goal_id not in attempted_roots),
    )


class EncodingPairing(StrictModel):
    paired: bool
    differences: tuple[str, ...]


def pairing_predicate(left: SolverInputMetric, right: SolverInputMetric, *, structural: bool = True) -> EncodingPairing:
    fields = ("solver_name", "solver_version", "solver_binary_hash", "language")
    differences = [name for name in fields if getattr(left, name) != getattr(right, name)]
    if structural and left.counting_rules_version != right.counting_rules_version:
        differences.append("counting_rules_version")
    return EncodingPairing(paired=not differences, differences=tuple(differences))
