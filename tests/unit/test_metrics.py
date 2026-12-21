from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from scbench.config.models import EffortClockSettings
from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    Hash,
    IntegerSemantics,
    LineClass,
    PropertyLevel,
    TaskOutcome,
    Tool,
    UtcInstant,
    VersionedRuleRef,
    content_hash,
)
from scbench.metrics import (
    BorrowAttribution,
    BorrowAttributionRules,
    DerivedMetricRecord,
    EffortStatus,
    TaskStartEvent,
    Track3Availability,
    Track3RunInput,
    VerifierInvocation,
    append_derived_metrics,
    derive_effort_proxies,
    derive_track2_metrics,
    derive_track3_results,
    derive_track4_metrics,
    derived_metric_is_stale,
)
from scbench.source.models import LineRecord
from scbench.ops import InMemoryOperationsStore
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    EffectiveRecord,
    InMemoryResultsStore,
    RecordType,
    original_value_hash,
)


def digest(label: str) -> Hash:
    return Hash.from_hex(content_hash("metrics-test-v1", label.encode()))


def instant(seconds: int) -> UtcInstant:
    return UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds))


def rule(label: str = "rule") -> VersionedRuleRef:
    return VersionedRuleRef(id=label, version="1", content_hash=digest(label))


def clock(start_event: str = "task-start") -> EffortClockSettings:
    return EffortClockSettings(
        start_event=start_event,
        end_event="milestone-commit-time",
        count_refused_requests=False,
        time_counting_rule=rule("elapsed-clock"),
    )


def invocation(
    *,
    sequence: int,
    start: int,
    end: int,
    commit: str,
    outcome: TaskOutcome | None = None,
    eligible: bool = True,
    frozen: object = ...,
    committer: int | None = None,
    corrections: tuple = (),
) -> VerifierInvocation:
    frozen_id = uuid4() if frozen is ... else frozen
    return VerifierInvocation(
        source_record_id=uuid4(),
        correction_ids=corrections,
        write_sequence=sequence,
        participant_id="P001",
        task_id="task",
        task_version="1",
        tool=Tool.CREUSOT,
        frozen_specification_id=frozen_id,
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        solution_commit=commit,
        started_at_utc=instant(start),
        ended_at_utc=instant(end),
        committer_timestamp_utc=instant(committer) if committer is not None else None,
        task_outcome=outcome,
        headline_eligible=eligible,
    )


def test_effort_proxy_counts_corrections_and_elapsed_boundary() -> None:
    frozen = uuid4()
    correction = uuid4()
    first = invocation(sequence=1, start=10, end=20, commit="a", frozen=frozen)
    milestone = invocation(
        sequence=2,
        start=30,
        end=40,
        commit="b",
        frozen=frozen,
        outcome=TaskOutcome.FULLY_VERIFIED,
        committer=30,
        corrections=(correction,),
    )
    start = TaskStartEvent(
        source_record_id=uuid4(),
        participant_id="P001",
        task_id="task",
        tool=Tool.CREUSOT,
        started_at_utc=instant(5),
    )

    result = derive_effort_proxies(
        (first, milestone),
        (start,),
        clock=clock(),
        configuration_version="config-1",
        configuration_hash=digest("config"),
        generated_at_utc=instant(100),
    )

    assert len(result.records) == 1
    metric = result.records[0]
    assert metric.applied_correction_ids == (correction,)
    assert metric.value.status == EffortStatus.REACHED
    assert metric.value.verifier_invocation_count == 2
    assert metric.value.iteration_count == 2
    assert metric.value.elapsed_time.milliseconds.value == 25_000
    assert metric.value.elapsed_time.committer_timestamp_utc == milestone.started_at_utc


def test_effort_proxy_keeps_counts_for_invalid_elapsed_order() -> None:
    frozen = uuid4()
    milestone = invocation(
        sequence=1,
        start=30,
        end=40,
        commit="a",
        frozen=frozen,
        outcome=TaskOutcome.FULLY_VERIFIED,
        committer=31,
    )
    start = TaskStartEvent(
        source_record_id=uuid4(), participant_id="P001", task_id="task",
        tool=Tool.CREUSOT, started_at_utc=instant(5),
    )
    metric = derive_effort_proxies(
        (milestone,), (start,), clock=clock(), configuration_version="1",
        configuration_hash=digest("config"), generated_at_utc=instant(100),
    ).records[0]

    assert metric.value.verifier_invocation_count == 1
    assert metric.value.iteration_count == 1
    assert metric.value.elapsed_time.milliseconds.reason_code == "committer-after-milestone-run-start"
    assert metric.value.elapsed_time.start_timestamp_utc == start.started_at_utc
    assert metric.value.elapsed_time.committer_timestamp_utc == instant(31)


