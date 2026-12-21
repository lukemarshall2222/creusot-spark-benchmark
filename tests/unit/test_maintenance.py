from __future__ import annotations

import os
import subprocess
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    GoalOutcome,
    Hash,
    LineClass,
    ProofCacheState,
    PropertyLevel,
    RunStatus,
    SourceLocation,
    TaskOutcome,
    Tool,
    Unavailable,
    UtcInstant,
    VersionedRuleRef,
)
from scbench.corpus.models import JsonFixture, TaskVersionReference, TestVector
from scbench.execution.test_vectors import TestResultStatus, TestVectorResult
from scbench.maintenance import (
    ChangeRequestCoordinator,
    ChangeRequestRecord,
    ChangeRequestRegistry,
    ChangeRequestRejected,
    ChangeRequestVersion,
    DiffLine,
    DiffLineCounts,
    MaintenanceFlowCheck,
    MaintenanceGoal,
    NeutralSpecificationChange,
    PostChangeGoalEvidence,
    RepairSelection,
    RepairStatus,
    SeriesDefinition,
    SeriesRejected,
    SeriesRun,
    UnresolvedRepairState,
    classify_diff_lines,
    derive_goal_deltas,
    git_is_ancestor,
    start_series,
)
from scbench.matching import GoalDescriptor, GoalMatchingRules
from scbench.ops import InMemoryOperationsStore
from scbench.run.models import RunKind
from scbench.source.models import LineClassificationReport, LineRecord
from scbench.store import InMemoryResultsStore


def digest(character: str = "a") -> Hash:
    return Hash.from_hex(character * 64)


def instant(seconds: int = 0) -> UtcInstant:
    return UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds))


def vector(identifier: str, expected: int = 1) -> TestVector:
    return TestVector(
        test_vector_id=identifier,
        input=JsonFixture(kind="json", value=0),
        expected_output=JsonFixture(kind="json", value=expected),
    )


def change(position: int = 1, *, version: str = "1", changed: bool = False) -> ChangeRequestRecord:
    return ChangeRequestRecord(
        change_request_id=f"cr-{position}",
        version=version,
        series_id="series",
        source_task=TaskVersionReference(task_id="task", version="1"),
        position=position,
        description="increment the result",
        neutral_specification_change=NeutralSpecificationChange(
            kind="changed" if changed else "unchanged",
            description="new result" if changed else "the Neutral_Specification is unchanged",
            neutral_specification={"result": 2} if changed else None,
        ),
        post_change_test_vectors=(vector("new-vector", 2),),
    )


def series_run(tool: Tool, commit: str, *, cold: bool = True) -> SeriesRun:
    return SeriesRun(
        run_record_id=uuid4(),
        write_sequence=1,
        tool=tool,
        commit=commit,
        task_version=TaskVersionReference(task_id="task", version="1"),
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        run_kind=RunKind.COLD_RUN if cold else RunKind.NORMAL,
        proof_cache_state=(ProofCacheState.NOT_AVAILABLE if cold else ProofCacheState.AVAILABLE),
        task_outcome=TaskOutcome.FULLY_VERIFIED,
        ended_at_utc=instant(),
    )


def definition(change_id, spark: str, creusot: str, *, position: int = 1, version: str = "1"):
    return SeriesDefinition(
        series_id="series",
        source_task=TaskVersionReference(task_id="task", version="1"),
        experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=PropertyLevel.FUNCTIONAL_CORRECTNESS,
        changes=(ChangeRequestVersion(
            record_id=change_id,
            change_request_id=f"cr-{position}",
            version=version,
            position=position,
        ),),
        starting_commits={Tool.GNATPROVE: spark, Tool.CREUSOT: creusot},
    )


def matching_rule() -> GoalMatchingRules:
    return GoalMatchingRules(
        rule=VersionedRuleRef(id="goal-match", version="1", content_hash=digest("f")),
        threshold=Decimal("0.7"),
        margin=Decimal("0.1"),
    )


def goal(identifier: str, outcome: GoalOutcome, *, stable: str | None = None) -> MaintenanceGoal:
    return MaintenanceGoal(
        descriptor=GoalDescriptor(
            goal_id=identifier,
            stable_adapter_id=stable,
            enclosing_item="pkg.f",
            category=GoalCategory.POSTCONDITION,
            root_fingerprint=digest("b" if stable else "c"),
            source_location=SourceLocation(repo_path="src/main.adb", line=1),
        ),
        outcome=outcome,
    )


def zero_diff() -> DiffLineCounts:
    return DiffLineCounts(
        added_by_class={item: 0 for item in LineClass},
        deleted_by_class={item: 0 for item in LineClass},
    )


def coordinator(store=None, operations=None, *, stop=True):
    return ChangeRequestCoordinator(
        results=store or InMemoryResultsStore(),
        operations=operations or InMemoryOperationsStore(),
        configuration_version="cfg",
        configuration_hash=digest(),
        stop_after_unrepaired=stop,
    )


