from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from scbench.core import Hash, UtcInstant
from scbench.study.reconciliation import (
    AuditClassification,
    PrerequisiteBlock,
    TestSummary as ReconciliationTestSummary,
    audit_base_requirements,
    build_historical_baseline,
    evaluate_phase_gate,
    generate_reconciliation_artifacts,
    parse_acceptance_criteria,
    repository_findings,
    validate_property_metadata,
    validate_spec_formats,
)


ROOT = Path(__file__).resolve().parents[2]
FIXED_TIME = UtcInstant(datetime(2026, 1, 1, tzinfo=timezone.utc))


def passing_summary() -> ReconciliationTestSummary:
    return ReconciliationTestSummary(
        command=(".venv/bin/python", "-m", "pytest", "-ra"),
        started_at_utc=FIXED_TIME,
        duration_seconds="1.25",
        collected=3,
        passed=2,
        skipped=1,
        failed=0,
        errors=0,
        warnings=0,
        output_reference="study/reconciliation/test-output.log",
    )


def test_historical_baseline_is_exact_and_preserves_pre_fix_state() -> None:
    baseline = build_historical_baseline(FIXED_TIME)

    assert baseline.totals.model_dump() == {
        "collected": 432,
        "passed": 410,
        "externally_skipped": 21,
        "failed": 1,
    }
    assert baseline.failed_property == 45
    assert baseline.base_task_states == {"1-35": "complete", "36": "in_progress"}
    assert baseline.repository_facts == {
        "concrete_application_factory_present": False,
        "release_manifest_is_placeholder": True,
        "fixtures_are_synthetic": True,
        "real_ada_rust_corpus_present": False,
    }


def test_base_criterion_parser_and_audit_are_complete_and_single_valued() -> None:
    criteria = parse_acceptance_criteria(ROOT / ".kiro/specs/spark-creusot-controlled-benchmark/requirements.md")
    audit = audit_base_requirements(ROOT)

    expected_ids = {criterion.criterion_id for criterion in criteria}
    assert len(criteria) == 425
    assert len(expected_ids) == 425
    assert {entry.criterion_id for entry in audit.entries} == expected_ids
    assert sum(audit.classification_counts.values()) == 425
    assert all(entry.evidence for entry in audit.entries)
    assert audit.classification_counts[AuditClassification.MISSING] == 0
    assert audit.classification_counts[AuditClassification.DEAD_CODE] == 0


def test_reconciliation_artifact_hashes_are_deterministic(tmp_path: Path) -> None:
    baseline = build_historical_baseline(FIXED_TIME)
    audit = audit_base_requirements(ROOT)
    prerequisites = (
        PrerequisiteBlock(
            prerequisite="postgresql",
            skipped_tests=1,
            exact_reasons=("SCBENCH_TEST_POSTGRES_DSN is not set",),
        ),
    )
    arguments = dict(
        baseline=baseline,
        audit=audit,
        test_summary=passing_summary(),
        prerequisites=prerequisites,
        findings=repository_findings(),
        format_errors=(),
        metadata_errors=(),
        generated_at=FIXED_TIME,
    )

    first, first_gate = generate_reconciliation_artifacts(tmp_path, **arguments)
    second, second_gate = generate_reconciliation_artifacts(tmp_path, **arguments)

    assert first.manifest_hash == second.manifest_hash
    assert first.artifacts == second.artifacts
    assert first_gate == second_gate
    for artifact in first.artifacts:
        payload = tmp_path / artifact.path
        assert payload.is_file()
        assert Hash.from_hex(__import__("hashlib").sha256(payload.read_bytes()).hexdigest()) == artifact.byte_sha256


def test_phase_gate_blocks_on_failures_and_passes_only_when_all_checks_pass() -> None:
    failed_summary = passing_summary().model_copy(update={
        "collected": 3,
        "passed": 1,
        "failed": 1,
        "available_failures": ("tests/unit/test_example.py::test_failure",),
    })
    blocked = evaluate_phase_gate(
        test_summary=failed_summary,
        format_errors=("invalid spec",),
        metadata_errors=("stale metadata",),
        report_hash=None,
        evaluated_at=FIXED_TIME,
    )
    passed = evaluate_phase_gate(
        test_summary=passing_summary(),
        format_errors=(),
        metadata_errors=(),
        report_hash=Hash.from_hex("a" * 64),
        evaluated_at=FIXED_TIME,
    )

    assert blocked.status == "blocked"
    assert blocked.unmet == (
        "consistent_task_and_pbt_metadata",
        "content_hashed_reconciliation_report",
        "valid_spec_formats",
        "zero_available_test_failures",
    )
    assert passed.status == "passed"
    assert passed.unmet == ()


def test_current_base_and_overlay_spec_formats_and_property_metadata_validate() -> None:
    assert validate_spec_formats(ROOT) == ()
    assert validate_property_metadata(ROOT) == ()
