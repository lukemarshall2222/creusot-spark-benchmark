"""Strict models for source-analysis rules, evidence, and Run records."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, Self

from pydantic import Field, model_validator

if TYPE_CHECKING:
    from scbench.adapters.evidence import EscapeHatchCandidate
from scbench.core import (
    Hash,
    InteractiveLabel,
    LineClass,
    SourceLocation,
    StrictModel,
    Track,
    Unavailable,
    VersionedRuleRef,
)


class SpecificationExtractionRules(StrictModel):
    rule: VersionedRuleRef
    declared_dependencies: frozenset[str] = Field(default_factory=frozenset)
    extraction_mode: Literal["name-resolved", "syntax-only"] = "name-resolved"


class ClassificationRules(StrictModel):
    rule: VersionedRuleRef
    precedence: tuple[LineClass, ...] = Field(min_length=1)
    default_class: LineClass
    include_patterns: tuple[str, ...] = Field(min_length=1)
    exclude_patterns: tuple[str, ...] = ()
    line_comment_markers: tuple[str, ...] = ("#", "//", "--")
    block_comment_markers: tuple[tuple[str, str], ...] = (("/*", "*/"),)

    @model_validator(mode="after")
    def unique_precedence(self) -> Self:
        if len(self.precedence) != len(set(self.precedence)):
            raise ValueError("classification precedence must not repeat a Line_Class")
        if set(self.precedence) != set(LineClass):
            raise ValueError("classification precedence must rank every Line_Class")
        if self.default_class not in self.precedence:
            raise ValueError("default Line_Class must appear in precedence")
        return self


class EscapeHatchCatalog(StrictModel):
    rule: VersionedRuleRef
    kinds: tuple[str, ...] = Field(min_length=1)
    declaration_matching: Literal["same-kind-file-overlap", "same-kind-file-exact"] = (
        "same-kind-file-overlap"
    )
    uncataloged_kind: str = "uncataloged"

    @model_validator(mode="after")
    def unique_kinds(self) -> Self:
        if len(self.kinds) != len(set(self.kinds)):
            raise ValueError("Escape_Hatch catalog kinds must be unique")
        return self


class InteractiveProofRules(StrictModel):
    rule: VersionedRuleRef
    automatic_transformations: frozenset[str] = Field(default_factory=frozenset)
    participant_transformations: frozenset[str] = Field(default_factory=frozenset)
    script_languages: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def disjoint_transformations(self) -> Self:
        overlap = self.automatic_transformations & self.participant_transformations
        if overlap:
            raise ValueError(f"transformations cannot have two origins: {sorted(overlap)}")
        return self


class SourceRuleSet(StrictModel):
    specification: SpecificationExtractionRules | None = None
    classification: ClassificationRules | None = None
    escape_hatches: EscapeHatchCatalog | None = None
    interactive: InteractiveProofRules | None = None


class SpecificationElementRecord(StrictModel):
    identity: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    span: SourceLocation
    canonical_tokens: tuple[str, ...]
    dependencies: tuple[str, ...]
    merkle_hash: Hash


class SpecificationDiff(StrictModel):
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    modified: tuple[str, ...] = ()


class FrozenSpecificationSnapshot(StrictModel):
    specification_hash: Hash
    extraction_rule: VersionedRuleRef
    element_merkle_map: dict[str, Hash]


class SpecificationAnalysis(StrictModel):
    specification_hash: Unavailable[Hash]
    extraction_rule: VersionedRuleRef | None = None
    extraction_mode: Literal["name-resolved", "syntax-only"] | None = None
    elements: tuple[SpecificationElementRecord, ...] = ()
    element_merkle_map: dict[str, Hash] = Field(default_factory=dict)
    diff: SpecificationDiff | None = None
    missing_reasons: tuple[str, ...] = ()
    refused: bool = False


class LineRecord(StrictModel):
    file: str = Field(min_length=1)
    line: int = Field(ge=1)
    final_class: LineClass
    matches: tuple[LineClass, ...] = Field(min_length=1)
    ambiguous: bool
    defaulted: bool
    origin: Literal["copied", "participant"] | None = None


class SizeFlag(StrictModel):
    executable_line_count: int = Field(ge=0)
    violated_bound: Literal["minimum-1000", "maximum-3000"]


class LineClassificationReport(StrictModel):
    rules: VersionedRuleRef | None = None
    counts: Unavailable[dict[str, int]]
    copied_counts: Unavailable[dict[str, int]]
    participant_counts: Unavailable[dict[str, int]]
    blank_lines: int = Field(ge=0)
    comment_only_lines: int = Field(ge=0)
    ambiguous_locations: tuple[SourceLocation, ...] = ()
    defaulted_locations: tuple[SourceLocation, ...] = ()
    lines: tuple[LineRecord, ...] = ()
    track4_executable_line_count: int | None = Field(default=None, ge=0)
    size_flag: SizeFlag | None = None


class EscapeHatchDeclaration(StrictModel):
    declaration_id: str = Field(min_length=1)
    kind: str | None = None
    locations: tuple[SourceLocation, ...] = ()
    justification: str | None = None


class DefectiveDeclaration(StrictModel):
    declaration_id: str | None = None
    reasons: tuple[str, ...] = Field(min_length=1)
    raw: dict[str, Any] = Field(default_factory=dict)


class DetectedEscapeHatch(StrictModel):
    candidate_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    locations: tuple[SourceLocation, ...] = Field(min_length=1)
    origin: Literal["frozen-specification", "participant", "both", "unknown"]
    declared: bool
    declaration_ids: tuple[str, ...] = ()
    raw_evidence: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_candidate(
        cls,
        candidate: EscapeHatchCandidate,
        *,
        origin: Literal["frozen-specification", "participant", "both", "unknown"],
    ) -> "DetectedEscapeHatch":
        return cls(
            candidate_id=candidate.candidate_id,
            kind=candidate.kind,
            locations=candidate.locations,
            origin=origin,
            declared=False,
            raw_evidence=tuple(ref.model_dump(mode="json") for ref in candidate.artifact_refs),
        )


class EscapeHatchInventory(StrictModel):
    catalog: VersionedRuleRef | None = None
    detections: tuple[DetectedEscapeHatch, ...] = ()
    counts_by_kind: dict[str, int] = Field(default_factory=dict)
    defective_declarations: tuple[DefectiveDeclaration, ...] = ()
    unmatched_declaration_ids: tuple[str, ...] = ()
    collection_failed: bool = False
    failure_reasons: tuple[str, ...] = ()
    affected_files: tuple[str, ...] = ()


class RootInteractiveCount(StrictModel):
    root_goal_id: str = Field(min_length=1)
    participant_transformations: int = Field(ge=0)
    proof_script_lines: int = Field(ge=0)
    transformation_names: tuple[str, ...] = ()
    script_paths: tuple[str, ...] = ()


class InteractiveProofReport(StrictModel):
    rules: VersionedRuleRef | None = None
    label: InteractiveLabel
    participant_transformations: Unavailable[int]
    proof_script_lines: Unavailable[int]
    per_root_goal: tuple[RootInteractiveCount, ...] = ()
    unclassified_transformations: tuple[tuple[str, str], ...] = ()
    collection_failed: bool = False
    failure_reasons: tuple[str, ...] = ()


class SourceAnalysisRecord(StrictModel):
    specification: SpecificationAnalysis
    lines: LineClassificationReport
    escape_hatches: EscapeHatchInventory
    interactive_proof: InteractiveProofReport
