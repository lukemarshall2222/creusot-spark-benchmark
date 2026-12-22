from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from scbench.gates.engine import default_gate_registry
from scbench.study import (
    DISABLED_DIMENSIONS,
    DISABLED_GATES,
    SUBSTITUTED_GATES,
    TRACK6_METRICS,
    DecisionLedger,
    DecisionLedgerService,
    DecisionLedgerValidationError,
    DecisionRecord,
    StudyConfigBuilder,
    StudyProfileAdapter,
    approved_decision_records,
    default_study_profile,
    evaluate_decide_gate,
    freeze_decide_artifacts,
    hash_base_specifications,
)

ROOT = Path(__file__).resolve().parents[2]
DECISION_DATE = date(2026, 3, 1)


def profile():
    registry = default_gate_registry()
    requirements = (ROOT / ".kiro/specs/spark-creusot-controlled-benchmark/requirements.md").read_bytes()
    design = (ROOT / ".kiro/specs/spark-creusot-controlled-benchmark/design.md").read_bytes()
    return default_study_profile(
        registry.names,
        base_spec_hashes=hash_base_specifications(requirements, design),
    )


def ledger():
    return DecisionLedgerService().create(approved_decision_records(DECISION_DATE))


def lock(base=None):
    return StudyConfigBuilder().build(
        base or {"schema_version": "experiment-configuration-schema-v1", "configuration_version": "base-harness-v1"},
        profile(),
        ledger(),
    )


def test_profile_disables_exact_behavior_and_substitutes_only_specification_gates() -> None:
    base = default_gate_registry()
    selected = profile()
    adapter = StudyProfileAdapter(selected)
    projection = adapter.gate_projection(base.names)
    projected_registry = adapter.project_gate_registry(base)

    assert selected.disabled_gates == DISABLED_GATES == ("assignment", "training")
    assert selected.disabled_dimensions == DISABLED_DIMENSIONS
    assert projection.substituted_gates == SUBSTITUTED_GATES
    assert set(base.names) - set(projection.enabled_base_gates) == {
        "assignment", "training", "sign-off", "frozen-specification"
    }
    assert set(projected_registry.names) == set(projection.effective_gates)
    assert set(projection.effective_gates) - set(base.names) == {"automated-specification-check"}
    assert selected.track6_metric_projection == TRACK6_METRICS


def test_report_export_and_track6_projections_remove_no_other_fields() -> None:
    adapter = StudyProfileAdapter(profile())
    source = {
        "tool": "GNATprove",
        "condition": "controlled",
        "participant_id": "p1",
        "arm": "expert",
        "effort_proxy": 4,
        "verifier_invocations": 7,
        "repair_elapsed_time": 99,
        "repair_invocation_count": 2,
        "goal_count": 10,
    }
    assert adapter.project_report(source) == adapter.project_export(source) == {
        "tool": "GNATprove", "condition": "controlled", "goal_count": 10
    }
    projected = adapter.project_track6({
        "broken_goals": 2,
        "new_proved_goals": 3,
        "new_not_proved_goals": 4,
        "removed_goals": 1,
        "added_by_class": {"specification": 2},
        "deleted_by_class": {"executable code": 1},
        "specification_hash_changes": {"pre": "a", "post": "b"},
        "elapsed_repair_time": 100,
        "repair_verifier_invocations": 8,
        "failing_flow_checks": 1,
    })
    assert tuple(projected) == TRACK6_METRICS
    assert projected["new_goals"] == 7
    assert "elapsed_repair_time" not in projected
    assert "failing_flow_checks" not in projected


def test_authored_ledger_has_112_distinct_concrete_approved_records() -> None:
    records = approved_decision_records(DECISION_DATE)
    frozen = ledger()

    assert len(records) == len(frozen.records) == 112
    assert [record.question_number for record in frozen.records] == list(range(1, 113))
    assert len({record.content_hash.hex for record in records}) == 112
    assert all(record.status == "approved" and record.decided_at == DECISION_DATE for record in records)
    assert all(record.evidence_sources and record.affected_config_paths for record in records)


