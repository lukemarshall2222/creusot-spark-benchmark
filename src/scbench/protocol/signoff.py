"""Specification-equivalence Sign-Offs and immutable Frozen Specifications."""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import Field, model_validator

from scbench.core import (
    ExclusionFlagReason,
    Hash,
    StrictModel,
    Tool,
    UtcInstant,
    VersionedRuleRef,
    canonical_payload_bytes,
    content_hash,
)
from scbench.corpus.registry import ResultsStoreTaskRegistry
from scbench.source import SpecificationAnalysis, SpecificationDiff
from scbench.source.models import FrozenSpecificationSnapshot
from scbench.store import RecordEnvelope, RecordType, ResultsStore


class ReviewerCommunity(StrEnum):
    SPARK = "SPARK"
    CREUSOT = "Creusot"


class ReviewDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class SignOffStatus(StrEnum):
    REJECTED = "rejected"
    INCOMPLETE = "incomplete"
    COMPLETE_APPROVING = "complete approving"


class VersionChangePolicy(StrEnum):
    NEW_SIGN_OFF_REQUIRED = "new-sign-off-required"
    EQUAL_HASH_ALLOWED = "equal-hash-allowed"


class ReviewerEntry(StrictModel):
    reviewer_id: str = Field(min_length=1)
    community: ReviewerCommunity
    decision: ReviewDecision


class SignedToolSpecification(StrictModel):
    specification_hash: Hash
    commit: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    tool_version: str = Field(min_length=1)
    extraction_rule: VersionedRuleRef


class SignOffSubmission(StrictModel):
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    neutral_specification_hash: Hash
    spark: SignedToolSpecification
    creusot: SignedToolSpecification
    reviewers: tuple[ReviewerEntry, ...] = Field(min_length=1)
    signed_at_utc: UtcInstant
    resolved_discrepancy_notes: str = ""


class SignOffRecord(SignOffSubmission):
    status: SignOffStatus


class FrozenSpecification(StrictModel):
    task_id: str
    task_version: str
    tool: Tool
    tool_version: str
    commit: str
    specification_hash: Hash
    extraction_rule: VersionedRuleRef
    element_merkle_map: dict[str, Hash]
    sign_off_id: UUID
    sign_off_write_sequence: int = Field(ge=1)

    def snapshot(self) -> FrozenSpecificationSnapshot:
        return FrozenSpecificationSnapshot(
            specification_hash=self.specification_hash,
            extraction_rule=self.extraction_rule,
            element_merkle_map=self.element_merkle_map,
        )


class HashMismatch(StrictModel):
    field: str
    stated: Hash
    computed: Hash


class SignOffRejected(ValueError):
    def __init__(self, issues: tuple[str | HashMismatch, ...]):
        self.issues = issues
        super().__init__("; ".join(str(issue) for issue in issues))


class SpecificationCommitResolver(Protocol):
    """Resolve and analyze one named immutable source commit."""

    def specification_at(
        self,
        tool: Tool,
        commit: str,
        extraction_rule: VersionedRuleRef,
    ) -> SpecificationAnalysis: ...


def neutral_specification_hash(neutral_specification: object) -> Hash:
    return Hash.from_hex(
        content_hash(
            "neutral-specification-v1",
            canonical_payload_bytes(neutral_specification),
        )
    )


def derive_sign_off_status(reviewers: tuple[ReviewerEntry, ...]) -> SignOffStatus:
    if any(entry.decision == ReviewDecision.REJECTED for entry in reviewers):
        return SignOffStatus.REJECTED
    approved = {
        entry.community
        for entry in reviewers
        if entry.decision == ReviewDecision.APPROVED
    }
    if approved != {ReviewerCommunity.SPARK, ReviewerCommunity.CREUSOT}:
        return SignOffStatus.INCOMPLETE
    return SignOffStatus.COMPLETE_APPROVING


class SignOffCondition(StrictModel):
    task_id: str
    task_version: str
    evaluated_before_write_sequence: int = Field(ge=1)
    complete_sign_off_id: UUID | None = None
    exclusion_reason: ExclusionFlagReason | None = None

    @property
    def unscored(self) -> bool:
        return self.exclusion_reason == ExclusionFlagReason.UNSCORED


