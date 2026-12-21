"""Correction-aware Effort_Proxy derivation for participant Runs."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field

from scbench.config.models import EffortClockSettings
from scbench.core import (
    ExperimentalCondition,
    Hash,
    PropertyLevel,
    StrictModel,
    TaskOutcome,
    Tool,
    Unavailable,
    UtcInstant,
)
from scbench.metrics.framework import DerivedMetricRecord
from scbench.run.models import RequesterKind, RunRecord
from scbench.store import RecordType, ResultsStore, effective_record

EFFORT_FUNCTION_VERSION = "effort-proxy-v1"


class EffortStatus(StrEnum):
    REACHED = "reached"
    NOT_REACHED = "not reached"


class EffortDimensionKey(StrictModel):
    participant_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    tool: Tool
    frozen_specification_id: UUID
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel

    def tuple_key(self) -> tuple[Any, ...]:
        return (
            self.participant_id,
            self.task_id,
            self.task_version,
            self.tool,
            self.frozen_specification_id,
            self.experimental_condition,
            self.property_level,
        )


class VerifierInvocation(StrictModel):
    source_record_id: UUID
    correction_ids: tuple[UUID, ...] = ()
    write_sequence: int = Field(ge=1)
    participant_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    tool: Tool
    frozen_specification_id: UUID | None
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    solution_commit: str = Field(min_length=1)
    started_at_utc: UtcInstant
    ended_at_utc: UtcInstant
    committer_timestamp_utc: UtcInstant | None = None
    task_outcome: TaskOutcome | None = None
    headline_eligible: bool

    def dimension_key(self) -> EffortDimensionKey | None:
        if self.frozen_specification_id is None:
            return None
        return EffortDimensionKey(
            participant_id=self.participant_id,
            task_id=self.task_id,
            task_version=self.task_version,
            tool=self.tool,
            frozen_specification_id=self.frozen_specification_id,
            experimental_condition=self.experimental_condition,
            property_level=self.property_level,
        )


class TaskStartEvent(StrictModel):
    source_record_id: UUID
    correction_ids: tuple[UUID, ...] = ()
    participant_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    tool: Tool
    started_at_utc: UtcInstant


class ElapsedEffort(StrictModel):
    milliseconds: Unavailable[int]
    start_timestamp_utc: UtcInstant | None
    committer_timestamp_utc: UtcInstant | None
    milestone_run_start_timestamp_utc: UtcInstant
    time_counting_rule_id: str
    time_counting_rule_version: str


class EffortProxyValue(StrictModel):
    status: EffortStatus
    milestone_run_record_id: UUID | None
    verifier_invocation_count: int = Field(ge=0)
    iteration_count: int = Field(ge=0)
    elapsed_time: ElapsedEffort | None = None


class EffortDerivationResult(StrictModel):
    records: tuple[DerivedMetricRecord, ...]
    ignored_invocation_ids_without_frozen_specification: tuple[UUID, ...]


def _instant_ms(value: UtcInstant) -> int:
    return int(value.root.timestamp() * 1_000)


def _elapsed(
    milestone: VerifierInvocation,
    start: UtcInstant | None,
    clock: EffortClockSettings,
    counter: Callable[[datetime, datetime], int] | None,
) -> ElapsedEffort:
    commit = milestone.committer_timestamp_utc
    if start is None:
        measured = Unavailable[int].unavailable("missing-effort-clock-start")
    elif commit is None:
        measured = Unavailable[int].unavailable("missing-committer-timestamp")
    elif commit.root < start.root:
        measured = Unavailable[int].unavailable(
            "committer-before-effort-start",
            f"committer={commit}; effort_start={start}",
        )
    elif commit.root > milestone.started_at_utc.root:
        measured = Unavailable[int].unavailable(
            "committer-after-milestone-run-start",
            f"committer={commit}; milestone_start={milestone.started_at_utc}",
        )
    else:
        milliseconds = (
            counter(start.root, commit.root)
            if counter is not None
            else _instant_ms(commit) - _instant_ms(start)
        )
        if milliseconds < 0:
            measured = Unavailable[int].unavailable("invalid-time-counting-rule-result")
        else:
            measured = Unavailable.with_value(milliseconds)
    return ElapsedEffort(
        milliseconds=measured,
        start_timestamp_utc=start,
        committer_timestamp_utc=commit,
        milestone_run_start_timestamp_utc=milestone.started_at_utc,
        time_counting_rule_id=clock.time_counting_rule.id,
        time_counting_rule_version=clock.time_counting_rule.version,
    )


def derive_effort_proxies(
    invocations: Iterable[VerifierInvocation],
    task_starts: Iterable[TaskStartEvent],
    *,
    clock: EffortClockSettings,
    configuration_version: str,
    configuration_hash: Hash,
    generated_at_utc: UtcInstant,
    elapsed_counter: Callable[[datetime, datetime], int] | None = None,
) -> EffortDerivationResult:
    """Derive one reached/not-reached view for each complete dimension key.

    Milestones are selected by the earliest end timestamp, then immutable write
    sequence. Counts use invocations whose start is no later than the milestone
    start, as Requirement 24.3 specifies.
    """

    grouped: dict[tuple[Any, ...], list[VerifierInvocation]] = {}
    ignored: list[UUID] = []
    for invocation in invocations:
        key = invocation.dimension_key()
        if key is None:
            ignored.append(invocation.source_record_id)
            continue
        grouped.setdefault(key.tuple_key(), []).append(invocation)

    earliest_starts: dict[tuple[str, str, Tool], TaskStartEvent] = {}
    for event in task_starts:
        key = (event.participant_id, event.task_id, event.tool)
        previous = earliest_starts.get(key)
        if previous is None or event.started_at_utc.root < previous.started_at_utc.root:
            earliest_starts[key] = event

    output: list[DerivedMetricRecord] = []
    for values in grouped.values():
        values.sort(key=lambda item: (item.started_at_utc.root, item.write_sequence))
        key = values[0].dimension_key()
        assert key is not None
        qualifying = [
            item
            for item in values
            if item.task_outcome == TaskOutcome.FULLY_VERIFIED and item.headline_eligible
        ]
        milestone = min(
            qualifying,
            key=lambda item: (item.ended_at_utc.root, item.write_sequence),
            default=None,
        )
        if milestone is None:
            counted = values
        else:
            counted = [
                item
                for item in values
                if item.started_at_utc.root <= milestone.started_at_utc.root
            ]
        invocation_count = len(counted)
        iteration_count = len({item.solution_commit for item in counted})
        source_ids = [item.source_record_id for item in counted]
        correction_ids = [correction for item in counted for correction in item.correction_ids]
        elapsed: ElapsedEffort | None = None
        if milestone is None:
            value = EffortProxyValue(
                status=EffortStatus.NOT_REACHED,
                milestone_run_record_id=None,
                verifier_invocation_count=invocation_count,
                iteration_count=iteration_count,
            )
        else:
            start_event: TaskStartEvent | None = None
            if clock.start_event == "task-start":
                start_event = earliest_starts.get((key.participant_id, key.task_id, key.tool))
                start = start_event.started_at_utc if start_event is not None else None
            else:
                start = min(values, key=lambda item: item.started_at_utc.root).started_at_utc
            if start_event is not None:
                source_ids.append(start_event.source_record_id)
                correction_ids.extend(start_event.correction_ids)
            elapsed = _elapsed(milestone, start, clock, elapsed_counter)
            value = EffortProxyValue(
                status=EffortStatus.REACHED,
                milestone_run_record_id=milestone.source_record_id,
                verifier_invocation_count=invocation_count,
                iteration_count=iteration_count,
                elapsed_time=elapsed,
            )
        output.append(
            DerivedMetricRecord(
                metric_name="effort_proxy",
                function_name="derive_effort_proxies",
                function_version=EFFORT_FUNCTION_VERSION,
                dimensions={
                    "participant_id": key.participant_id,
                    "task_id": key.task_id,
                    "task_version": key.task_version,
                    "tool": key.tool.value,
                    "frozen_specification_id": str(key.frozen_specification_id),
                    "experimental_condition": key.experimental_condition.value,
                    "property_level": key.property_level.value,
                },
                value=value,
                unit="invocations, iterations, milliseconds",
                unavailable_counts={
                    "elapsed_time": int(
                        elapsed is not None and elapsed.milliseconds.state != "value"
                    )
                },
                source_record_ids=tuple(dict.fromkeys(source_ids)),
                applied_correction_ids=tuple(dict.fromkeys(correction_ids)),
                configuration_version=configuration_version,
                configuration_hash=configuration_hash,
                selection_predicate=(
                    "participant requester; complete dimension key; milestone is earliest "
                    "fully verified Headline_Eligible invocation by end time"
                ),
                unit_of_observation=(
                    "Participant × Task version × Tool × Frozen Specification × "
                    "Experimental Condition × Property Level"
                ),
                generated_at_utc=generated_at_utc,
            )
        )
    output.sort(key=lambda record: tuple(str(value) for value in record.dimensions.values()))
    return EffortDerivationResult(
        records=tuple(output),
        ignored_invocation_ids_without_frozen_specification=tuple(ignored),
    )


def verifier_invocations_from_store(store: ResultsStore) -> tuple[VerifierInvocation, ...]:
    """Materialize the participant invocation stream from effective Run records."""

    invocations: list[VerifierInvocation] = []
    for envelope in store.records(RecordType.RUN):
        effective = effective_record(store, envelope.record_id)
        run = RunRecord.model_validate(effective.effective_payload)
        requester = run.request.requester
        if requester is None or requester.kind != RequesterKind.PARTICIPANT:
            continue
        invocations.append(
            VerifierInvocation(
                source_record_id=envelope.record_id,
                correction_ids=effective.correction_ids,
                write_sequence=envelope.write_sequence,
                participant_id=requester.identifier,
                task_id=run.task_version.task_id,
                task_version=run.task_version.version,
                tool=run.tool,
                frozen_specification_id=run.frozen_specification_id,
                experimental_condition=run.experimental_condition,
                property_level=run.property_level,
                solution_commit=run.solution_commit,
                started_at_utc=run.execution_evidence.started_at,
                ended_at_utc=run.execution_evidence.ended_at,
                committer_timestamp_utc=run.solution_committer_timestamp_utc,
                task_outcome=run.task_outcome,
                headline_eligible=not run.exclusion_flags,
            )
        )
    return tuple(invocations)


def task_start_events_from_store(store: ResultsStore) -> tuple[TaskStartEvent, ...]:
    """Materialize corrected task-start events; derivation chooses the earliest."""

    events: list[TaskStartEvent] = []
    for envelope in store.records(RecordType.TASK_START):
        effective = effective_record(store, envelope.record_id)
        payload = effective.effective_payload
        events.append(
            TaskStartEvent(
                source_record_id=envelope.record_id,
                correction_ids=effective.correction_ids,
                participant_id=payload["participant_id"],
                task_id=payload["task_id"],
                tool=payload["tool"],
                started_at_utc=payload["started_at_utc"],
            )
        )
    return tuple(events)