def test_ledger_reports_missing_duplicate_bad_evidence_path_and_forbidden_words_together() -> None:
    records = [record.model_dump(mode="python") for record in approved_decision_records(DECISION_DATE)]
    records.pop(1)
    records[0]["question_number"] = 3
    records[0]["decision"] = "TBD"
    records[0]["evidence_sources"] = ("not a reference",)
    records[0]["affected_config_paths"] = ("not a path",)
    result = DecisionLedgerService().validate_complete(records)
    codes = {item.code for item in result.diagnostics}

    assert not result.valid
    assert {
        "missing-question", "duplicate-question", "forbidden-placeholder-word",
        "invalid-evidence-source", "invalid-config-path",
    } <= codes
    with pytest.raises(DecisionLedgerValidationError) as error:
        DecisionLedgerService().create(records)
    assert len(error.value.diagnostics) == len(result.diagnostics)


def test_decision_model_rejects_missing_or_invalid_date() -> None:
    raw = approved_decision_records(DECISION_DATE)[0].model_dump(mode="python")
    raw.pop("decided_at")
    with pytest.raises(ValidationError):
        DecisionRecord.model_validate(raw)
    raw["decided_at"] = "not-a-date"
    with pytest.raises(ValidationError):
        DecisionRecord.model_validate(raw)


def test_config_builder_is_deterministic_nonmutating_and_encodes_required_policy() -> None:
    base = {"configuration_version": "base", "nested": {"values": [3, 2, 1]}}
    original = copy.deepcopy(base)
    builder = StudyConfigBuilder()
    first = builder.build(base, profile(), ledger())
    second = builder.build(copy.deepcopy(base), profile(), ledger())
    payload = json.loads(first.lock_document)
    policy = payload["policy"]

    assert base == original
    assert first == second
    assert builder.validate_approved(first).valid
    assert first.all_fields_approved
    assert policy["experimental_conditions"] == ["controlled", "out-of-the-box"]
    assert policy["property_levels"] == ["AoRTE", "functional correctness"]
    assert policy["solver_policy"]["controlled_candidates"] == ["cvc5", "Z3"]
    assert policy["solver_policy"]["selection_rule"] == "largest-exact-common-compatible-subset"
    assert policy["solver_policy"]["compatibility_state"] == "not-yet-evaluated"
    assert policy["proof_policy"]["automatic_only"] is True
    assert policy["proof_policy"]["external_cache"] == "cold"
    assert sum(policy["mutation_policy"]["counts"].values()) == 18
    assert policy["performance_policy"]["measured_repetitions"] == 30
    assert policy["performance_policy"]["warmups"] == 5
    assert policy["reproduction_policy"] == {
        "available_population_cap": True,
        "eligible_fraction": "0.10",
        "maximum": 100,
        "minimum": 20,
        "rounding": "analysis-plan",
    }
    assert policy["analysis_policy"]["default"] == "descriptive-distributions-and-paired-effect-sizes"


def test_decide_gate_passes_complete_inputs_and_blocks_incomplete_ledger() -> None:
    complete = ledger()
    selected_profile = profile()
    selected_lock = StudyConfigBuilder().build({"configuration_version": "base"}, selected_profile, complete)
    passed = evaluate_decide_gate(complete, selected_profile, selected_lock, evaluated_at=DECISION_DATE)
    incomplete = DecisionLedger(records=complete.records[:-1])
    blocked = evaluate_decide_gate(incomplete, selected_profile, selected_lock, evaluated_at=DECISION_DATE)

    assert passed.status == "passed"
    assert passed.decision_count == passed.approved_decision_count == 112
    assert passed.proposed_value_count == 0
    assert passed.schema_valid
    assert not passed.unmet
    assert blocked.status == "blocked"
    assert "exactly-112-complete-decisions" in blocked.unmet


def test_freeze_writes_stable_and_content_addressed_records(tmp_path: Path) -> None:
    selected_profile = profile()
    complete = ledger()
    selected_lock = StudyConfigBuilder().build({"configuration_version": "base"}, selected_profile, complete)
    manifest, gate = freeze_decide_artifacts(
        tmp_path, complete, selected_profile, selected_lock, evaluated_at=DECISION_DATE
    )

    assert gate.status == "passed"
    assert manifest["phase_gate_status"] == "passed"
    assert (tmp_path / "study/decisions/decision-ledger.yaml").is_file()
    assert (tmp_path / "study/profile.yaml").is_file()
    assert (tmp_path / "study/configuration/study-configuration-lock.json").is_file()
    assert (tmp_path / f"study/decisions/decision-ledger.{complete.content_hash.hex}.json").is_file()
    assert (tmp_path / "study/decide/manifest.json").is_file()
