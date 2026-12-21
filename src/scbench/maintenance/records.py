"""Immutable Change_Request definitions and application progress values."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import ConfigDict, Field, ValidationError, model_validator

from scbench.core import (
    ExperimentalCondition,
    PropertyLevel,
    StrictModel,
    Tool,
    UtcInstant,
)
from scbench.corpus.models import TaskVersionReference, TestVector
from scbench.store import RecordEnvelope, RecordType, ResultsStore

CHANGE_REQUEST_SCHEMA_VERSION = "change-request-record-v1"
CHANGE_REQUEST_APPLICATION_METRIC = "change_request_application"


class NeutralSpecificationChange(StrictModel):
    """A changed specification payload or an explicit unchanged statement."""

    kind: Literal["changed", "unchanged"]
    description: str = Field(min_length=1)
    neutral_specification: Any | None = None

    @model_validator(mode="after")
    def validate_marker(self) -> Self:
        if self.kind == "changed" and self.neutral_specification is None:
            raise ValueError("changed Neutral_Specification requires its post-change value")
        if self.kind == "unchanged" and self.neutral_specification is not None:
            raise ValueError("unchanged Neutral_Specification cannot carry a changed value")
        return self

    @property
    def changed(self) -> bool:
        return self.kind == "changed"


class ChangeRequestRecord(StrictModel):
    """One immutable, versioned, tool-independent maintenance request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    change_request_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    series_id: str = Field(min_length=1)
    source_task: TaskVersionReference
    position: int = Field(gt=0)
    description: str = Field(min_length=1)
    neutral_specification_change: NeutralSpecificationChange
    post_change_test_vectors: tuple[TestVector, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_test_vectors(self) -> Self:
        identifiers = [item.test_vector_id for item in self.post_change_test_vectors]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("post-change Test_Vector IDs must be unique")
        return self


class ChangeRequestValidationIssue(StrictModel):
    field: str
    message: str


class ChangeRequestRejected(ValueError):
    def __init__(self, issues: tuple[ChangeRequestValidationIssue, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(f"{item.field}: {item.message}" for item in issues))


class ChangeRequestRegistry:
    """Validate definitions and append them to the existing Results_Store type."""

    def __init__(self, store: ResultsStore, task_resolver: Any | None = None) -> None:
        self.store = store
        self.task_resolver = task_resolver

    def register(
        self,
        submitted: ChangeRequestRecord | dict[str, Any],
        *,
        idempotency_key: str,
    ) -> RecordEnvelope[Any]:
        try:
            candidate = ChangeRequestRecord.model_validate(submitted)
        except ValidationError as error:
            issues = tuple(
                ChangeRequestValidationIssue(
                    field=".".join(str(part) for part in item["loc"]),
                    message=item["msg"],
                )
                for item in error.errors()
            )
            raise ChangeRequestRejected(issues) from error

        issues: list[ChangeRequestValidationIssue] = []
        if self.task_resolver is not None:
            try:
                self.task_resolver.resolve_task_version(
                    candidate.source_task.task_id, candidate.source_task.version
                )
            except KeyError:
                issues.append(
                    ChangeRequestValidationIssue(
                        field="source_task",
                        message=(
                            f"unknown source Task {candidate.source_task.task_id!r} "
                            f"version {candidate.source_task.version!r}"
                        ),
                    )
                )
        for envelope in self.store.records(RecordType.CHANGE_REQUEST):
            stored = ChangeRequestRecord.model_validate(envelope.decoded_payload())
            if (
                stored.series_id == candidate.series_id
                and stored.position == candidate.position
                and stored.change_request_id != candidate.change_request_id
            ):
                issues.append(
                    ChangeRequestValidationIssue(
                        field="position",
                        message=(
                            f"series {candidate.series_id!r} position {candidate.position} "
                            f"already contains Change_Request {stored.change_request_id!r}"
                        ),
                    )
                )
            if (
                stored.change_request_id == candidate.change_request_id
                and stored.version == candidate.version
                and stored != candidate
            ):
                issues.append(
                    ChangeRequestValidationIssue(
                        field="version",
                        message="Change_Request ID and version already identify different content",
                    )
                )
        if issues:
            raise ChangeRequestRejected(tuple(issues))
        return self.store.append(
            RecordType.CHANGE_REQUEST,
            CHANGE_REQUEST_SCHEMA_VERSION,
            candidate,
            idempotency_key=idempotency_key,
        )

    def series(self, series_id: str) -> tuple[tuple[RecordEnvelope[Any], ChangeRequestRecord], ...]:
        values: list[tuple[RecordEnvelope[Any], ChangeRequestRecord]] = []
        for envelope in self.store.records(RecordType.CHANGE_REQUEST):
            record = ChangeRequestRecord.model_validate(envelope.decoded_payload())
            if record.series_id == series_id:
                values.append((envelope, record))
        values.sort(key=lambda item: (item[1].position, item[0].write_sequence))
        return tuple(values)


class RepairScoring(StrEnum):
    SCORED = "scored"
    UNSCORED = "unscored"


class ApplicationStatus(StrEnum):
    POST_CHANGE_ACCEPTED = "post-change-accepted"
    REPAIR_IN_PROGRESS = "repair-in-progress"
    REPAIRED = "repaired"
    UNREPAIRED = "unrepaired"


class ChangeRequestApplication(StrictModel):
    """Value stored inside a DerivedMetricRecord, never as a new record type."""

    change_request_record_id: UUID
    change_request_id: str
    change_request_version: str
    series_id: str
    position: int = Field(gt=0)
    tool: Tool
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    participant_id: str = Field(min_length=1)
    pre_change_commit: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    pre_change_run_record_id: UUID
    post_change_commit: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    post_change_recorded_at_utc: UtcInstant
    post_change_run_record_id: UUID | None = None
    repaired_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40,64}$")
    repaired_run_record_id: UUID | None = None
    scoring: RepairScoring
    scoring_reason: str | None = None
    status: ApplicationStatus

    @model_validator(mode="after")
    def consistent_scoring_and_repair(self) -> Self:
        if self.scoring == RepairScoring.UNSCORED and not self.scoring_reason:
            raise ValueError("an unscored Repair requires a reason")
        if self.status == ApplicationStatus.REPAIRED:
            if self.repaired_commit is None or self.repaired_run_record_id is None:
                raise ValueError("repaired status requires repaired commit and Run")
        elif self.repaired_commit is not None or self.repaired_run_record_id is not None:
            raise ValueError("only repaired status may carry a repaired commit and Run")
        return self
