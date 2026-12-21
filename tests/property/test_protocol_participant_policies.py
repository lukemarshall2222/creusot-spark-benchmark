from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from hypothesis import given, settings, strategies as st

from scbench.config.models import CounterbalancingDesign
from scbench.core import Tool, UtcInstant
from scbench.protocol import (
    AssignedPair,
    AssignmentRecord,
    AssignmentService,
    ParticipantService,
    PilotConfiguration,
    PilotService,
    VerifierInvocation,
)
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    InMemoryResultsStore,
    original_value_hash,
)
from tests.corpus_helpers import hash_data


NOW = UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))


class CorpusStub:
    def versions(self, task_id=None):  # type: ignore[no-untyped-def]
        values = (SimpleNamespace(task_id="task", version="1"),)
        return values if task_id in (None, "task") else ()


def participant() -> dict[str, object]:
    return {
        "participant_id": "P",
        "arm": "novice",
        "prior_experience": {
            "ada": 0,
            "spark": 0,
            "rust": 0,
            "creusot": 0,
            "other_verification_tools": {},
        },
        "training_hours_gnatprove": "0",
        "training_hours_creusot": "0",
        "develops_tools": (),
        "experience_scale_rule": {
            "id": "experience",
            "version": "1",
            "content_hash": hash_data("experience"),
        },
    }


# Feature: spark-creusot-controlled-benchmark, Property 33: Participant, assignment, order, and Pilot policies are deterministic
# **Validates: Requirements 36.4, 36.6, 37.2, 37.3, 37.4, 38.1, 38.2, 38.4, 38.5**
@settings(max_examples=100)
@given(
    gnat_hours=st.decimals(min_value=0, max_value=20, places=1, allow_nan=False, allow_infinity=False),
    creusot_hours=st.decimals(min_value=0, max_value=20, places=1, allow_nan=False, allow_infinity=False),
    tolerance=st.decimals(min_value=0, max_value=5, places=1, allow_nan=False, allow_infinity=False),
    assign_creusot=st.booleans(),
    invoke_second_first=st.booleans(),
    pilot=st.booleans(),
)
def test_participant_assignment_order_and_pilot_policies_are_deterministic(
    gnat_hours: Decimal,
    creusot_hours: Decimal,
    tolerance: Decimal,
    assign_creusot: bool,
    invoke_second_first: bool,
    pilot: bool,
) -> None:
    store = InMemoryResultsStore()
    participants = ParticipantService(store, experience_minimum=0, experience_maximum=4)
    envelope = participants.submit(participant(), idempotency_key="participant")
    corrections = CorrectionService(store)
    for field, value in (
        ("training_hours_gnatprove", gnat_hours),
        ("training_hours_creusot", creusot_hours),
    ):
        corrections.submit(
            CorrectionRecordPayload(
                target_record_id=envelope.record_id,
                changes=(
                    CorrectionChange(
                        field=f"/{field}",
                        original_value_hash=original_value_hash("0"),
                        replacement=str(value),
                    ),
                ),
                reason="generated corrected value",
                corrector="property-test",
            ),
            idempotency_key=f"correction-{field}",
        )
    unequal = participants.unequal_training_condition("P", tolerance)
    assert unequal.unequal == (abs(gnat_hours - creusot_hours) > tolerance)

    assignments = AssignmentService(store, CorpusStub(), participants)  # type: ignore[arg-type]
    pairs = [AssignedPair(task_id="task", tool=Tool.GNATPROVE, position=1)]
    if assign_creusot:
        pairs.append(AssignedPair(task_id="task", tool=Tool.CREUSOT, position=2))
    assignments.submit(
        AssignmentRecord(
            participant_id="P",
            pairs=tuple(pairs),
            assigned_at_utc=NOW,
            randomization_seed=None,
            configuration_version="v1",
        ),
        idempotency_key="assignment",
    )
    condition = assignments.assignment_condition("P", "task", Tool.CREUSOT)
    assert condition.unassigned == (not assign_creusot)

    deviations = ()
    if assign_creusot:
        ordered_tools = (
            (Tool.CREUSOT, Tool.GNATPROVE)
            if invoke_second_first
            else (Tool.GNATPROVE, Tool.CREUSOT)
        )
        invocations = tuple(
            VerifierInvocation(
                invocation_id=uuid4(),
                participant_id="P",
                task_id="task",
                tool=tool,
                invoked_at_utc=NOW,
                write_sequence=index,
            )
            for index, tool in enumerate(ordered_tools, 1)
        )
        deviations = assignments.derive_order_deviations(invocations)
        assert bool(deviations) == invoke_second_first

    design = CounterbalancingDesign(
        kind="custom",
        novice_participants_per_position=1,
        design_ref={"id": "design", "version": "1", "content_hash": hash_data("design")},
    )
    pilot_ids = {"P"} if pilot else set()
    first_report = assignments.counterbalancing_report(
        design, pilot_participant_ids=pilot_ids, task_ids={"task"}
    )
    second_report = assignments.counterbalancing_report(
        design, pilot_participant_ids=pilot_ids, task_ids={"task"}
    )
    assert first_report == second_report

    pilot_service = PilotService(
        (
            PilotConfiguration(
                configuration_version="v1",
                participant_ids=frozenset(pilot_ids),
            ),
        )
    )
    membership = pilot_service.run_membership(uuid4(), "v1", participant_id="P")
    assert membership.is_pilot == pilot
    assert pilot_service.include_in_report(membership, pilot_report=False) == (not pilot)
    assert pilot_service.include_in_report(membership, pilot_report=True) == pilot