def init_repository(path: Path) -> tuple[str, str, str]:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "p1",
        "GIT_AUTHOR_EMAIL": "p1@example.invalid",
        "GIT_COMMITTER_NAME": "p1",
        "GIT_COMMITTER_EMAIL": "p1@example.invalid",
    }
    (path / "value.txt").write_text("one\n")
    subprocess.run(["git", "add", "value.txt"], cwd=path, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "one"], cwd=path, env=env, check=True)
    first = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, text=True, capture_output=True).stdout.strip()
    (path / "value.txt").write_text("two\n")
    subprocess.run(["git", "add", "value.txt"], cwd=path, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "two"], cwd=path, env=env, check=True)
    second = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, text=True, capture_output=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", first], cwd=path, check=True)
    (path / "other.txt").write_text("other\n")
    subprocess.run(["git", "add", "other.txt"], cwd=path, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "other"], cwd=path, env=env, check=True)
    sibling = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, text=True, capture_output=True).stdout.strip()
    return first, second, sibling


def test_change_request_validation_and_conflicting_series_position() -> None:
    registry = ChangeRequestRegistry(InMemoryResultsStore())
    with pytest.raises(ChangeRequestRejected) as error:
        registry.register({"series_id": "series"}, idempotency_key="missing")
    missing = {item.field for item in error.value.issues}
    assert {"change_request_id", "version", "source_task", "position"} <= missing

    registry.register(change(), idempotency_key="one")
    conflicting = change().model_copy(update={"change_request_id": "different"})
    with pytest.raises(ChangeRequestRejected) as conflict:
        registry.register(conflicting, idempotency_key="two")
    assert conflict.value.issues[0].field == "position"


def test_series_requires_fully_verified_headline_eligible_cold_runs() -> None:
    identifier = uuid4()
    spark = "1" * 40
    creusot = "2" * 40
    spec = definition(identifier, spark, creusot)
    with pytest.raises(SeriesRejected) as error:
        start_series(spec, (series_run(Tool.GNATPROVE, spark, cold=False), series_run(Tool.CREUSOT, creusot)))
    assert "cold-run-required" in {item.code for item in error.value.failures}


def test_git_ancestry_accepts_descendant_and_rejects_sibling(tmp_path: Path) -> None:
    first, descendant, sibling = init_repository(tmp_path)
    assert git_is_ancestor(tmp_path, first, descendant)
    assert not git_is_ancestor(tmp_path, descendant, sibling)


def test_series_order_and_post_change_test_vector_set_are_enforced(tmp_path: Path) -> None:
    first, descendant, _ = init_repository(tmp_path)
    store = InMemoryResultsStore()
    envelope = ChangeRequestRegistry(store).register(change(), idempotency_key="change")
    state = start_series(
        definition(envelope.record_id, first, first),
        (series_run(Tool.GNATPROVE, first), series_run(Tool.CREUSOT, first)),
    )
    service = coordinator(store=store)
    with pytest.raises(SeriesRejected) as error:
        service.record_post_change(
            state,
            change_envelope=envelope,
            change=change(position=2),
            tool=Tool.GNATPROVE,
            post_change_commit=descendant,
            participant_id="p1",
            recorded_at_utc=instant(),
            test_results=(TestVectorResult(test_vector_id="old-vector", status=TestResultStatus.PASS),),
            repository=tmp_path,
        )
    codes = {item.code for item in error.value.failures}
    assert "series-order" in codes
    assert "post-change-tests-not-executed" in codes


def test_both_tools_must_use_same_change_request_version(tmp_path: Path) -> None:
    first, descendant, _ = init_repository(tmp_path)
    store = InMemoryResultsStore()
    registry = ChangeRequestRegistry(store)
    one = registry.register(change(version="1"), idempotency_key="v1")
    two_change = change(version="2")
    two = registry.register(two_change, idempotency_key="v2")
    state = start_series(
        definition(one.record_id, first, first),
        (series_run(Tool.GNATPROVE, first), series_run(Tool.CREUSOT, first)),
    )
    service = coordinator(store=store)
    passed = (TestVectorResult(test_vector_id="new-vector", status=TestResultStatus.PASS),)
    scheduled = service.record_post_change(
        state,
        change_envelope=one,
        change=change(version="1"),
        tool=Tool.GNATPROVE,
        post_change_commit=descendant,
        participant_id="p1",
        recorded_at_utc=instant(),
        test_results=passed,
        repository=tmp_path,
    )
    with pytest.raises(SeriesRejected) as error:
        service.record_post_change(
            scheduled.state,
            change_envelope=two,
            change=two_change,
            tool=Tool.CREUSOT,
            post_change_commit=descendant,
            participant_id="p2",
            recorded_at_utc=instant(),
            test_results=passed,
            repository=tmp_path,
        )
    assert "change-version-mismatch" in {item.code for item in error.value.failures}


