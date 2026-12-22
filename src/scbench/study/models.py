"""Immutable models for the study decision phase."""

from __future__ import annotations

from datetime import date
from typing import Any, ClassVar, Self

from pydantic import ConfigDict, Field, model_validator

from scbench.core import Hash, StrictModel, canonical_payload_bytes, content_hash


def _model_hash(domain: str, values: dict[str, Any]) -> Hash:
    values = dict(values)
    values.pop("content_hash", None)
    return Hash.from_hex(content_hash(domain, canonical_payload_bytes(values)))


class ContentAddressedModel(StrictModel):
    """Strict frozen model whose hash covers every other field."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    content_hash: Hash | None = None

    hash_domain: ClassVar[str] = "study-record-v1"

    @model_validator(mode="after")
    def fill_or_verify_hash(self) -> Self:
        expected = _model_hash(
            self.hash_domain,
            self.model_dump(mode="python", exclude={"content_hash", "hash_domain"}),
        )
        if self.content_hash is not None and self.content_hash != expected:
            raise ValueError("content_hash does not match canonical record content")
        object.__setattr__(self, "content_hash", expected)
        return self


class StudyProfile(ContentAddressedModel):
    """The complete, immutable set of study-specific Base overrides."""

    hash_domain: ClassVar[str] = "study-profile-v1"
    profile_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    base_spec_hashes: dict[str, Hash]
    reference_solutions_only: bool = True
    disabled_gates: tuple[str, ...]
    disabled_dimensions: tuple[str, ...]
    substituted_gates: dict[str, str]
    automated_specification_check: bool = True
    track6_metric_projection: tuple[str, ...]
    enabled_gate_set: tuple[str, ...] = ()


class DecisionRecord(ContentAddressedModel):
    """One approved answer to one numbered Base open question."""

    hash_domain: ClassVar[str] = "study-decision-record-v1"
    question_number: int = Field(ge=1, le=112)
    decision: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    evidence_sources: tuple[str, ...] = Field(min_length=1)
    affected_config_paths: tuple[str, ...] = Field(min_length=1)
    decided_at: date
    status: str = Field(pattern="^approved$")


class DecisionLedger(ContentAddressedModel):
    """Canonical ordered collection of all Base decisions."""

    hash_domain: ClassVar[str] = "study-decision-ledger-v1"
    schema_version: str = "study-decision-ledger-v1"
    records: tuple[DecisionRecord, ...]


class StudyConfigurationLock(ContentAddressedModel):
    """Canonical provisional study overlay and its immutable dependencies."""

    hash_domain: ClassVar[str] = "study-configuration-lock-v1"
    schema_version: str = "study-configuration-lock-v1"
    configuration_version: str = Field(min_length=1)
    base_configuration_hash: Hash
    study_profile_hash: Hash
    decision_ledger_hash: Hash
    release_lock_hash: Hash | None = None
    canonical_lock_ref: str = Field(min_length=1)
    canonical_lock_sha256: Hash
    lock_document: str = Field(min_length=2)
    all_fields_approved: bool


class GateProjection(StrictModel):
    """Auditable registry delta produced by a Study_Profile."""

    base_gates: tuple[str, ...]
    enabled_base_gates: tuple[str, ...]
    disabled_gates: tuple[str, ...]
    substituted_gates: dict[str, str]
    effective_gates: tuple[str, ...]


class ValidationDiagnostic(StrictModel):
    code: str = Field(min_length=1)
    path: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ValidationResult(StrictModel):
    valid: bool
    diagnostics: tuple[ValidationDiagnostic, ...] = ()


class DecidePhaseGateRecord(ContentAddressedModel):
    """Measured Decide exit-gate evaluation, not a capability claim."""

    hash_domain: ClassVar[str] = "study-decide-phase-gate-v1"
    phase: str = Field(pattern="^decide$")
    evaluation_number: int = Field(ge=1)
    status: str = Field(pattern="^(passed|blocked)$")
    decision_count: int = Field(ge=0)
    approved_decision_count: int = Field(ge=0)
    proposed_value_count: int = Field(ge=0)
    schema_valid: bool
    decision_ledger_hash: Hash | None = None
    study_profile_hash: Hash | None = None
    study_configuration_lock_hash: Hash | None = None
    unmet: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    evaluated_at: date
