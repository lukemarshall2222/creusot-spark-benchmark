from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from scbench.adapters.fake import FakeToolAdapter
from scbench.config.models import CounterbalancingDesign
from scbench.core import Expressibility, Tool, Track, UtcInstant, VersionedRuleRef, content_hash
from scbench.corpus import InMemoryTaskRegistry
from scbench.protocol import (
    AssignedPair,
    AssignmentRecord,
    AssignmentRejected,
    AssignmentService,
    ExpressibilityJudgment,
    ExpressibilityJudgmentRejected,
    ExpressibilityService,
    ParticipantMetadataRejected,
    ParticipantService,
    PilotConfiguration,
    PilotService,
    ReviewDecision,
    ReviewerCommunity,
    ReviewerEntry,
    SignOffRejected,
    SignOffService,
    SignOffStatus,
    SignOffSubmission,
    SignedToolSpecification,
    VerifierInvocation,
    neutral_specification_hash,
)
from scbench.source import SpecificationExtractionRules, analyze_specification
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    InMemoryResultsStore,
    RecordType,
    original_value_hash,
)
from tests.corpus_helpers import hash_data, make_configuration, task_data


NOW = UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))
COMMIT_A = "a" * 40
COMMIT_B = "b" * 40
COMMIT_C = "c" * 40


def rule(version: str = "1") -> VersionedRuleRef:
    return VersionedRuleRef(
        id="spec-rule",
        version=version,
        content_hash=hash_data(f"rule-{version}"),
    )


def setup_corpus(*, track: Track = Track.SHARED_ALGORITHMS):
    store = InMemoryResultsStore()
    corpus = InMemoryTaskRegistry(store=store)
    config = make_configuration()
    task = corpus.register_task(task_data(track=track), config)
    return store, corpus, task


class CommitResolver:
    def __init__(self, sources: dict[tuple[Tool, str], dict[str, str]]) -> None:
        self.sources = sources

    def specification_at(self, tool, commit, extraction_rule):  # type: ignore[no-untyped-def]
        return analyze_specification(
            FakeToolAdapter(),
            self.sources[(tool, commit)],
            SpecificationExtractionRules(rule=extraction_rule),
        )


def signed(analysis, commit: str, *, version: str = "1", rule_version: str = "1"):
    return SignedToolSpecification(
        specification_hash=analysis.specification_hash.value,
        commit=commit,
        tool_version=version,
        extraction_rule=rule(rule_version),
    )


def complete_submission(task, resolver: CommitResolver) -> SignOffSubmission:
    spark = resolver.specification_at(Tool.GNATPROVE, COMMIT_A, rule())
    creusot = resolver.specification_at(Tool.CREUSOT, COMMIT_B, rule())
    return SignOffSubmission(
        task_id=task.task_id,
        task_version=task.version,
        neutral_specification_hash=neutral_specification_hash(task.neutral_specification),
        spark=signed(spark, COMMIT_A),
        creusot=signed(creusot, COMMIT_B),
        reviewers=(
            ReviewerEntry(
                reviewer_id="spark-reviewer",
                community=ReviewerCommunity.SPARK,
                decision=ReviewDecision.APPROVED,
            ),
            ReviewerEntry(
                reviewer_id="creusot-reviewer",
                community=ReviewerCommunity.CREUSOT,
                decision=ReviewDecision.APPROVED,
            ),
        ),
        signed_at_utc=NOW,
    )


def participant_data(participant_id: str = "P1", *, arm: str = "novice") -> dict[str, object]:
    return {
        "participant_id": participant_id,
        "arm": arm,
        "prior_experience": {
            "ada": 1,
            "spark": 1,
            "rust": 1,
            "creusot": 1,
            "other_verification_tools": {},
        },
        "training_hours_gnatprove": "1",
        "training_hours_creusot": "1",
        "develops_tools": (),
        "experience_scale_rule": {
            "id": "experience",
            "version": "1",
            "content_hash": hash_data("experience"),
        },
    }


