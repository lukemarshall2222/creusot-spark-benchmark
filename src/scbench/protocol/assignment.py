"""Assignments, counterbalancing reports, and Order Deviations."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable
from uuid import UUID

from pydantic import Field, model_validator

from scbench.config.models import CounterbalancingDesign
from scbench.core import Arm, ExclusionFlagReason, StrictModel, Tool, UtcInstant
from scbench.corpus.registry import ResultsStoreTaskRegistry, TaskResolutionError
from scbench.protocol.participants import ParticipantService
from scbench.store import RecordEnvelope, RecordType, ResultsStore, effective_record


class AssignedPair(StrictModel):
    task_id: str = Field(min_length=1)
    tool: Tool
    position: int = Field(ge=1)


class AssignmentRecord(StrictModel):
    participant_id: str = Field(min_length=1)
    pairs: tuple[AssignedPair, ...] = Field(min_length=1)
    assigned_at_utc: UtcInstant
    randomization_seed: int | None
    configuration_version: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_order(self) -> "AssignmentRecord":
        positions = [pair.position for pair in self.pairs]
        if len(positions) != len(set(positions)):
            raise ValueError("assignment positions must be unique")
        if sorted(positions) != list(range(1, len(positions) + 1)):
            raise ValueError("assignment positions must be consecutive from 1")
        keys = [(pair.task_id, pair.tool) for pair in self.pairs]
        if len(keys) != len(set(keys)):
            raise ValueError("the same Task and Tool pair cannot appear more than once")
        return self


class AssignmentValidationIssue(StrictModel):
    field: str
    code: str
    message: str


class AssignmentRejected(ValueError):
    def __init__(self, issues: tuple[AssignmentValidationIssue, ...]):
        self.issues = issues
        super().__init__("; ".join(f"{issue.field}: {issue.message}" for issue in issues))


class AssignmentCondition(StrictModel):
    exclusion_reason: ExclusionFlagReason | None = None
    participant_id: str
    task_id: str
    tool: Tool

    @property
    def unassigned(self) -> bool:
        return self.exclusion_reason == ExclusionFlagReason.UNASSIGNED_PARTICIPANT


class CounterbalancingCount(StrictModel):
    position: int = Field(ge=1)
    dimension: str
    value: str
    required_count: int = Field(ge=0)
    actual_count: int = Field(ge=0)


class CounterbalancingReport(StrictModel):
    performed: bool
    reason: str | None = None
    counts: tuple[CounterbalancingCount, ...] = ()
    imbalances: tuple[CounterbalancingCount, ...] = ()
    trigger: str

    @property
    def balanced(self) -> bool:
        return self.performed and not self.imbalances


class VerifierInvocation(StrictModel):
    invocation_id: UUID
    participant_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    tool: Tool
    invoked_at_utc: UtcInstant
    write_sequence: int = Field(ge=1)


class OrderDeviation(StrictModel):
    participant_id: str
    task_id: str
    tool: Tool
    assigned_position: int = Field(ge=1)
    actual_position: int = Field(ge=1)
    triggering_invocation_id: UUID
    invocation_utc: UtcInstant


class AssignmentService:
    def __init__(
        self,
        store: ResultsStore,
        corpus: ResultsStoreTaskRegistry,
        participants: ParticipantService,
    ) -> None:
        self.store = store
        self.corpus = corpus
        self.participants = participants

    def _records(self) -> tuple[tuple[RecordEnvelope[Any], AssignmentRecord], ...]:
        return tuple(
            (envelope, AssignmentRecord.model_validate(envelope.decoded_payload()))
            for envelope in self.store.records(RecordType.ASSIGNMENT)
        )

    def submit(
        self,
        submitted: AssignmentRecord | dict[str, object],
        *,
        idempotency_key: str,
    ) -> RecordEnvelope[Any]:
        try:
            candidate = AssignmentRecord.model_validate(submitted)
        except ValueError as error:
            raise AssignmentRejected(
                (AssignmentValidationIssue(field="$", code="invalid-assignment", message=str(error)),)
            ) from error
        issues: list[AssignmentValidationIssue] = []
        try:
            self.participants.effective_metadata(candidate.participant_id)
        except KeyError:
            issues.append(
                AssignmentValidationIssue(
                    field="participant_id",
                    code="unknown-participant",
                    message="Participant_Metadata record does not exist",
                )
            )
        for index, pair in enumerate(candidate.pairs):
            if not self.corpus.versions(pair.task_id):
                issues.append(
                    AssignmentValidationIssue(
                        field=f"pairs[{index}].task_id",
                        code="unknown-task",
                        message=f"Task {pair.task_id!r} is absent from the corpus",
                    )
                )
        if any(record.participant_id == candidate.participant_id for _, record in self._records()):
            issues.append(
                AssignmentValidationIssue(
                    field="participant_id",
                    code="duplicate-assignment",
                    message="Participant already has an Assignment_Record",
                )
            )
        if issues:
            raise AssignmentRejected(tuple(issues))
        return self.store.append(
            RecordType.ASSIGNMENT,
            "assignment-record-v1",
            candidate,
            idempotency_key=idempotency_key,
        )

    def effective_assignment(self, participant_id: str) -> AssignmentRecord | None:
        matches = [item for item in self._records() if item[1].participant_id == participant_id]
        if not matches:
            return None
        envelope, _ = max(matches, key=lambda item: item[0].write_sequence)
        return AssignmentRecord.model_validate(
            effective_record(self.store, envelope.record_id).effective_payload
        )

    def assignment_condition(
        self, participant_id: str, task_id: str, tool: Tool
    ) -> AssignmentCondition:
        assignment = self.effective_assignment(participant_id)
        assigned = assignment is not None and any(
            pair.task_id == task_id and pair.tool == tool for pair in assignment.pairs
        )
        return AssignmentCondition(
            exclusion_reason=None if assigned else ExclusionFlagReason.UNASSIGNED_PARTICIPANT,
            participant_id=participant_id,
            task_id=task_id,
            tool=tool,
        )

    def counterbalancing_report(
        self,
        design: CounterbalancingDesign | None,
        *,
        pilot_participant_ids: set[str] | frozenset[str],
        task_ids: Iterable[str] | None = None,
        trigger: str = "finalization",
    ) -> CounterbalancingReport:
        if design is None:
            return CounterbalancingReport(
                performed=False,
                reason="Experiment_Configuration declares no Counterbalancing_Design",
                trigger=trigger,
            )
        assignments: list[AssignmentRecord] = []
        for _, stored in self._records():
            if stored.participant_id in pilot_participant_ids:
                continue
            metadata = self.participants.effective_metadata(stored.participant_id)
            if metadata.arm == Arm.NOVICE:
                effective = self.effective_assignment(stored.participant_id)
                if effective is not None:
                    assignments.append(effective)
        max_position = max((len(item.pairs) for item in assignments), default=0)
        tasks = sorted(set(task_ids or ()) | {pair.task_id for item in assignments for pair in item.pairs})
        required = design.novice_participants_per_position
        task_counter = Counter((pair.position, pair.task_id) for item in assignments for pair in item.pairs)
        tool_counter = Counter((pair.position, pair.tool.value) for item in assignments for pair in item.pairs)
        counts: list[CounterbalancingCount] = []
        for position in range(1, max_position + 1):
            for task_id in tasks:
                counts.append(
                    CounterbalancingCount(
                        position=position,
                        dimension="task",
                        value=task_id,
                        required_count=required,
                        actual_count=task_counter[(position, task_id)],
                    )
                )
            for tool in Tool:
                counts.append(
                    CounterbalancingCount(
                        position=position,
                        dimension="tool",
                        value=tool.value,
                        required_count=required,
                        actual_count=tool_counter[(position, tool.value)],
                    )
                )
        return CounterbalancingReport(
            performed=True,
            counts=tuple(counts),
            imbalances=tuple(item for item in counts if item.actual_count != item.required_count),
            trigger=trigger,
        )

    def derive_order_deviations(
        self, invocations: Iterable[VerifierInvocation]
    ) -> tuple[RecordEnvelope[Any], ...]:
        """Append deviations from first invocation events in store order."""

        started: dict[str, set[tuple[str, Tool]]] = {}
        output: list[RecordEnvelope[Any]] = []
        seen_invocation_pairs: set[tuple[str, str, Tool]] = set()
        for invocation in sorted(invocations, key=lambda item: item.write_sequence):
            key = (invocation.participant_id, invocation.task_id, invocation.tool)
            if key in seen_invocation_pairs:
                continue
            seen_invocation_pairs.add(key)
            assignment = self.effective_assignment(invocation.participant_id)
            if assignment is None:
                continue
            pair = next(
                (
                    item
                    for item in assignment.pairs
                    if item.task_id == invocation.task_id and item.tool == invocation.tool
                ),
                None,
            )
            if pair is None:
                continue
            participant_started = started.setdefault(invocation.participant_id, set())
            earlier_missing = any(
                item.position < pair.position
                and (item.task_id, item.tool) not in participant_started
                for item in assignment.pairs
            )
            actual_position = len(participant_started) + 1
            if earlier_missing:
                deviation = OrderDeviation(
                    participant_id=invocation.participant_id,
                    task_id=invocation.task_id,
                    tool=invocation.tool,
                    assigned_position=pair.position,
                    actual_position=actual_position,
                    triggering_invocation_id=invocation.invocation_id,
                    invocation_utc=invocation.invoked_at_utc,
                )
                output.append(
                    self.store.append(
                        RecordType.ORDER_DEVIATION,
                        "order-deviation-v1",
                        deviation,
                        idempotency_key=f"order-deviation:{invocation.invocation_id}",
                    )
                )
            participant_started.add((pair.task_id, pair.tool))
        return tuple(output)
