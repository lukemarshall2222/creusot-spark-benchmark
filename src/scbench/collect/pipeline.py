"""Ordered collector execution and deterministic detail-table projection."""

from __future__ import annotations

import json
from typing import Any

from scbench.adapters.evidence import NormalizedRun, PostSplitSubgoal, SolverAttemptNode, TransformationNode
from scbench.config.models import RuleConfiguration
from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    PropertyLevel,
    StrictModel,
    TaskOutcome,
    Unavailable,
    VersionedRuleRef,
    canonical_payload_bytes,
)
from scbench.collect.attempts import AttemptCollection, collect_attempts
from scbench.collect.counts import GoalCounts, collect_counts
from scbench.collect.effective_settings import EffectiveSettingsVerification, verify_effective_settings
from scbench.collect.encoding import EncodingCollection, EncodingCountingRules, collect_encoding_metrics
from scbench.collect.goal_identity import iter_attempt_node_keys
from scbench.collect.goals import GoalCollection, collect_goals
from scbench.collect.outcome import classify_task_outcome
from scbench.collect.timing import TimingCollection, collect_timings
from scbench.strategy.limits import solver_attempts
from scbench.sweep.unique import UniqueSolverCounts, derive_unique_solver_counts


class CollectionBundle(StrictModel):
    goals: GoalCollection
    task_outcome: Unavailable[TaskOutcome]
    counts: GoalCounts
    attempts: AttemptCollection
    unique_solver_counts: UniqueSolverCounts
    timings: TimingCollection
    effective_settings: EffectiveSettingsVerification
    encodings: EncodingCollection
    mapping_versions: dict[str, VersionedRuleRef]

    @property
    def collection_failed(self) -> bool:
        return self.goals.collection_failed


def _rule(values: dict[str, VersionedRuleRef], run: NormalizedRun, fallback: VersionedRuleRef) -> VersionedRuleRef:
    return values.get(f"{run.tool.value}:{run.tool_version}", values.get(run.tool_version, fallback))


def collect_run(
    run: NormalizedRun,
    *,
    rules: RuleConfiguration,
    assigned_settings: Any,
    condition: ExperimentalCondition,
    property_level: PropertyLevel,
    is_solver_sweep: bool,
    out_of_box_defaults: Any | None = None,
) -> CollectionBundle:
    outcome_fallback = run.root_goals[0].outcome.producer if run.root_goals else run.task_outcome.producer
    outcome_rule = _rule(rules.goal_outcome_mappings, run, outcome_fallback)
    category_fallback = run.root_goals[0].category.producer if run.root_goals else run.producer
    category_rule = _rule(rules.goal_category_mappings, run, category_fallback)
    goals = collect_goals(run, outcome_mapping=outcome_rule)
    attempts = collect_attempts(run, goals, is_solver_sweep=is_solver_sweep)
    unique_solver_counts = derive_unique_solver_counts(
        run,
        tuple(assigned_settings.prover_settings.solvers),
        is_solver_sweep=is_solver_sweep,
    )
    trees = {root.goal_id: root.attempt_tree for root in run.root_goals}
    counts = collect_counts(
        run.tool,
        goals,
        trees,
        category_mapping=category_rule,
        configured_stage=rules.goal_counting_stage,
        aorte_goal_set=rules.aorte_goal_sets.get(run.tool),
        is_aorte_run=property_level == PropertyLevel.AORTE,
    )
    timing = collect_timings(run)
    effective = verify_effective_settings(
        run, assigned_settings, condition, defaults=out_of_box_defaults
    )
    counting_rules: dict[str, EncodingCountingRules] = {}
    for language, rule in rules.encoding_counting_rules.items():
        counting_rules[language] = EncodingCountingRules(language=language, rule=rule)
    encodings = collect_encoding_metrics(run, goals, attempts, rules_by_language=counting_rules)
    return CollectionBundle(
        goals=goals,
        task_outcome=classify_task_outcome(
            run_status=run.run_status.value,
            tool=run.tool,
            goals=goals,
        ),
        counts=counts,
        attempts=attempts,
        unique_solver_counts=unique_solver_counts,
        timings=timing,
        effective_settings=effective,
        encodings=encodings,
        mapping_versions={
            "goal_outcome": outcome_rule,
            "goal_category": category_rule,
            **{
                f"encoding:{language}": rule
                for language, rule in rules.encoding_counting_rules.items()
            },
        },
    )


def _json(value: Any) -> str:
    return canonical_payload_bytes(value).decode("utf-8")


