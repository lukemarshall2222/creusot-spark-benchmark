from __future__ import annotations

import json
from pathlib import Path

import pytest

from scbench.core import Hash, UtcInstant
from scbench.study.vertical_slice import (
    AlignmentNegotiation,
    AutomatedSpecificationChecker,
    ClauseKind,
    ClauseMap,
    ClauseMapEntry,
    ControlledAlignmentDeviation,
    ExactAlignmentAttempt,
    NegativeMutant,
    PipelineStageRecord,
    PositiveCheckResult,
    MutantCheckResult,
    RealEvidenceRef,
    SolverObservation,
    TerminalKind,
    VerificationCell,
    evaluate_vertical_slice_gate,
    negotiate_alignment,
    partition_alignment,
    validate_corpus_manifest,
)

H = Hash.from_hex("a" * 64)
NOW = UtcInstant("2026-12-22T00:00:00.000Z")
ROOT = Path(__file__).resolve().parents[2] / "study/corpus/track1/T1-BINARY-SEARCH"
CLAUSES = ("BS-1", "BS-2", "BS-3", "BS-4", "BS-5")
FUNCTIONAL = ("BS-2", "BS-3", "BS-4")


def evidence(name: str, *, real: bool = True) -> RealEvidenceRef:
    return RealEvidenceRef(
        evidence_ref=f"evidence:{name}",
        worker_identity="spiffe://scbench/worker/task5",
        worker_execution_id=name,
        execution_plan_hash=H,
        image_manifest_digest="sha256:" + "b" * 64,
        evidence_manifest_hash=H,
        real_evidence=real,
        pinned_binary_capture=real,
        capability_evidence=real,
    )


def clause_map() -> ClauseMap:
    return ClauseMap(
        task_version="1.0.0",
        entries=tuple(
            ClauseMapEntry(
                neutral_clause_id=clause,
                kind=ClauseKind.FUNCTIONAL if clause in FUNCTIONAL else ClauseKind.PRECONDITION if clause == "BS-1" else ClauseKind.TERMINATION,
                spark_clause_ids=(f"SPARK-{clause}",),
                creusot_clause_ids=(f"CREUSOT-{clause}",),
            )
            for clause in CLAUSES
        ),
    )


def approved_check(*, synthetic: bool = False, omit: tuple[tuple[str, str], ...] = ()):
    mapping = clause_map()
    vector_hash = Hash.from_hex("c" * 64)
    positives = tuple(
        PositiveCheckResult(
            tool=tool,
            vector_set_hash=vector_hash,
            passed_vector_ids=("empty", "found", "absent"),
            expected_vector_ids=("empty", "found", "absent"),
            output_hash=H,
            evidence=evidence(f"vectors-{tool}", real=not synthetic),
        )
        for tool in ("gnatprove", "creusot")
    )
    mutants = []
    results = []
    for tool in ("gnatprove", "creusot"):
        for clause in FUNCTIONAL:
            if (tool, clause) in omit:
                continue
            mutant_id = f"{tool}-{clause}"
            mutants.append(NegativeMutant(
                mutant_id=mutant_id,
                tool=tool,
                target_neutral_clause_id=clause,
                source_ref=f"negative-mutants/{mutant_id}",
                source_sha256=H,
                mutation_description="deliberately violates the mapped postcondition",
                expected_check=f"check-{clause}",
                expected_source_location=f"spec:{clause}",
            ))
            results.append(MutantCheckResult(
                mutant_id=mutant_id,
                tool=tool,
                target_neutral_clause_id=clause,
                rejected=True,
                observed_check=f"check-{clause}",
                observed_source_location=f"spec:{clause}",
                result_hash=H,
                evidence=evidence(f"mutant-{mutant_id}", real=not synthetic),
            ))
    frozen = {name: H for name in (
        "neutral_specification", "spark_specification", "creusot_specification",
        "test_vectors", "negative_mutants", "results",
    )}
    frozen["clause_map"] = mapping.content_hash
    frozen["release_lock"] = H
    return AutomatedSpecificationChecker().check(
        task_version="1.0.0",
        release_lock_hash=H,
        clause_ids=CLAUSES,
        clause_map=mapping,
        mutants=tuple(mutants),
        positive_results=positives,
        mutant_results=tuple(results),
        frozen_hashes=frozen,
    )


def test_automated_check_approves_total_real_evidence_and_associates() -> None:
    record = approved_check()
    association = AutomatedSpecificationChecker().associate(record)

    assert record.status == "approved"
    assert association.automated_check_hash == record.content_hash
    assert association.frozen_hashes == record.frozen_hashes


def test_automated_check_rejects_missing_mutant_coverage() -> None:
    record = approved_check(omit=(("creusot", "BS-4"),))

    assert record.status == "rejected"
    assert any("per functional clause" in reason for reason in record.rejection_reasons)
    with pytest.raises(ValueError, match="approved"):
        AutomatedSpecificationChecker().associate(record)


def test_synthetic_evidence_cannot_approve() -> None:
    record = approved_check(synthetic=True)

    assert record.status == "rejected"
    assert any("Real_Evidence" in reason for reason in record.rejection_reasons)


