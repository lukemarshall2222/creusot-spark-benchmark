"""Binary-search vertical-slice checks, dispositions, and immutable gate records."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, Literal, Self

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, UtcInstant, canonical_payload_bytes
from scbench.study.models import ContentAddressedModel

TOOLS = ("gnatprove", "creusot")
CONDITIONS = ("controlled", "out-of-the-box")
REQUIRED_FROZEN_HASHES = (
    "neutral_specification",
    "spark_specification",
    "creusot_specification",
    "clause_map",
    "test_vectors",
    "negative_mutants",
    "release_lock",
    "results",
)


class ClauseKind(StrEnum):
    PRECONDITION = "precondition"
    FUNCTIONAL = "functional"
    TERMINATION = "termination"


class ClauseMapEntry(StrictModel):
    neutral_clause_id: str = Field(pattern=r"^BS-[1-9][0-9]*$")
    kind: ClauseKind
    spark_clause_ids: tuple[str, ...] = Field(min_length=1)
    creusot_clause_ids: tuple[str, ...] = Field(min_length=1)


class ClauseMap(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-clause-map-v1"
    task_id: Literal["T1-BINARY-SEARCH"] = "T1-BINARY-SEARCH"
    task_version: str = Field(min_length=1)
    entries: tuple[ClauseMapEntry, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_total_entries(self) -> Self:
        ids = [entry.neutral_clause_id for entry in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("each neutral clause must occur exactly once")
        for entry in self.entries:
            if len(set(entry.spark_clause_ids)) != len(entry.spark_clause_ids):
                raise ValueError(f"duplicate SPARK mapping for {entry.neutral_clause_id}")
            if len(set(entry.creusot_clause_ids)) != len(entry.creusot_clause_ids):
                raise ValueError(f"duplicate Creusot mapping for {entry.neutral_clause_id}")
        return self

    def is_total_for(self, clause_ids: tuple[str, ...]) -> bool:
        return {entry.neutral_clause_id for entry in self.entries} == set(clause_ids)

    @property
    def functional_clause_ids(self) -> frozenset[str]:
        return frozenset(
            entry.neutral_clause_id for entry in self.entries if entry.kind == ClauseKind.FUNCTIONAL
        )


class NegativeMutant(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-negative-mutant-v1"
    mutant_id: str = Field(min_length=1)
    task_id: Literal["T1-BINARY-SEARCH"] = "T1-BINARY-SEARCH"
    tool: Literal["gnatprove", "creusot"]
    target_neutral_clause_id: str = Field(pattern=r"^BS-[1-9][0-9]*$")
    source_ref: str = Field(min_length=1)
    source_sha256: Hash
    mutation_description: str = Field(min_length=1)
    expected_check: str = Field(min_length=1)
    expected_source_location: str = Field(min_length=1)


class RealEvidenceRef(StrictModel):
    evidence_ref: str = Field(min_length=1)
    worker_identity: str = Field(min_length=1)
    worker_execution_id: str = Field(min_length=1)
    execution_plan_hash: Hash
    image_manifest_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    evidence_manifest_hash: Hash
    real_evidence: bool
    pinned_binary_capture: bool
    capability_evidence: bool

    @property
    def approvable(self) -> bool:
        return (
            self.real_evidence
            and self.pinned_binary_capture
            and self.capability_evidence
        )


class PositiveCheckResult(StrictModel):
    tool: Literal["gnatprove", "creusot"]
    vector_set_hash: Hash
    passed_vector_ids: tuple[str, ...]
    expected_vector_ids: tuple[str, ...]
    output_hash: Hash
    evidence: RealEvidenceRef

    @property
    def passed(self) -> bool:
        return (
            Counter(self.passed_vector_ids) == Counter(self.expected_vector_ids)
            and len(self.passed_vector_ids) == len(set(self.passed_vector_ids))
            and self.evidence.approvable
        )


class MutantCheckResult(StrictModel):
    mutant_id: str = Field(min_length=1)
    tool: Literal["gnatprove", "creusot"]
    target_neutral_clause_id: str = Field(pattern=r"^BS-[1-9][0-9]*$")
    rejected: bool
    observed_check: str = Field(min_length=1)
    observed_source_location: str = Field(min_length=1)
    result_hash: Hash
    evidence: RealEvidenceRef


class AutomatedSpecificationCheckRecord(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-automated-specification-check-v1"
    task_id: Literal["T1-BINARY-SEARCH"] = "T1-BINARY-SEARCH"
    task_version: str = Field(min_length=1)
    release_lock_hash: Hash
    clause_ids: tuple[str, ...]
    functional_clause_ids: tuple[str, ...]
    clause_map_hash: Hash
    positive_results: tuple[PositiveCheckResult, ...]
    mutant_results: tuple[MutantCheckResult, ...]
    frozen_hashes: dict[str, Hash]
    evidence_refs: tuple[str, ...]
    status: Literal["approved", "rejected"]
    rejection_reasons: tuple[str, ...] = ()

    @model_validator(mode="after")
    def status_matches_reasons(self) -> Self:
        if (self.status == "approved") == bool(self.rejection_reasons):
            raise ValueError("approved records have no rejection reasons; rejected records require reasons")
        return self


class SpecificationAssociation(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-specification-association-v1"
    task_id: Literal["T1-BINARY-SEARCH"] = "T1-BINARY-SEARCH"
    task_version: str
    automated_check_hash: Hash
    frozen_hashes: dict[str, Hash]


class AutomatedSpecificationChecker:
    """Approve only total, shared, clause-targeted, pinned real checks."""

    def check(
        self,
        *,
        task_version: str,
        release_lock_hash: Hash,
        clause_ids: tuple[str, ...],
        clause_map: ClauseMap,
        mutants: tuple[NegativeMutant, ...],
        positive_results: tuple[PositiveCheckResult, ...],
        mutant_results: tuple[MutantCheckResult, ...],
        frozen_hashes: dict[str, Hash],
    ) -> AutomatedSpecificationCheckRecord:
        reasons: list[str] = []
        if clause_map.task_version != task_version or not clause_map.is_total_for(clause_ids):
            reasons.append("Clause_Map is not total for the frozen neutral clauses")
        functional = clause_map.functional_clause_ids
        positives = {result.tool: result for result in positive_results}
        if set(positives) != set(TOOLS) or any(not result.passed for result in positives.values()):
            reasons.append("both Reference_Solutions must pass every shared positive vector with Real_Evidence")
        elif len({result.vector_set_hash.hex for result in positives.values()}) != 1:
            reasons.append("positive checks did not use one shared Test_Vector set")

        mutant_by_id = {mutant.mutant_id: mutant for mutant in mutants}
        if len(mutant_by_id) != len(mutants):
            reasons.append("Negative_Mutant IDs are not unique")
        expected_pairs = {(tool, clause) for tool in TOOLS for clause in functional}
        declared_pairs = {(mutant.tool, mutant.target_neutral_clause_id) for mutant in mutants}
        if not expected_pairs.issubset(declared_pairs):
            reasons.append("at least one applicable Negative_Mutant per functional clause and Tool is required")
        result_by_id = {result.mutant_id: result for result in mutant_results}
        if len(result_by_id) != len(mutant_results):
            reasons.append("mutant result IDs are not unique")
        for mutant in mutants:
            result = result_by_id.get(mutant.mutant_id)
            if result is None:
                reasons.append(f"missing result for {mutant.mutant_id}")
                continue
            if (
                result.tool != mutant.tool
                or result.target_neutral_clause_id != mutant.target_neutral_clause_id
                or not result.rejected
                or result.observed_check != mutant.expected_check
                or result.observed_source_location != mutant.expected_source_location
                or not result.evidence.approvable
            ):
                reasons.append(f"{mutant.mutant_id} was not rejected at its expected real clause/check")
        missing_hashes = [name for name in REQUIRED_FROZEN_HASHES if name not in frozen_hashes]
        if missing_hashes or any(value.hex == "0" * 64 for value in frozen_hashes.values()):
            reasons.append("required frozen hashes are incomplete: " + ", ".join(missing_hashes))
        if frozen_hashes.get("clause_map") != clause_map.content_hash:
            reasons.append("frozen Clause_Map hash differs from the checked map")
        if frozen_hashes.get("release_lock") != release_lock_hash:
            reasons.append("frozen Release_Lock hash differs from the checked release")
        evidence_refs = tuple(sorted({
            *(result.evidence.evidence_ref for result in positive_results),
            *(result.evidence.evidence_ref for result in mutant_results),
        }))
        return AutomatedSpecificationCheckRecord(
            task_version=task_version,
            release_lock_hash=release_lock_hash,
            clause_ids=clause_ids,
            functional_clause_ids=tuple(sorted(functional)),
            clause_map_hash=clause_map.content_hash,
            positive_results=positive_results,
            mutant_results=mutant_results,
            frozen_hashes=frozen_hashes,
            evidence_refs=evidence_refs,
            status="rejected" if reasons else "approved",
            rejection_reasons=tuple(reasons),
        )

    def associate(self, record: AutomatedSpecificationCheckRecord) -> SpecificationAssociation:
        if record.status != "approved":
            raise ValueError("only an approved automated check can replace specification Sign_Off")
        return SpecificationAssociation(
            task_version=record.task_version,
            automated_check_hash=record.content_hash,
            frozen_hashes=record.frozen_hashes,
        )


class SolverObservation(StrictModel):
    name: Literal["cvc5", "Z3"]
    executable_sha256: Hash
    runtime_closure_sha256: Hash
    driver_identity: str = Field(min_length=1)
    effective_limit: str = Field(min_length=1)


class ExactAlignmentAttempt(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-exact-alignment-attempt-v1"
    attempt_id: str = Field(min_length=1)
    solver_subset: tuple[Literal["cvc5", "Z3"], ...] = Field(min_length=1)
    gnatprove: tuple[SolverObservation, ...]
    creusot: tuple[SolverObservation, ...]
    status: Literal["exact", "failed"]
    failure: str | None = None
    evidence_refs: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def status_matches_observations(self) -> Self:
        left = {item.name: item for item in self.gnatprove}
        right = {item.name: item for item in self.creusot}
        exact = set(left) == set(self.solver_subset) == set(right) and all(
            left[name].executable_sha256 == right[name].executable_sha256
            and left[name].runtime_closure_sha256 == right[name].runtime_closure_sha256
            and left[name].effective_limit == right[name].effective_limit
            for name in self.solver_subset
        )
        if (self.status == "exact") != exact:
            raise ValueError("alignment status differs from executable/closure/effective-limit evidence")
        if self.status == "failed" and not self.failure:
            raise ValueError("failed exact attempt requires a limitation")
        return self


class ControlledAlignmentDeviation(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-controlled-alignment-deviation-v1"
    deviation_id: str = Field(min_length=1)
    release_lock_hash: Hash
    exact_attempts: tuple[ExactAlignmentAttempt, ...] = Field(min_length=1)
    failed_capabilities: tuple[str, ...] = Field(min_length=1)
    closest_alignment: dict[str, Any]
    affected_tasks_or_all: tuple[str, ...] = Field(min_length=1)
    evidence_refs: tuple[str, ...] = Field(min_length=1)
    approved_at: UtcInstant

    @model_validator(mode="after")
    def follows_failed_attempts(self) -> Self:
        if any(attempt.status != "failed" for attempt in self.exact_attempts):
            raise ValueError("a deviation exists only after every exact attempt failed")
        if not self.closest_alignment:
            raise ValueError("deviation requires the closest reproducible settings")
        return self


class AlignmentNegotiation(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-alignment-negotiation-v1"
    alignment_class: Literal["exact", "deviated"]
    exact_attempts: tuple[ExactAlignmentAttempt, ...]
    deviation_hash: Hash | None = None


def negotiate_alignment(
    attempts: tuple[ExactAlignmentAttempt, ...],
    deviation: ControlledAlignmentDeviation | None,
) -> AlignmentNegotiation:
    exact = next((attempt for attempt in attempts if attempt.status == "exact"), None)
    if exact is not None:
        if deviation is not None:
            raise ValueError("an exact alignment cannot also carry a deviation")
        return AlignmentNegotiation(alignment_class="exact", exact_attempts=attempts)
    if deviation is None or deviation.exact_attempts != attempts:
        raise ValueError("failed exact attempts require one matching frozen deviation")
    return AlignmentNegotiation(
        alignment_class="deviated",
        exact_attempts=attempts,
        deviation_hash=deviation.content_hash,
    )


def partition_alignment(records: tuple[dict[str, Any], ...]) -> dict[str, tuple[dict[str, Any], ...]]:
    output = {"exact": [], "deviated": []}
    for record in records:
        label = record.get("alignment_class")
        if label not in output:
            raise ValueError("every controlled record must state exact or deviated alignment")
        output[label].append(record)
    return {key: tuple(value) for key, value in output.items()}


class TerminalKind(StrEnum):
    VALID_RESULT = "valid_result"
    NOT_EXPRESSIBLE = "not_expressible"
    PARTIALLY_EXPRESSIBLE = "partially_expressible"
    EXCLUDED = "excluded"
    TIMEOUT = "timeout"
    TOOL_ERROR = "tool_error"
    UNSUPPORTED_CAPABILITY = "unsupported_capability"
    NOT_APPLICABLE_DEPENDENCY = "not_applicable_dependency"


class VerificationCell(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-vertical-verification-cell-v1"
    cell_id: str = Field(min_length=1)
    tool: Literal["gnatprove", "creusot"]
    condition: Literal["controlled", "out-of-the-box"]
    alignment_class: Literal["exact", "deviated", "not-applicable"]
    disposition: TerminalKind
    proof_evidence_ref: str = Field(min_length=1)
    vector_evidence_ref: str = Field(min_length=1)
    artifact_manifest_hash: Hash
    normalized_result_hash: Hash
    gates_passed: bool
    detail: str = Field(min_length=1)


class PipelineStageRecord(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-vertical-pipeline-stage-v1"
    stage_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    tool: Literal["gnatprove", "creusot", "cross-tool"]
    condition: Literal["controlled", "out-of-the-box", "both"]
    disposition: TerminalKind
    evidence_refs: tuple[str, ...] = Field(min_length=1)
    result_hashes: tuple[Hash, ...] = Field(min_length=1)
    detail: str = Field(min_length=1)


class VerticalSliceGateRecord(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-vertical-slice-gate-v1"
    phase: Literal["vertical-slice"] = "vertical-slice"
    status: Literal["passed", "blocked"]
    automated_check_hash: Hash
    alignment_record_hash: Hash
    verification_cell_hashes: tuple[Hash, ...]
    pipeline_stage_hashes: tuple[Hash, ...]
    integrity_ref: str
    export_ref: str
    reproduction_refs: tuple[str, ...]
    unmet: tuple[str, ...]
    evaluated_at: UtcInstant


def evaluate_vertical_slice_gate(
    *,
    automated_check: AutomatedSpecificationCheckRecord,
    alignment: AlignmentNegotiation,
    cells: tuple[VerificationCell, ...],
    stages: tuple[PipelineStageRecord, ...],
    integrity_ref: str,
    export_ref: str,
    reproduction_refs: tuple[str, ...],
    evaluated_at: UtcInstant,
) -> VerticalSliceGateRecord:
    unmet: list[str] = []
    if automated_check.status != "approved":
        unmet.append("automated specification check is not approved")
    expected_cells = {(tool, condition) for tool in TOOLS for condition in CONDITIONS}
    observed_cells = {(cell.tool, cell.condition) for cell in cells}
    if observed_cells != expected_cells or len(cells) != 4:
        unmet.append("four unique Tool-by-condition verification cells are required")
    for cell in cells:
        if cell.disposition == TerminalKind.VALID_RESULT and not cell.gates_passed:
            unmet.append(f"{cell.cell_id} is valid_result without all Gates passing")
        if cell.condition == "controlled" and cell.alignment_class != alignment.alignment_class:
            unmet.append(f"{cell.cell_id} has the wrong controlled alignment label")
        if cell.condition == "out-of-the-box" and cell.alignment_class != "not-applicable":
            unmet.append(f"{cell.cell_id} must not carry a controlled alignment label")
    represented = {(stage.operation, stage.condition) for stage in stages}
    operations = {stage.operation for stage in stages}
    for operation in operations:
        labels = {condition for name, condition in represented if name == operation}
        if not ({"both"} & labels or set(CONDITIONS).issubset(labels)):
            unmet.append(f"pipeline operation {operation} does not represent both conditions")
    required_operations = {
        "solver-sweep", "source-mutation", "query-mutation", "control-replay",
        "performance", "report", "export", "integrity", "reproduction",
    }
    missing = sorted(required_operations - operations)
    if missing:
        unmet.append("missing pipeline stages: " + ", ".join(missing))
    if not integrity_ref or not export_ref or not reproduction_refs:
        unmet.append("integrity, export, and reproduction references are required")
    return VerticalSliceGateRecord(
        status="passed" if not unmet else "blocked",
        automated_check_hash=automated_check.content_hash,
        alignment_record_hash=alignment.content_hash,
        verification_cell_hashes=tuple(sorted((cell.content_hash for cell in cells), key=lambda h: h.hex)),
        pipeline_stage_hashes=tuple(sorted((stage.content_hash for stage in stages), key=lambda h: h.hex)),
        integrity_ref=integrity_ref,
        export_ref=export_ref,
        reproduction_refs=reproduction_refs,
        unmet=tuple(unmet),
        evaluated_at=evaluated_at,
    )


def sha256_file(path: Path) -> Hash:
    return Hash.from_hex(hashlib.sha256(path.read_bytes()).hexdigest())


def validate_corpus_manifest(root: Path) -> dict[str, Hash]:
    document = json.loads((root / "manifest.json").read_bytes())
    if document.get("task_id") != "T1-BINARY-SEARCH" or document.get("schema_version") != "study-corpus-task-v1":
        raise ValueError("binary-search corpus manifest identity is invalid")
    files = document.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("corpus manifest has no files")
    required_roles = {
        "neutral", "clause-map", "vectors", "workload", "spark-spec", "spark-body",
        "spark-driver", "spark-project", "creusot-manifest", "creusot-library", "creusot-driver",
        "baseline", "expressibility", "build-metadata",
    }
    if not required_roles.issubset(files):
        raise ValueError("corpus manifest is missing required roles")
    hashes: dict[str, Hash] = {}
    for role, item in files.items():
        path = root / item["path"]
        if not path.is_file():
            raise ValueError(f"missing corpus file for {role}: {path}")
        observed = sha256_file(path)
        if observed.hex != item["sha256"]:
            raise ValueError(f"corpus file hash changed for {role}")
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        if "todo" in text or "placeholder" in text:
            raise ValueError(f"placeholder marker remains in {role}")
        hashes[role] = observed
    mutants = document.get("mutants", [])
    pairs = {(item["tool"], item["clause_id"]) for item in mutants}
    expected = {(tool, clause) for tool in TOOLS for clause in ("BS-2", "BS-3", "BS-4")}
    if not expected.issubset(pairs):
        raise ValueError("manifest lacks per-Tool mutants for every functional clause")
    for item in mutants:
        path = root / item["path"]
        if sha256_file(path).hex != item["sha256"]:
            raise ValueError(f"mutant hash changed: {item['id']}")
    return hashes


def freeze_document(path: Path, model: ContentAddressedModel) -> Path:
    payload = canonical_payload_bytes(model.model_dump(mode="json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    addressed = path.with_name(f"{path.stem}.{model.content_hash.hex}{path.suffix}")
    addressed.write_bytes(payload)
    return addressed