class FrozenCheckResult(StrictModel):
    associated_frozen_specification_id: UUID | None = None
    sign_off_id: UUID | None = None
    exclusion_reason: ExclusionFlagReason | None = None
    run_specification_hash: Hash | None = None
    compared_frozen_specification_hash: Hash | None = None
    run_extraction_rule: VersionedRuleRef | None = None
    frozen_extraction_rule: VersionedRuleRef | None = None
    diff: SpecificationDiff | None = None
    reason: str | None = None


class SignOffService:
    def __init__(
        self,
        store: ResultsStore,
        corpus: ResultsStoreTaskRegistry,
        resolver: SpecificationCommitResolver,
        *,
        version_change_policy: VersionChangePolicy = VersionChangePolicy.NEW_SIGN_OFF_REQUIRED,
    ) -> None:
        self.store = store
        self.corpus = corpus
        self.resolver = resolver
        self.version_change_policy = version_change_policy

    def submit(
        self,
        submitted: SignOffSubmission | dict[str, object],
        *,
        idempotency_key: str,
    ) -> RecordEnvelope[object]:
        try:
            candidate = SignOffSubmission.model_validate(submitted)
        except ValueError as error:
            raise SignOffRejected((f"invalid Sign_Off: {error}",)) from error
        task = self.corpus.resolve_task_version(candidate.task_id, candidate.task_version)
        mismatches: list[HashMismatch] = []
        expected_neutral = neutral_specification_hash(task.neutral_specification)
        if candidate.neutral_specification_hash != expected_neutral:
            mismatches.append(
                HashMismatch(
                    field="neutral_specification_hash",
                    stated=candidate.neutral_specification_hash,
                    computed=expected_neutral,
                )
            )

        analyses: dict[Tool, SpecificationAnalysis] = {}
        for tool, signed in (
            (Tool.GNATPROVE, candidate.spark),
            (Tool.CREUSOT, candidate.creusot),
        ):
            analysis = self.resolver.specification_at(tool, signed.commit, signed.extraction_rule)
            analyses[tool] = analysis
            if analysis.specification_hash.state != "value" or analysis.specification_hash.value is None:
                raise SignOffRejected(
                    (f"{tool.value} specification could not be recomputed from commit {signed.commit}",)
                )
            if signed.specification_hash != analysis.specification_hash.value:
                mismatches.append(
                    HashMismatch(
                        field=f"{tool.value}.specification_hash",
                        stated=signed.specification_hash,
                        computed=analysis.specification_hash.value,
                    )
                )
        if mismatches:
            raise SignOffRejected(tuple(mismatches))

        record = SignOffRecord(
            **candidate.model_dump(mode="python"),
            status=derive_sign_off_status(candidate.reviewers),
        )
        envelope = self.store.append(
            RecordType.SIGN_OFF,
            "sign-off-v1",
            record,
            idempotency_key=idempotency_key,
        )
        if record.status == SignOffStatus.COMPLETE_APPROVING:
            for tool, signed in (
                (Tool.GNATPROVE, candidate.spark),
                (Tool.CREUSOT, candidate.creusot),
            ):
                frozen = FrozenSpecification(
                    task_id=candidate.task_id,
                    task_version=candidate.task_version,
                    tool=tool,
                    tool_version=signed.tool_version,
                    commit=signed.commit,
                    specification_hash=signed.specification_hash,
                    extraction_rule=signed.extraction_rule,
                    element_merkle_map=analyses[tool].element_merkle_map,
                    sign_off_id=envelope.record_id,
                    sign_off_write_sequence=envelope.write_sequence,
                )
                self.store.append(
                    RecordType.FROZEN_SPECIFICATION,
                    "frozen-specification-v1",
                    frozen,
                    idempotency_key=f"frozen:{envelope.record_id}:{tool.value}",
                )
        return envelope

    def sign_off_condition(
        self,
        task_id: str,
        task_version: str,
        *,
        run_request_write_sequence: int,
    ) -> SignOffCondition:
        """Return unscored evidence using only Sign-Offs present at request time."""

        complete: list[RecordEnvelope[object]] = []
        for envelope in self.store.records(RecordType.SIGN_OFF):
            if envelope.write_sequence >= run_request_write_sequence:
                continue
            record = SignOffRecord.model_validate(envelope.decoded_payload())
            if (
                record.task_id == task_id
                and record.task_version == task_version
                and record.status == SignOffStatus.COMPLETE_APPROVING
            ):
                complete.append(envelope)
        latest = max(complete, key=lambda item: item.write_sequence, default=None)
        return SignOffCondition(
            task_id=task_id,
            task_version=task_version,
            evaluated_before_write_sequence=run_request_write_sequence,
            complete_sign_off_id=latest.record_id if latest is not None else None,
            exclusion_reason=(
                None if latest is not None else ExclusionFlagReason.UNSCORED
            ),
        )

    def frozen_specifications(
        self, task_id: str, task_version: str, tool: Tool
    ) -> tuple[tuple[RecordEnvelope[object], FrozenSpecification], ...]:
        result: list[tuple[RecordEnvelope[object], FrozenSpecification]] = []
        for envelope in self.store.records(RecordType.FROZEN_SPECIFICATION):
            frozen = FrozenSpecification.model_validate(envelope.decoded_payload())
            if (
                frozen.task_id == task_id
                and frozen.task_version == task_version
                and frozen.tool == tool
            ):
                result.append((envelope, frozen))
        return tuple(result)

    def check_frozen_specification(
        self,
        *,
        task_id: str,
        task_version: str,
        tool: Tool,
        tool_version: str,
        analysis: SpecificationAnalysis,
        run_start_write_sequence: int,
        existing_association: FrozenCheckResult | None = None,
    ) -> FrozenCheckResult:
        """Associate once with the newest earlier eligible equal frozen hash."""

        if existing_association is not None:
            return existing_association
        previous = [
            item
            for item in self.frozen_specifications(task_id, task_version, tool)
            if item[0].write_sequence < run_start_write_sequence
        ]
        if not previous:
            return FrozenCheckResult(reason="no earlier Frozen_Specification")
        latest_envelope, latest = max(previous, key=lambda item: item[0].write_sequence)
        if analysis.specification_hash.state != "value" or analysis.specification_hash.value is None:
            return FrozenCheckResult(
                exclusion_reason=ExclusionFlagReason.INVALID_SPECIFICATION,
                compared_frozen_specification_hash=latest.specification_hash,
                run_extraction_rule=analysis.extraction_rule,
                frozen_extraction_rule=latest.extraction_rule,
                reason="Run Specification_Hash is missing",
            )

        def version_eligible(frozen: FrozenSpecification) -> bool:
            if self.version_change_policy == VersionChangePolicy.EQUAL_HASH_ALLOWED:
                return True
            return (
                frozen.tool_version == tool_version
                and analysis.extraction_rule == frozen.extraction_rule
            )

        matches = [
            item
            for item in previous
            if item[1].specification_hash == analysis.specification_hash.value
            and version_eligible(item[1])
        ]
        if matches:
            envelope, frozen = max(matches, key=lambda item: item[0].write_sequence)
            return FrozenCheckResult(
                associated_frozen_specification_id=envelope.record_id,
                sign_off_id=frozen.sign_off_id,
                run_specification_hash=analysis.specification_hash.value,
                run_extraction_rule=analysis.extraction_rule,
                frozen_extraction_rule=frozen.extraction_rule,
            )

        current = analysis.element_merkle_map
        old = latest.element_merkle_map
        diff = SpecificationDiff(
            added=tuple(sorted(current.keys() - old.keys())),
            removed=tuple(sorted(old.keys() - current.keys())),
            modified=tuple(
                sorted(key for key in current.keys() & old.keys() if current[key] != old[key])
            ),
        )
        reason = "no equal earlier Frozen_Specification"
        if not version_eligible(latest):
            reason = "Tool or extraction-rule version requires a new Sign_Off"
        return FrozenCheckResult(
            exclusion_reason=ExclusionFlagReason.INVALID_SPECIFICATION,
            run_specification_hash=analysis.specification_hash.value,
            compared_frozen_specification_hash=latest.specification_hash,
            run_extraction_rule=analysis.extraction_rule,
            frozen_extraction_rule=latest.extraction_rule,
            diff=diff,
            reason=reason,
        )