def failed_attempt() -> ExactAlignmentAttempt:
    solver = SolverObservation(
        name="cvc5",
        executable_sha256=H,
        runtime_closure_sha256=H,
        driver_identity="gnatprove-why3-driver",
        effective_limit="wall=20s",
    )
    return ExactAlignmentAttempt(
        attempt_id="cvc5-z3-then-cvc5",
        solver_subset=("cvc5",),
        gnatprove=(solver,),
        creusot=(),
        status="failed",
        failure="Task 4 proves Creusot v0.16.0 has no exact single-Solver effective-limit interface",
        evidence_refs=("study/real-tools/capability-matrix.json",),
    )


def deviation() -> ControlledAlignmentDeviation:
    attempt = failed_attempt()
    return ControlledAlignmentDeviation(
        deviation_id="T1-BINARY-SEARCH-task5",
        release_lock_hash=H,
        exact_attempts=(attempt,),
        failed_capabilities=("creusot solver-identity-and-effective-limits unsupported",),
        closest_alignment={"gnatprove": "cvc5/20s", "creusot": "why3find defaults"},
        affected_tasks_or_all=("T1-BINARY-SEARCH",),
        evidence_refs=("study/real-tools/capability-matrix.json",),
        approved_at=NOW,
    )


def test_alignment_deviation_requires_failed_exact_attempts_and_partitions() -> None:
    negotiated = negotiate_alignment((failed_attempt(),), deviation())
    partitions = partition_alignment((
        {"alignment_class": "exact", "id": "other-release"},
        {"alignment_class": "deviated", "id": "task5"},
    ))

    assert isinstance(negotiated, AlignmentNegotiation)
    assert negotiated.alignment_class == "deviated"
    assert [item["id"] for item in partitions["exact"]] == ["other-release"]
    assert [item["id"] for item in partitions["deviated"]] == ["task5"]
    with pytest.raises(ValueError, match="state exact or deviated"):
        partition_alignment(({"id": "unlabelled"},))


def test_binary_search_corpus_manifest_is_complete_and_hash_stable() -> None:
    hashes = validate_corpus_manifest(ROOT)
    document = json.loads((ROOT / "manifest.json").read_bytes())

    assert len(hashes) >= 14
    assert {item["clause_id"] for item in document["mutants"]} == set(FUNCTIONAL)
    assert {item["tool"] for item in document["mutants"]} == {"gnatprove", "creusot"}


def cell(tool: str, condition: str, alignment: str) -> VerificationCell:
    return VerificationCell(
        cell_id=f"T1-BINARY-SEARCH:{tool}:{condition}",
        tool=tool,
        condition=condition,
        alignment_class=alignment,
        disposition=TerminalKind.VALID_RESULT,
        proof_evidence_ref=f"proof:{tool}:{condition}",
        vector_evidence_ref=f"vectors:{tool}",
        artifact_manifest_hash=H,
        normalized_result_hash=H,
        gates_passed=True,
        detail="proof, vectors, artifact, environment, settings, and automatic-proof Gates passed",
    )


def stages() -> tuple[PipelineStageRecord, ...]:
    return tuple(
        PipelineStageRecord(
            stage_id=f"stage-{operation}",
            operation=operation,
            tool="cross-tool",
            condition="both",
            disposition=TerminalKind.VALID_RESULT,
            evidence_refs=(f"evidence:{operation}",),
            result_hashes=(H,),
            detail="completed under both conditions or terminally dispositioned per Tool capability",
        )
        for operation in (
            "solver-sweep", "source-mutation", "query-mutation", "control-replay",
            "performance", "report", "export", "integrity", "reproduction",
        )
    )


def test_four_cells_stage_dispositions_and_gate_behavior() -> None:
    alignment = negotiate_alignment((failed_attempt(),), deviation())
    cells = tuple(
        cell(tool, condition, "deviated" if condition == "controlled" else "not-applicable")
        for tool in ("gnatprove", "creusot")
        for condition in ("controlled", "out-of-the-box")
    )
    gate = evaluate_vertical_slice_gate(
        automated_check=approved_check(),
        alignment=alignment,
        cells=cells,
        stages=stages(),
        integrity_ref="integrity:passed",
        export_ref="export:task5",
        reproduction_refs=("reproduction:controlled", "reproduction:out-of-the-box"),
        evaluated_at=NOW,
    )

    assert gate.status == "passed"
    broken = evaluate_vertical_slice_gate(
        automated_check=approved_check(), alignment=alignment, cells=cells[:-1], stages=stages(),
        integrity_ref="integrity:passed", export_ref="export:task5",
        reproduction_refs=("reproduction:controlled",), evaluated_at=NOW,
    )
    assert broken.status == "blocked"


def test_condition_and_alignment_report_separation() -> None:
    rows = tuple(
        {"condition": condition, "alignment_class": alignment, "value": index}
        for index, (condition, alignment) in enumerate((
            ("controlled", "deviated"),
            ("out-of-the-box", "deviated"),
            ("controlled", "exact"),
        ))
    )
    by_condition = {
        condition: tuple(row for row in rows if row["condition"] == condition)
        for condition in {row["condition"] for row in rows}
    }
    by_alignment = partition_alignment(rows)

    assert len(by_condition["controlled"]) == 2
    assert len(by_condition["out-of-the-box"]) == 1
    assert len(by_alignment["exact"]) == 1
    assert len(by_alignment["deviated"]) == 2