def detail_rows(run_id: str, run: NormalizedRun, bundle: CollectionBundle) -> dict[str, list[dict[str, Any]]]:
    """Project a collected run into the four detail-object schemas."""

    stable_by_adapter = {root.adapter_goal_id: root for root in bundle.goals.roots}
    root_rows: list[dict[str, Any]] = []
    tree_rows: list[dict[str, Any]] = []
    original_attempts = {attempt.attempt_id: attempt for attempt in solver_attempts(run)}
    for root in run.root_goals:
        collected = stable_by_adapter[root.goal_id]
        location = collected.source_location
        root_rows.append({
            "run_id": run_id,
            "goal_id": collected.goal_id,
            "native_id": collected.native_id,
            "source_path": location.repo_path,
            "source_line": location.line,
            "source_column": location.column,
            "enclosing_item": root.enclosing_item,
            "label": collected.frontend_label,
            "category": collected.category.value,
            "outcome": collected.outcome.value.value if collected.outcome.state == "value" else None,
            "cache_origin": root.cache_origin.value,
            "proof_means": _json(root.proof_means),
            "normalized_fingerprint": collected.normalized_root_fingerprint,
            "evidence_json": _json(root.artifact_refs),
        })
        for node, key, node_id, parent_id in iter_attempt_node_keys(collected.goal_id, root.attempt_tree):
            if isinstance(node, TransformationNode):
                transformation = node.name
                fingerprint = None
                outcome = None
                attempt_ids: list[str] = []
            elif isinstance(node, PostSplitSubgoal):
                transformation = None
                fingerprint = node.normalized_fingerprint.hex
                outcome = node.outcome.value.value.value if node.outcome.value.state == "value" else None
                attempt_ids = []
            else:
                transformation = None
                fingerprint = None
                outcome = None
                attempt_ids = [node.attempt.attempt_id]
            tree_rows.append({
                "run_id": run_id,
                "goal_id": collected.goal_id,
                "node_id": node_id,
                "parent_node_id": parent_id,
                "path": json.dumps((*key.ordered_parent_path, key.deterministic_sibling_index), separators=(",", ":")),
                "transformation": transformation,
                "sibling_index": key.deterministic_sibling_index,
                "subgoal_fingerprint": fingerprint,
                "outcome": outcome,
                "solver_attempt_ids_json": json.dumps(attempt_ids, separators=(",", ":")),
                "evidence_json": _json(node.artifact_refs),
            })

    attempt_rows: list[dict[str, Any]] = []
    for record in bundle.attempts.attempts:
        original = original_attempts[record.attempt_id]
        resource = record.resource_count.value if record.resource_count.state == "value" else None
        solver_time = original.cpu_time.milliseconds.value if original.cpu_time.milliseconds.state == "value" else None
        input_hash = (
            original.solver_input.value.content_hash.hex
            if original.solver_input.state == "value" and original.solver_input.value is not None
            else None
        )
        attempt_rows.append({
            "run_id": run_id,
            "attempt_id": record.attempt_id,
            "goal_id": record.root_goal_id,
            "node_id": record.attempt_node_id,
            "solver_name": record.solver,
            "solver_version": record.solver_version,
            "solver_binary_hash": record.solver_binary_hash,
            "raw_result": record.raw_result,
            "result": record.normalized_result.value.value if record.normalized_result.state == "value" else None,
            "solver_time_ms": solver_time,
            "resource_count": resource,
            "solver_input_hash": input_hash,
            "normalization_json": _json({
                "normalized_result": record.normalized_result,
                "time_link": record.time_link,
                "resource_count": record.resource_count,
                "resource_measure": record.resource_measure,
                "sweep_attempt": record.sweep_attempt,
            }),
            "evidence_json": _json(original.artifact_refs),
        })

    input_rows = [{
        "run_id": run_id,
        "input_id": metric.input_id,
        "attempt_id": metric.attempt_id,
        "goal_id": metric.root_goal_id,
        "node_id": metric.attempt_node_id,
        "solver_name": metric.solver_name,
        "solver_version": metric.solver_version,
        "solver_binary_hash": metric.solver_binary_hash,
        "language": metric.language,
        "byte_size": metric.byte_size.value if metric.byte_size.state == "value" else None,
        "assertion_count": metric.assertion_count.value if metric.assertion_count.state == "value" else None,
        "quantified_formula_count": metric.quantified_formula_count.value if metric.quantified_formula_count.state == "value" else None,
        "declared_symbol_count": metric.declared_symbol_count.value if metric.declared_symbol_count.state == "value" else None,
        "counting_rules_version": metric.counting_rules_version,
        "artifact_hash": metric.artifact_hash,
        "measurement_state_json": _json({
            "byte_size": metric.byte_size,
            "assertion_count": metric.assertion_count,
            "quantified_formula_count": metric.quantified_formula_count,
            "declared_symbol_count": metric.declared_symbol_count,
        }),
    } for metric in bundle.encodings.inputs]
    return {
        "root-goals": root_rows,
        "attempt-trees": tree_rows,
        "solver-attempts": attempt_rows,
        "solver-inputs": input_rows,
    }
