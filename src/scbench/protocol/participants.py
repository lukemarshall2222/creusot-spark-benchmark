"""Strict anonymized Participant Metadata and unequal-training evidence."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import Field, field_validator, model_validator

from scbench.core import Arm, ExclusionFlagReason, StrictModel, Tool, VersionedRuleRef
from scbench.store import RecordEnvelope, RecordType, ResultsStore, effective_record


class PriorExperience(StrictModel):
    ada: int
    spark: int
    rust: int
    creusot: int
    other_verification_tools: dict[str, int] = Field(default_factory=dict)


class ParticipantMetadata(StrictModel):
    participant_id: str = Field(min_length=1)
    arm: Arm
    prior_experience: PriorExperience
    training_hours_gnatprove: Decimal
    training_hours_creusot: Decimal
    develops_tools: tuple[Tool, ...] = ()
    experience_scale_rule: VersionedRuleRef

    @field_validator("training_hours_gnatprove", "training_hours_creusot")
    @classmethod
    def nonnegative_finite_hours(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0:
            raise ValueError("training hours must be a finite number greater than or equal to 0")
        return value

    @model_validator(mode="after")
    def expert_developer_field(self) -> "ParticipantMetadata":
        if self.arm == Arm.NOVICE and self.develops_tools:
            raise ValueError("only expert Participants may name a Tool they develop")
        if len(self.develops_tools) != len(set(self.develops_tools)):
            raise ValueError("develops_tools cannot contain duplicates")
        return self


class ParticipantValidationIssue(StrictModel):
    field: str
    code: str
    message: str
    submitted_value: Any | None = None


class ParticipantMetadataRejected(ValueError):
    def __init__(self, issues: tuple[ParticipantValidationIssue, ...]):
        self.issues = issues
        super().__init__("; ".join(f"{issue.field}: {issue.message}" for issue in issues))


class UnequalTrainingEvidence(StrictModel):
    exclusion_reason: ExclusionFlagReason | None = None
    participant_id: str
    training_hours_gnatprove: Decimal
    training_hours_creusot: Decimal
    tolerance: Decimal

    @property
    def unequal(self) -> bool:
        return self.exclusion_reason == ExclusionFlagReason.UNEQUAL_TRAINING


def _validation_issues(error: ValueError) -> tuple[ParticipantValidationIssue, ...]:
    details = getattr(error, "errors", lambda: [])()
    issues: list[ParticipantValidationIssue] = []
    for detail in details:
        location = ".".join(str(item) for item in detail.get("loc", ())) or "$"
        code = str(detail.get("type", "invalid"))
        # Unknown-field values are deliberately omitted from diagnostics.
        value = None if code == "extra_forbidden" else detail.get("input")
        issues.append(
            ParticipantValidationIssue(
                field=location,
                code=code,
                message=str(detail.get("msg", error)),
                submitted_value=value,
            )
        )
    if not issues:
        issues.append(ParticipantValidationIssue(field="$", code="invalid", message=str(error)))
    return tuple(issues)


class ParticipantService:
    def __init__(
        self,
        store: ResultsStore,
        *,
        experience_minimum: int,
        experience_maximum: int,
    ) -> None:
        if experience_maximum < experience_minimum:
            raise ValueError("experience maximum cannot be below minimum")
        self.store = store
        self.experience_minimum = experience_minimum
        self.experience_maximum = experience_maximum

    def _records(self) -> tuple[tuple[RecordEnvelope[Any], ParticipantMetadata], ...]:
        return tuple(
            (envelope, ParticipantMetadata.model_validate(envelope.decoded_payload()))
            for envelope in self.store.records(RecordType.PARTICIPANT_METADATA)
        )

    def submit(
        self,
        submitted: ParticipantMetadata | dict[str, object],
        *,
        idempotency_key: str,
    ) -> RecordEnvelope[Any]:
        try:
            candidate = ParticipantMetadata.model_validate(submitted)
        except ValueError as error:
            raise ParticipantMetadataRejected(_validation_issues(error)) from error
        values = {
            "prior_experience.ada": candidate.prior_experience.ada,
            "prior_experience.spark": candidate.prior_experience.spark,
            "prior_experience.rust": candidate.prior_experience.rust,
            "prior_experience.creusot": candidate.prior_experience.creusot,
            **{
                f"prior_experience.other_verification_tools.{name}": value
                for name, value in candidate.prior_experience.other_verification_tools.items()
            },
        }
        issues = tuple(
            ParticipantValidationIssue(
                field=field,
                code="outside-experience-scale",
                message=(
                    f"experience must be between {self.experience_minimum} "
                    f"and {self.experience_maximum}"
                ),
                submitted_value=value,
            )
            for field, value in values.items()
            if isinstance(value, bool)
            or not self.experience_minimum <= value <= self.experience_maximum
        )
        if issues:
            raise ParticipantMetadataRejected(issues)
        if any(record.participant_id == candidate.participant_id for _, record in self._records()):
            raise ParticipantMetadataRejected(
                (
                    ParticipantValidationIssue(
                        field="participant_id",
                        code="duplicate-participant-id",
                        message="anonymized Participant ID is already stored",
                        submitted_value=candidate.participant_id,
                    ),
                )
            )
        return self.store.append(
            RecordType.PARTICIPANT_METADATA,
            "participant-metadata-v1",
            candidate,
            idempotency_key=idempotency_key,
        )

    def effective_metadata(self, participant_id: str) -> ParticipantMetadata:
        matches = [item for item in self._records() if item[1].participant_id == participant_id]
        if not matches:
            raise KeyError(f"unknown Participant {participant_id!r}")
        envelope, _ = matches[0]
        return ParticipantMetadata.model_validate(
            effective_record(self.store, envelope.record_id).effective_payload
        )

    def unequal_training_condition(
        self, participant_id: str, tolerance: Decimal | str | int | float
    ) -> UnequalTrainingEvidence:
        metadata = self.effective_metadata(participant_id)
        limit = Decimal(str(tolerance))
        if not limit.is_finite() or limit < 0:
            raise ValueError("training-hour tolerance must be finite and nonnegative")
        unequal = (
            metadata.arm == Arm.NOVICE
            and abs(metadata.training_hours_gnatprove - metadata.training_hours_creusot) > limit
        )
        return UnequalTrainingEvidence(
            exclusion_reason=ExclusionFlagReason.UNEQUAL_TRAINING if unequal else None,
            participant_id=participant_id,
            training_hours_gnatprove=metadata.training_hours_gnatprove,
            training_hours_creusot=metadata.training_hours_creusot,
            tolerance=limit,
        )