def test_effort_ignores_invocations_without_frozen_specification() -> None:
    missing = invocation(sequence=1, start=1, end=2, commit="a", frozen=None)
    result = derive_effort_proxies(
        (missing,), (), clock=clock("first-verifier-invocation"),
        configuration_version="1", configuration_hash=digest("config"),
        generated_at_utc=instant(10),
    )
    assert result.records == ()
    assert result.ignored_invocation_ids_without_frozen_specification == (missing.source_record_id,)


def test_track2_ambiguous_matches_are_unattributed() -> None:
    source_id = uuid4()
    rules = BorrowAttributionRules(
        rule=rule("borrow"),
        goal_borrow_patterns=("borrow",),
        goal_non_borrow_patterns=("borrow",),
        line_borrow_classes=frozenset({LineClass.SPECIFICATION}),
        line_non_borrow_classes=frozenset({LineClass.SPECIFICATION}),
    )
    metric = derive_track2_metrics(
        ({"goal_id": "g1", "label": "borrow", "category": "assertion"},),
        (
            LineRecord(file="src/main.rs", line=1, final_class=LineClass.SPECIFICATION,
                       matches=(LineClass.SPECIFICATION,), ambiguous=False, defaulted=False,
                       origin="participant"),
        ),
        rules=rules, source_record_id=source_id, correction_ids=(), dimensions={"track": 2},
        configuration_version="1", configuration_hash=digest("config"),
        generated_at_utc=instant(1),
    )
    assert metric.value.unattributed_goal_count.value == 1
    assert metric.value.unattributed_annotation_count.value == 1
    assert {item.result for item in metric.value.attributions} == {BorrowAttribution.UNATTRIBUTED}


def test_track2_missing_rules_marks_all_counts_unavailable() -> None:
    metric = derive_track2_metrics(
        ({"goal_id": "g1"},), (), rules=None, source_record_id=uuid4(), correction_ids=(),
        dimensions={"track": 2}, configuration_version="1",
        configuration_hash=digest("config"), generated_at_utc=instant(1),
    )
    assert metric.value.borrow_goal_count.reason_code == "missing-borrow-attribution-rules"
    assert metric.value.unattributed_goal_count.state == "unavailable"


def test_track3_grouping_splits_integer_semantics_and_keeps_other_level_marker() -> None:
    base = dict(
        correction_ids=(), write_sequence=1, task_id="task", task_version="1",
        tool=Tool.CREUSOT, experimental_condition=ExperimentalCondition.CONTROLLED,
        headline_eligible=True, task_outcome=TaskOutcome.FULLY_VERIFIED,
        root_goals=({"category": "runtime check", "outcome": "proved"},), times={"wall": 10},
    )
    machine = Track3RunInput(
        source_record_id=uuid4(), property_level=PropertyLevel.AORTE,
        integer_semantics=IntegerSemantics.MACHINE, **base,
    )
    mathematical = Track3RunInput(
        source_record_id=uuid4(), property_level=PropertyLevel.AORTE,
        integer_semantics=IntegerSemantics.MATHEMATICAL, **{**base, "write_sequence": 2},
    )
    missing_key = (
        "task", "1", Tool.CREUSOT, ExperimentalCondition.CONTROLLED,
        PropertyLevel.FUNCTIONAL_CORRECTNESS, IntegerSemantics.MACHINE,
    )
    records = derive_track3_results(
        (machine, mathematical), expected_keys=(missing_key,), configuration_version="1",
        configuration_hash=digest("config"), generated_at_utc=instant(5),
    )
    assert len(records) == 3
    assert {record.dimensions["integer_semantics"] for record in records} == {"machine", "mathematical"}
    marker = next(record for record in records if record.dimensions["property_level"] == "functional correctness")
    assert marker.value.availability == Track3Availability.NO_ELIGIBLE_RUN
    assert all(len({record.dimensions["property_level"]}) == 1 for record in records)


