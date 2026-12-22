from __future__ import annotations

from bisect import bisect_left

from hypothesis import given, settings, strategies as st

from scbench.core import Hash, UtcInstant
from scbench.study.vertical_slice import (
    AutomatedSpecificationChecker,
    ClauseKind,
    ClauseMap,
    ClauseMapEntry,
    ControlledAlignmentDeviation,
    ExactAlignmentAttempt,
    MutantCheckResult,
    NegativeMutant,
    PositiveCheckResult,
    RealEvidenceRef,
    SolverObservation,
    negotiate_alignment,
)

H = Hash.from_hex("a" * 64)
CLAUSES = ("BS-1", "BS-2", "BS-3", "BS-4", "BS-5")
FUNCTIONAL = ("BS-2", "BS-3", "BS-4")
TOOLS = ("gnatprove", "creusot")


def evidence(name: str, real: bool) -> RealEvidenceRef:
    return RealEvidenceRef(
        evidence_ref=name,
        worker_identity="spiffe://worker",
        worker_execution_id=name,
        execution_plan_hash=H,
        image_manifest_digest="sha256:" + "b" * 64,
        evidence_manifest_hash=H,
        real_evidence=real,
        pinned_binary_capture=real,
        capability_evidence=real,
    )


@settings(max_examples=100, deadline=None)
@given(
    missing=st.sets(st.sampled_from([(tool, clause) for tool in TOOLS for clause in FUNCTIONAL])),
    synthetic=st.booleans(),
    shared_vectors=st.booleans(),
    complete_hashes=st.booleans(),
    total_map=st.booleans(),
)
def test_property_5_approval_iff_complete_real_checks(
    missing: set[tuple[str, str]], synthetic: bool, shared_vectors: bool,
    complete_hashes: bool, total_map: bool,
) -> None:
    """**Validates: Requirements 5.2, 6.14, 6.15, 6.16, 6.18, 6.19**"""
    mapped = CLAUSES if total_map else CLAUSES[:-1]
    mapping = ClauseMap(
        task_version="1.0.0",
        entries=tuple(ClauseMapEntry(
            neutral_clause_id=clause,
            kind=ClauseKind.FUNCTIONAL if clause in FUNCTIONAL else ClauseKind.PRECONDITION if clause == "BS-1" else ClauseKind.TERMINATION,
            spark_clause_ids=(f"spark-{clause}",),
            creusot_clause_ids=(f"creusot-{clause}",),
        ) for clause in mapped),
    )
    mutants = []
    results = []
    for tool in TOOLS:
        for clause in FUNCTIONAL:
            if (tool, clause) in missing:
                continue
            identifier = f"{tool}-{clause}"
            mutants.append(NegativeMutant(
                mutant_id=identifier, tool=tool, target_neutral_clause_id=clause,
                source_ref=identifier, source_sha256=H,
                mutation_description="wrong", expected_check=clause,
                expected_source_location=clause,
            ))
            results.append(MutantCheckResult(
                mutant_id=identifier, tool=tool, target_neutral_clause_id=clause,
                rejected=True, observed_check=clause, observed_source_location=clause,
                result_hash=H, evidence=evidence(identifier, not synthetic),
            ))
    positives = tuple(PositiveCheckResult(
        tool=tool,
        vector_set_hash=Hash.from_hex(("c" if shared_vectors or tool == "gnatprove" else "d") * 64),
        passed_vector_ids=("v1", "v2"), expected_vector_ids=("v1", "v2"),
        output_hash=H, evidence=evidence(f"vectors-{tool}", not synthetic),
    ) for tool in TOOLS)
    frozen = {name: H for name in (
        "neutral_specification", "spark_specification", "creusot_specification",
        "test_vectors", "negative_mutants", "results",
    )}
    frozen["clause_map"] = mapping.content_hash
    frozen["release_lock"] = H
    if not complete_hashes:
        frozen.pop("results")
    record = AutomatedSpecificationChecker().check(
        task_version="1.0.0", release_lock_hash=H, clause_ids=CLAUSES,
        clause_map=mapping, mutants=tuple(mutants), positive_results=positives,
        mutant_results=tuple(results), frozen_hashes=frozen,
    )
    expected = not missing and not synthetic and shared_vectors and complete_hashes and total_map
    assert (record.status == "approved") is expected


@settings(max_examples=100, deadline=None)
@given(compatible=st.booleans(), use_z3=st.booleans())
def test_property_4_exact_or_deviated_never_mixed(compatible: bool, use_z3: bool) -> None:
    """**Validates: Requirements 2.13, 2.14, 5.5, 5.6, 5.7, 5.8, 5.9**"""
    names = ("cvc5", "Z3") if use_z3 else ("cvc5",)
    left = tuple(SolverObservation(
        name=name, executable_sha256=H, runtime_closure_sha256=H,
        driver_identity=f"gnat-{name}", effective_limit="20s",
    ) for name in names)
    right = left if compatible else ()
    attempt = ExactAlignmentAttempt(
        attempt_id="generated", solver_subset=names, gnatprove=left, creusot=right,
        status="exact" if compatible else "failed",
        failure=None if compatible else "unsupported exact Creusot effective limits",
        evidence_refs=("real-evidence",),
    )
    if compatible:
        result = negotiate_alignment((attempt,), None)
        assert result.alignment_class == "exact"
        assert result.deviation_hash is None
    else:
        deviation = ControlledAlignmentDeviation(
            deviation_id="generated", release_lock_hash=H, exact_attempts=(attempt,),
            failed_capabilities=("effective-limit",),
            closest_alignment={"gnatprove": "20s", "creusot": "defaults"},
            affected_tasks_or_all=("T1-BINARY-SEARCH",),
            evidence_refs=("real-evidence",), approved_at=UtcInstant("2026-12-22T00:00:00.000Z"),
        )
        result = negotiate_alignment((attempt,), deviation)
        assert result.alignment_class == "deviated"
        assert result.deviation_hash == deviation.content_hash


def reference_search(values: list[int], target: int) -> int:
    position = bisect_left(values, target)
    return position if position < len(values) and values[position] == target else -1


@settings(max_examples=100, deadline=None)
@given(values=st.lists(st.integers(-10_000, 10_000), max_size=128).map(sorted), target=st.integers(-10_001, 10_001))
def test_shared_binary_search_vector_semantics(values: list[int], target: int) -> None:
    """**Validates: Requirements 5.1, 6.15**"""
    result = reference_search(values, target)
    assert -1 <= result < len(values)
    assert (result == -1) == (target not in values)
    if result >= 0:
        assert values[result] == target
