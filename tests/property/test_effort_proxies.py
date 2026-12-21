from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from hypothesis import given, strategies as st

from scbench.config.models import EffortClockSettings
from scbench.core import (
    ExperimentalCondition,
    Hash,
    PropertyLevel,
    TaskOutcome,
    Tool,
    UtcInstant,
    VersionedRuleRef,
    content_hash,
)
from scbench.metrics import EffortStatus, TaskStartEvent, VerifierInvocation, derive_effort_proxies

# Feature: spark-creusot-controlled-benchmark, Property 34: Effort Proxies select one milestone per complete dimension key
# **Validates: Requirements 24.2, 24.3, 24.4, 24.5, 24.6, 24.7**


def digest(label: str) -> Hash:
    return Hash.from_hex(content_hash("property-34-v1", label.encode()))


def at(seconds: int) -> UtcInstant:
    return UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds))


@given(
    st.lists(
        st.tuples(
            st.integers(min_value=1, max_value=1000),
            st.booleans(),
            st.booleans(),
            st.integers(min_value=0, max_value=8),
            st.integers(min_value=0, max_value=1),
        ),
        min_size=1,
        max_size=30,
    )
)
def test_effort_proxies_select_one_milestone_per_complete_key(
    history: list[tuple[int, bool, bool, int, int]],
) -> None:
    frozen = (UUID(int=1), UUID(int=2))
    invocations: list[VerifierInvocation] = []
    for sequence, (start, fully_verified, eligible, commit_index, key_index) in enumerate(history, 1):
        invocations.append(
            VerifierInvocation(
                source_record_id=UUID(int=1000 + sequence),
                write_sequence=sequence,
                participant_id="P001",
                task_id="task",
                task_version="1",
                tool=Tool.CREUSOT,
                frozen_specification_id=frozen[key_index],
                experimental_condition=ExperimentalCondition.CONTROLLED,
                property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
                solution_commit=f"commit-{commit_index}",
                started_at_utc=at(start),
                ended_at_utc=at(start + 1),
                committer_timestamp_utc=at(start),
                task_outcome=TaskOutcome.FULLY_VERIFIED if fully_verified else TaskOutcome.PARTIALLY_VERIFIED,
                headline_eligible=eligible,
            )
        )
    start_event = TaskStartEvent(
        source_record_id=UUID(int=999), participant_id="P001", task_id="task",
        tool=Tool.CREUSOT, started_at_utc=at(0),
    )
    clock = EffortClockSettings(
        start_event="task-start", end_event="milestone-commit-time",
        count_refused_requests=False,
        time_counting_rule=VersionedRuleRef(id="clock", version="1", content_hash=digest("clock")),
    )

    result = derive_effort_proxies(
        invocations, (start_event,), clock=clock, configuration_version="1",
        configuration_hash=digest("config"), generated_at_utc=at(2000),
    )

    present_keys = {item.frozen_specification_id for item in invocations}
    assert len(result.records) == len(present_keys)
    assert len({record.dimensions["frozen_specification_id"] for record in result.records}) == len(result.records)
    for record in result.records:
        key = UUID(record.dimensions["frozen_specification_id"])
        members = [item for item in invocations if item.frozen_specification_id == key]
        qualifying = [
            item for item in members
            if item.task_outcome == TaskOutcome.FULLY_VERIFIED and item.headline_eligible
        ]
        if qualifying:
            expected_milestone = min(qualifying, key=lambda item: (item.ended_at_utc.root, item.write_sequence))
            counted = [item for item in members if item.started_at_utc.root <= expected_milestone.started_at_utc.root]
            assert record.value.status == EffortStatus.REACHED
            assert record.value.milestone_run_record_id == expected_milestone.source_record_id
        else:
            counted = members
            assert record.value.status == EffortStatus.NOT_REACHED
            assert record.value.milestone_run_record_id is None
        assert record.value.verifier_invocation_count == len(counted)
        assert record.value.iteration_count == len({item.solution_commit for item in counted})
        assert set(record.source_record_ids).issuperset({item.source_record_id for item in counted})