def test_track4_zero_denominators_and_missing_aorte_set_are_unavailable() -> None:
    metric = derive_track4_metrics(
        (
            {"goal_id": "g1", "category": "runtime check", "outcome": "proved"},
            {"goal_id": "flow", "category": "flow", "outcome": "proved"},
        ),
        (),
        aorte_goal_set=None,
        source_record_id=uuid4(), correction_ids=(), dimensions={"track": 4},
        configuration_version="1", configuration_hash=digest("config"),
        generated_at_utc=instant(1),
    )
    assert all(
        entry.density_per_1000_executable_lines.value.reason_code
        == "zero-executable-line-denominator"
        for entry in metric.value.annotation_densities
    )
    runtime = metric.value.proved_by_category[0]
    assert runtime.total == 1
    assert runtime.proved_fraction.value.value == Decimal(1)
    assert metric.value.proved_for_aorte_set.proved_fraction.value.reason_code == "missing-aorte-goal-set"


def test_track4_missing_frozen_specification_makes_origin_densities_unavailable() -> None:
    lines = (
        LineRecord(
            file="src/main.rs", line=1, final_class=LineClass.EXECUTABLE_CODE,
            matches=(LineClass.EXECUTABLE_CODE,), ambiguous=False, defaulted=False,
        ),
        LineRecord(
            file="src/main.rs", line=2, final_class=LineClass.SPECIFICATION,
            matches=(LineClass.SPECIFICATION,), ambiguous=False, defaulted=False,
        ),
    )
    metric = derive_track4_metrics(
        (), lines, aorte_goal_set=frozenset({GoalCategory.RUNTIME_CHECK}),
        origin_available=False, source_record_id=uuid4(), correction_ids=(),
        dimensions={"track": 4}, configuration_version="1",
        configuration_hash=digest("config"), generated_at_utc=instant(1),
    )
    origins = [
        entry for entry in metric.value.annotation_densities
        if entry.subset.startswith("origin:")
    ]
    assert len(origins) == 2
    assert all(
        entry.density_per_1000_executable_lines.value.reason_code
        == "missing-frozen-specification-origin"
        for entry in origins
    )


def test_recalculation_appends_and_stale_detection_uses_correction_chain() -> None:
    store = InMemoryResultsStore()
    source_id = uuid4()
    correction_id = uuid4()
    effective = EffectiveRecord(
        original_record_id=source_id,
        original_payload={"value": 1}, effective_payload={"value": 2},
        original_values={"/value": 1}, correction_ids=(correction_id,),
    )
    metric = DerivedMetricRecord(
        metric_name="example", function_name="test", function_version="1",
        dimensions={}, value={"state": "value", "value": 2}, unit="items",
        unavailable_counts={}, source_record_ids=(source_id,),
        applied_correction_ids=(correction_id,), configuration_version="1",
        configuration_hash=digest("config"), selection_predicate="all",
        unit_of_observation="Run_Record", generated_at_utc=instant(1),
    )
    first = append_derived_metrics(store, (metric,))
    second = append_derived_metrics(store, (metric,))
    assert first[0].record_id != second[0].record_id
    assert len(store.records()) == 2
    assert not derived_metric_is_stale(
        metric, (effective,), configuration_version="1", configuration_hash=digest("config")
    )
    corrected_again = effective.model_copy(update={"correction_ids": (correction_id, uuid4())})
    assert derived_metric_is_stale(
        metric, (corrected_again,), configuration_version="1", configuration_hash=digest("config")
    )


def test_relevant_correction_enqueues_metric_recalculation() -> None:
    store = InMemoryResultsStore()
    operations = InMemoryOperationsStore()
    target = store.append(
        RecordType.RUN,
        "run-record-v1",
        {
            "configuration": {"version": "1", "content_hash": digest("config")},
            "metric_input": 1,
        },
        idempotency_key="run",
    )
    correction = CorrectionService(store, operations=operations).submit(
        CorrectionRecordPayload(
            target_record_id=target.record_id,
            changes=(
                CorrectionChange(
                    field="/metric_input",
                    original_value_hash=original_value_hash(1),
                    replacement=2,
                ),
            ),
            reason="collector correction",
            corrector="collector/2",
        ),
        idempotency_key="correction",
    )
    jobs = operations.derivations()
    assert len(jobs) == 1
    assert jobs[0].source_record_id == target.record_id
    assert jobs[0].correction_record_id == correction.record_id
    assert jobs[0].configuration_hash == digest("config").hex