def judgment_data(*, value: str = "expressible", tool: Tool = Tool.GNATPROVE, version: str = "1") -> dict[str, object]:
    unexpressed = () if value == "expressible" else ("shared counter",)
    covered = ("safety",) if value == "partially expressible" else ()
    return {
        "task_id": "task",
        "task_version": "1",
        "tool": tool,
        "tool_version": version,
        "expressibility": value,
        "unexpressed_constructs_or_properties": unexpressed,
        "covered_neutral_specification_parts": covered,
        "rationale_category": "language-model",
        "rationale_text": "Reviewed against the neutral specification.",
        "reviewer_id": "R1",
        "reviewer_community": "SPARK" if tool == Tool.GNATPROVE else "Creusot",
        "judgment_date_utc": NOW,
        "configuration_version": "configuration-1",
    }


def test_signoff_recomputes_hashes_and_freezes_only_complete_approval() -> None:
    store, corpus, task = setup_corpus()
    sources = {
        (Tool.GNATPROVE, COMMIT_A): {"main.toy": "contract spec: one\n"},
        (Tool.CREUSOT, COMMIT_B): {"main.toy": "contract spec: one\n"},
    }
    resolver = CommitResolver(sources)
    service = SignOffService(store, corpus, resolver)
    submission = complete_submission(task, resolver)

    bad = submission.model_copy(
        update={
            "spark": submission.spark.model_copy(
                update={"specification_hash": hash_data("wrong")}
            )
        }
    )
    with pytest.raises(SignOffRejected) as rejected:
        service.submit(bad, idempotency_key="bad")
    assert rejected.value.issues[0].stated.hex == hash_data("wrong")["hex"]
    assert not store.records(RecordType.SIGN_OFF)
    request_sequence = len(store.records()) + 1
    before = service.sign_off_condition(
        "task", "1", run_request_write_sequence=request_sequence
    )
    assert before.unscored

    envelope = service.submit(submission, idempotency_key="complete")
    # A later approval does not change evidence evaluated at the earlier request boundary.
    assert service.sign_off_condition(
        "task", "1", run_request_write_sequence=request_sequence
    ) == before
    after = service.sign_off_condition(
        "task", "1", run_request_write_sequence=len(store.records()) + 1
    )
    assert not after.unscored
    assert after.complete_sign_off_id == envelope.record_id
    stored = envelope.decoded_payload()
    assert stored["status"] == SignOffStatus.COMPLETE_APPROVING
    frozen = store.records(RecordType.FROZEN_SPECIFICATION)
    assert len(frozen) == 2
    assert {item.decoded_payload()["sign_off_id"] for item in frozen} == {str(envelope.record_id)}


def test_frozen_check_selects_newest_equal_and_exact_diff_without_reassociation() -> None:
    store, corpus, task = setup_corpus()
    sources = {
        (Tool.GNATPROVE, COMMIT_A): {"main.toy": "contract a: one\ncontract b: two\n"},
        (Tool.CREUSOT, COMMIT_B): {"main.toy": "contract a: one\n"},
        (Tool.GNATPROVE, COMMIT_C): {"main.toy": "contract a: changed\ncontract c: three\n"},
    }
    resolver = CommitResolver(sources)
    service = SignOffService(store, corpus, resolver)
    first = complete_submission(task, resolver)
    service.submit(first, idempotency_key="first")
    service.submit(first.model_copy(update={"signed_at_utc": NOW}), idempotency_key="second")
    current = resolver.specification_at(Tool.GNATPROVE, COMMIT_A, rule())
    start_sequence = len(store.records()) + 1

    match = service.check_frozen_specification(
        task_id="task",
        task_version="1",
        tool=Tool.GNATPROVE,
        tool_version="1",
        analysis=current,
        run_start_write_sequence=start_sequence,
    )
    spark_freezes = service.frozen_specifications("task", "1", Tool.GNATPROVE)
    assert match.associated_frozen_specification_id == spark_freezes[-1][0].record_id

    changed = resolver.specification_at(Tool.GNATPROVE, COMMIT_C, rule())
    mismatch = service.check_frozen_specification(
        task_id="task",
        task_version="1",
        tool=Tool.GNATPROVE,
        tool_version="1",
        analysis=changed,
        run_start_write_sequence=start_sequence,
    )
    assert mismatch.diff.added == ("c",)
    assert mismatch.diff.removed == ("b",)
    assert mismatch.diff.modified == ("a",)
    assert service.check_frozen_specification(
        task_id="task",
        task_version="1",
        tool=Tool.GNATPROVE,
        tool_version="1",
        analysis=changed,
        run_start_write_sequence=len(store.records()) + 1,
        existing_association=match,
    ) == match