def test_post_change_schedules_cold_run_and_changed_spec_without_signoff_is_unscored(tmp_path: Path) -> None:
    first, descendant, _ = init_repository(tmp_path)
    store = InMemoryResultsStore()
    changed = change(changed=True)
    envelope = ChangeRequestRegistry(store).register(changed, idempotency_key="change")
    state = start_series(
        definition(envelope.record_id, first, first),
        (series_run(Tool.GNATPROVE, first), series_run(Tool.CREUSOT, first)),
    )
    scheduled = coordinator(store=store).record_post_change(
        state,
        change_envelope=envelope,
        change=changed,
        tool=Tool.GNATPROVE,
        post_change_commit=descendant,
        participant_id="p1",
        recorded_at_utc=instant(),
        test_results=(TestVectorResult(test_vector_id="new-vector", status=TestResultStatus.PASS),),
        repository=tmp_path,
    )
    assert scheduled.run_request.run_kind == RunKind.POST_CHANGE_VERIFICATION
    assert scheduled.application.scoring.value == "unscored"
    assert {record.record_type.value for record in store.records()} == {
        "change-request-record", "derived-metric-record"
    }


def test_unrepaired_stop_policy_stops_both_tools(tmp_path: Path) -> None:
    first, descendant, _ = init_repository(tmp_path)
    store = InMemoryResultsStore()
    envelope = ChangeRequestRegistry(store).register(change(), idempotency_key="change")
    state = start_series(
        definition(envelope.record_id, first, first),
        (series_run(Tool.GNATPROVE, first), series_run(Tool.CREUSOT, first)),
    )
    service = coordinator(store=store, stop=True)
    passed = (TestVectorResult(test_vector_id="new-vector", status=TestResultStatus.PASS),)
    scheduled = service.record_post_change(
        state, change_envelope=envelope, change=change(), tool=Tool.GNATPROVE,
        post_change_commit=descendant, participant_id="p1", recorded_at_utc=instant(),
        test_results=passed, repository=tmp_path,
    )
    delta = derive_goal_deltas(
        (), PostChangeGoalEvidence(run_status=RunStatus.COMPLETED, has_task_outcome=True),
        matching_rule(), tool=Tool.GNATPROVE,
    )
    repair = RepairSelection(
        status=RepairStatus.UNREPAIRED,
        elapsed_time_ms=1000,
        verifier_invocations=0,
        unresolved=UnresolvedRepairState(
            goal_ids=Unavailable.with_value(("g",)),
            goal_count=Unavailable.with_value(1),
            failing_flow_checks=Unavailable.with_value(0),
        ),
        deadline_utc=instant(1),
    )
    stopped, _ = service.record_metrics(
        scheduled.state,
        tool=Tool.GNATPROVE,
        post_change_run_record_id=uuid4(),
        goal_deltas=delta,
        change_line_counts=zero_diff(),
        repair=repair,
        generated_at_utc=instant(1),
    )
    with pytest.raises(SeriesRejected) as error:
        service.record_post_change(
            stopped, change_envelope=envelope, change=change(), tool=Tool.CREUSOT,
            post_change_commit=descendant, participant_id="p2", recorded_at_utc=instant(1),
            test_results=passed, repository=tmp_path,
        )
    assert "series-stopped" in {item.code for item in error.value.failures}


def report(line_class: LineClass, line: int) -> LineClassificationReport:
    counts = {item.value: int(item == line_class) for item in LineClass}
    return LineClassificationReport(
        counts=Unavailable.with_value(counts),
        copied_counts=Unavailable.not_applicable("test"),
        participant_counts=Unavailable.not_applicable("test"),
        blank_lines=0,
        comment_only_lines=0,
        lines=(LineRecord(
            file="src/main.adb", line=line, final_class=line_class,
            matches=(line_class,), ambiguous=False, defaulted=False,
        ),),
    )


def test_flow_check_deltas_and_diff_lines_use_the_correct_side() -> None:
    pre_goal = goal("pre", GoalOutcome.PROVED, stable="same")
    post_goal = goal("post", GoalOutcome.UNPROVED, stable="same")
    deltas = derive_goal_deltas(
        (pre_goal,),
        PostChangeGoalEvidence(
            run_status=RunStatus.COMPLETED,
            has_task_outcome=True,
            goals=(post_goal,),
            flow_checks=(MaintenanceFlowCheck(check_id="flow", failed=True),),
        ),
        matching_rule(),
        tool=Tool.GNATPROVE,
        pre_change_flow_checks=(MaintenanceFlowCheck(check_id="flow", failed=False),),
    )
    assert deltas.broken_goals.value == 1
    assert deltas.failing_flow_checks.value == 1

    counts = classify_diff_lines(
        (
            DiffLine(side="deleted", file="src/main.adb", line=1, text="pragma Assert"),
            DiffLine(side="added", file="src/main.adb", line=2, text="X := 1"),
            DiffLine(side="added", file="src/main.adb", line=3, text="-- note"),
        ),
        pre_change=report(LineClass.PROOF_ANNOTATION, 1),
        post_change=report(LineClass.EXECUTABLE_CODE, 2),
    )
    assert counts.deleted_by_class[LineClass.PROOF_ANNOTATION] == 1
    assert counts.added_by_class[LineClass.EXECUTABLE_CODE] == 1
    assert counts.added_comment_only == 1