def test_participant_rejects_sensitive_unknown_fields_and_uses_corrected_hours() -> None:
    store = InMemoryResultsStore()
    service = ParticipantService(store, experience_minimum=0, experience_maximum=4)
    malformed = participant_data()
    malformed["email"] = "secret@example.test"
    with pytest.raises(ParticipantMetadataRejected) as rejected:
        service.submit(malformed, idempotency_key="malformed")
    issue = next(issue for issue in rejected.value.issues if issue.field == "email")
    assert issue.submitted_value is None
    assert "secret@example.test" not in str(rejected.value)
    assert not store.records(RecordType.PARTICIPANT_METADATA)

    envelope = service.submit(participant_data(), idempotency_key="p1")
    with pytest.raises(ParticipantMetadataRejected):
        service.submit(participant_data(), idempotency_key="p1-duplicate")
    CorrectionService(store).submit(
        CorrectionRecordPayload(
            target_record_id=envelope.record_id,
            changes=(
                CorrectionChange(
                    field="/training_hours_creusot",
                    original_value_hash=original_value_hash("1"),
                    replacement="3.5",
                ),
            ),
            reason="corrected training log",
            corrector="designer",
        ),
        idempotency_key="training-correction",
    )
    evidence = service.unequal_training_condition("P1", Decimal("2"))
    assert evidence.unequal
    assert evidence.training_hours_creusot == Decimal("3.5")


def setup_assignment_services():
    store, corpus, _ = setup_corpus()
    participants = ParticipantService(store, experience_minimum=0, experience_maximum=4)
    participants.submit(participant_data("P1"), idempotency_key="P1")
    participants.submit(participant_data("P2"), idempotency_key="P2")
    service = AssignmentService(store, corpus, participants)
    return store, participants, service


def assignment(participant_id: str, pairs: tuple[AssignedPair, ...]) -> AssignmentRecord:
    return AssignmentRecord(
        participant_id=participant_id,
        pairs=pairs,
        assigned_at_utc=NOW,
        randomization_seed=None,
        configuration_version="configuration-1",
    )


def test_assignments_validate_membership_counterbalancing_and_order_boundaries() -> None:
    store, participants, service = setup_assignment_services()
    with pytest.raises(ValueError):
        assignment(
            "P1",
            (
                AssignedPair(task_id="task", tool=Tool.GNATPROVE, position=1),
                AssignedPair(task_id="task", tool=Tool.CREUSOT, position=3),
            ),
        )
    with pytest.raises(AssignmentRejected):
        service.submit(
            assignment("absent", (AssignedPair(task_id="task", tool=Tool.GNATPROVE, position=1),)),
            idempotency_key="absent",
        )
    service.submit(
        assignment(
            "P1",
            (
                AssignedPair(task_id="task", tool=Tool.GNATPROVE, position=1),
                AssignedPair(task_id="task", tool=Tool.CREUSOT, position=2),
            ),
        ),
        idempotency_key="assignment-p1",
    )
    service.submit(
        assignment(
            "P2",
            (AssignedPair(task_id="task", tool=Tool.GNATPROVE, position=1),),
        ),
        idempotency_key="assignment-p2",
    )
    assert not service.assignment_condition("P1", "task", Tool.CREUSOT).unassigned
    assert service.assignment_condition("P2", "task", Tool.CREUSOT).unassigned

    design = CounterbalancingDesign(
        kind="custom",
        novice_participants_per_position=1,
        design_ref=rule(),
    )
    report = service.counterbalancing_report(
        design,
        pilot_participant_ids={"P2"},
        task_ids={"task"},
    )
    assert report.performed
    assert report.imbalances
    assert not service.counterbalancing_report(
        None, pilot_participant_ids=set()
    ).performed

    invocations = (
        VerifierInvocation(
            invocation_id=uuid4(),
            participant_id="P1",
            task_id="task",
            tool=Tool.CREUSOT,
            invoked_at_utc=NOW,
            write_sequence=1,
        ),
        VerifierInvocation(
            invocation_id=uuid4(),
            participant_id="P1",
            task_id="task",
            tool=Tool.CREUSOT,
            invoked_at_utc=NOW,
            write_sequence=2,
        ),
        VerifierInvocation(
            invocation_id=uuid4(),
            participant_id="P1",
            task_id="task",
            tool=Tool.GNATPROVE,
            invoked_at_utc=NOW,
            write_sequence=3,
        ),
    )
    deviations = service.derive_order_deviations(invocations)
    assert len(deviations) == 1
    assert deviations[0].decoded_payload()["actual_position"] == 1
    assert deviations[0].decoded_payload()["assigned_position"] == 2


def test_pilot_membership_uses_recorded_configuration_version_for_gate_and_reports() -> None:
    service = PilotService(
        (
            PilotConfiguration(
                configuration_version="v1",
                participant_ids=frozenset({"P1"}),
            ),
            PilotConfiguration(configuration_version="v2"),
        )
    )
    v1 = service.run_membership(uuid4(), "v1", participant_id="P1")
    v2 = service.run_membership(uuid4(), "v2", participant_id="P1")
    assert v1.is_pilot and v1.exclusion_reason.value == "pilot"
    assert not v2.is_pilot
    assert service.include_in_report(v1, pilot_report=True)
    assert not service.include_in_report(v1, pilot_report=False)
    assert service.include_in_report(v2, pilot_report=False)


def test_expressibility_corrections_version_marks_and_failure_exclusion() -> None:
    store, corpus, _ = setup_corpus(track=Track.CONCURRENCY_COVERAGE)
    service = ExpressibilityService(
        store,
        corpus,
        rationale_categories_by_configuration={
            "configuration-1": frozenset({"language-model"})
        },
    )
    bad = judgment_data(value="not expressible")
    bad["unexpressed_constructs_or_properties"] = ()
    with pytest.raises(ExpressibilityJudgmentRejected):
        service.submit(bad, idempotency_key="bad")

    old = service.submit(
        judgment_data(value="expressible", tool=Tool.GNATPROVE, version="old"),
        idempotency_key="spark-old",
    )
    latest = service.submit(
        judgment_data(value="not expressible", tool=Tool.GNATPROVE, version="old"),
        idempotency_key="spark-latest",
    )
    service.submit(
        judgment_data(value="expressible", tool=Tool.CREUSOT, version="current"),
        idempotency_key="creusot",
    )
    CorrectionService(store).submit(
        CorrectionRecordPayload(
            target_record_id=latest.record_id,
            changes=(
                CorrectionChange(
                    field="/expressibility",
                    original_value_hash=original_value_hash("not expressible"),
                    replacement="expressible",
                ),
            ),
            reason="review completed",
            corrector="R2",
        ),
        idempotency_key="judgment-correction",
    )
    assert service.latest("task", "1", Tool.GNATPROVE).judgment_id == latest.record_id
    matrix = service.coverage_matrix(
        {Tool.GNATPROVE: "current", Tool.CREUSOT: "current"}
    )
    assert matrix.full_metric_comparison == (("task", "1"),)
    assert matrix.rows[0].cells[Tool.GNATPROVE].judged_on_another_tool_version

    # A later not-expressible judgment controls outcome and excludes failures.
    newest = service.submit(
        judgment_data(value="not expressible", tool=Tool.GNATPROVE, version="current"),
        idempotency_key="spark-newest",
    )
    outcome = service.report_outcome("task", "1", Tool.GNATPROVE)
    assert outcome == {
        "outcome": "not expressible",
        "tool_version": "current",
        "judgment_id": newest.record_id,
    }
    counts = service.outcome_counts(
        (("task", "1", Tool.GNATPROVE, "partially verified"),)
    )
    assert counts.not_expressible_pairs == 1
    assert counts.task_outcome_counts == {}
    assert not service.counts_as_tool_failure("task", "1", Tool.GNATPROVE)
