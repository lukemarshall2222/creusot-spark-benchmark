"""Two-Tool Change_Request series coordination and append-only progress storage."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import Field

from scbench.core import (
    ExperimentalCondition,
    Hash,
    ProofCacheState,
    PropertyLevel,
    StrictModel,
    TaskOutcome,
    Tool,
    UtcInstant,
)
from scbench.corpus.models import TaskVersionReference
from scbench.execution.test_vectors import TestResultStatus, TestVectorResult
from scbench.maintenance.deltas import DiffLineCounts, GoalDeltaCounts
from scbench.maintenance.records import (
    ApplicationStatus,
    ChangeRequestApplication,
    ChangeRequestRecord,
    RepairScoring,
)
from scbench.maintenance.repair import RepairSelection, RepairStatus
from scbench.metrics import DerivedMetricRecord
from scbench.ops import OperationsStore
from scbench.protocol.signoff import SignOffRecord, SignOffStatus
from scbench.run.models import RequesterKind, RunKind, RunRequest, RunRequester
from scbench.store import RecordEnvelope, RecordType, ResultsStore

APPLICATION_FUNCTION_VERSION = "change-request-application-v1"


class SeriesRun(StrictModel):
    run_record_id: UUID
    write_sequence: int = Field(ge=1)
    tool: Tool
    commit: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    task_version: TaskVersionReference
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    run_kind: RunKind
    proof_cache_state: ProofCacheState
    task_outcome: TaskOutcome | None
    exclusion_reason_codes: tuple[str, ...] = ()
    ended_at_utc: UtcInstant

    @property
    def headline_eligible(self) -> bool:
        return not self.exclusion_reason_codes


class ChangeRequestVersion(StrictModel):
    record_id: UUID
    change_request_id: str
    version: str
    position: int = Field(gt=0)


class SeriesDefinition(StrictModel):
    series_id: str = Field(min_length=1)
    source_task: TaskVersionReference
    experimental_condition: ExperimentalCondition
    property_level: PropertyLevel
    changes: tuple[ChangeRequestVersion, ...] = Field(min_length=1)
    starting_commits: dict[Tool, str]


class SeriesFailure(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    tool: Tool | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class SeriesRejected(ValueError):
    def __init__(self, failures: tuple[SeriesFailure, ...]) -> None:
        self.failures = failures
        super().__init__("; ".join(item.message for item in failures))


class SeriesState(StrictModel):
    definition: SeriesDefinition
    baselines: dict[Tool, SeriesRun]
    applications: dict[Tool, tuple[ChangeRequestApplication, ...]] = Field(
        default_factory=lambda: {Tool.GNATPROVE: (), Tool.CREUSOT: ()}
    )
    stopped_after_position: int | None = None


class ScheduledPostChange(StrictModel):
    state: SeriesState
    application: ChangeRequestApplication
    run_request: RunRequest
    progress_record: RecordEnvelope[Any]


class MaintenanceMetricValue(StrictModel):
    application: ChangeRequestApplication
    goal_deltas: GoalDeltaCounts | None = None
    change_line_counts: DiffLineCounts | None = None
    repair: RepairSelection | None = None


def git_is_ancestor(repository: str | Path, ancestor: str, descendant: str) -> bool:
    """Return Git's exact merge-base ancestry result without invoking a shell."""

    if not ancestor or not descendant:
        return False
    completed = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        cwd=Path(repository),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode == 0:
        return True
    if completed.returncode == 1:
        return False
    raise ValueError(completed.stderr.strip() or "Git ancestry check failed")


def _starting_failures(
    definition: SeriesDefinition,
    tool: Tool,
    runs: tuple[SeriesRun, ...],
) -> tuple[SeriesFailure, ...]:
    commit = definition.starting_commits.get(tool)
    if commit is None:
        return (
            SeriesFailure(
                code="missing-starting-commit",
                message=f"{tool.value} has no starting commit",
                tool=tool,
            ),
        )
    on_commit = tuple(run for run in runs if run.tool == tool and run.commit == commit)
    matching = tuple(
        run
        for run in on_commit
        if run.task_version == definition.source_task
        and run.experimental_condition == definition.experimental_condition
        and run.property_level == definition.property_level
    )
    if any(
        run.task_outcome == TaskOutcome.FULLY_VERIFIED
        and run.headline_eligible
        and run.run_kind == RunKind.COLD_RUN
        and run.proof_cache_state == ProofCacheState.NOT_AVAILABLE
        for run in matching
    ):
        return ()
    failures: list[SeriesFailure] = []
    if not on_commit:
        failures.append(
            SeriesFailure(
                code="no-starting-run",
                message=f"{tool.value} starting commit has no Run",
                tool=tool,
                details={"commit": commit},
            )
        )
        return tuple(failures)
    if not matching:
        failures.append(
            SeriesFailure(
                code="series-dimension-mismatch",
                message=f"{tool.value} starting commit has no Run under the series dimensions",
                tool=tool,
            )
        )
    if not any(run.task_outcome == TaskOutcome.FULLY_VERIFIED for run in matching):
        failures.append(
            SeriesFailure(
                code="not-fully-verified",
                message=f"{tool.value} starting commit has no fully verified Run",
                tool=tool,
            )
        )
    if not any(run.headline_eligible for run in matching):
        flags = tuple(sorted({flag for run in matching for flag in run.exclusion_reason_codes}))
        failures.append(
            SeriesFailure(
                code="not-headline-eligible",
                message=f"{tool.value} starting commit has no Headline-Eligible Run",
                tool=tool,
                details={"exclusion_flags": flags},
            )
        )
    if not any(
        run.run_kind == RunKind.COLD_RUN
        and run.proof_cache_state == ProofCacheState.NOT_AVAILABLE
        for run in matching
    ):
        failures.append(
            SeriesFailure(
                code="cold-run-required",
                message=f"{tool.value} starting commit requires a Cold_Run",
                tool=tool,
            )
        )
    return tuple(failures)


def start_series(
    definition: SeriesDefinition,
    runs: Iterable[SeriesRun],
) -> SeriesState:
    """Select one qualifying Cold_Run per Tool or report every unmet condition."""

    positions = [item.position for item in definition.changes]
    if positions != sorted(positions) or len(positions) != len(set(positions)):
        raise SeriesRejected(
            (
                SeriesFailure(
                    code="change-order",
                    message="Change_Request versions must have unique ascending positions",
                ),
            )
        )
    values = tuple(runs)
    failures = tuple(
        failure
        for tool in Tool
        for failure in _starting_failures(definition, tool, values)
    )
    if failures:
        raise SeriesRejected(failures)
    baselines: dict[Tool, SeriesRun] = {}
    for tool in Tool:
        commit = definition.starting_commits[tool]
        candidates = tuple(
            run
            for run in values
            if run.tool == tool
            and run.commit == commit
            and run.task_version == definition.source_task
            and run.experimental_condition == definition.experimental_condition
            and run.property_level == definition.property_level
            and run.task_outcome == TaskOutcome.FULLY_VERIFIED
            and run.headline_eligible
            and run.run_kind == RunKind.COLD_RUN
            and run.proof_cache_state == ProofCacheState.NOT_AVAILABLE
        )
        baselines[tool] = min(candidates, key=lambda run: (run.ended_at_utc.root, run.write_sequence))
    return SeriesState(definition=definition, baselines=baselines)


class ChangeRequestCoordinator:
    def __init__(
        self,
        *,
        results: ResultsStore,
        operations: OperationsStore,
        configuration_version: str,
        configuration_hash: Hash,
        stop_after_unrepaired: bool,
    ) -> None:
        self.results = results
        self.operations = operations
        self.configuration_version = configuration_version
        self.configuration_hash = configuration_hash
        self.stop_after_unrepaired = stop_after_unrepaired

    def _complete_sign_off(self, task: TaskVersionReference) -> bool:
        return any(
            (record := SignOffRecord.model_validate(envelope.decoded_payload())).task_id
            == task.task_id
            and record.task_version == task.version
            and record.status == SignOffStatus.COMPLETE_APPROVING
            for envelope in self.results.records(RecordType.SIGN_OFF)
        )

    def _append_progress(
        self,
        application: ChangeRequestApplication,
        *,
        change_request_record_id: UUID,
        generated_at_utc: UtcInstant,
        value: MaintenanceMetricValue | None = None,
    ) -> RecordEnvelope[Any]:
        metric = DerivedMetricRecord(
            metric_name="change_request_application",
            function_name="coordinate_change_request_series",
            function_version=APPLICATION_FUNCTION_VERSION,
            dimensions={
                "series_id": application.series_id,
                "position": application.position,
                "change_request_id": application.change_request_id,
                "change_request_version": application.change_request_version,
                "tool": application.tool.value,
                "experimental_condition": application.experimental_condition.value,
                "property_level": application.property_level.value,
                "scoring": application.scoring.value,
            },
            value=value or MaintenanceMetricValue(application=application),
            unit="maintenance application state",
            source_record_ids=tuple(
                dict.fromkeys(
                    (
                        change_request_record_id,
                        application.pre_change_run_record_id,
                        *(() if application.post_change_run_record_id is None else (application.post_change_run_record_id,)),
                        *(() if application.repaired_run_record_id is None else (application.repaired_run_record_id,)),
                    )
                )
            ),
            applied_correction_ids=(),
            configuration_version=self.configuration_version,
            configuration_hash=self.configuration_hash,
            selection_predicate=(
                "same series, Tool, condition and Property_Level; immutable application event"
            ),
            unit_of_observation="Change_Request × Tool",
            generated_at_utc=generated_at_utc,
        )
        return self.results.append(
            RecordType.DERIVED_METRIC,
            "derived-metric-record-v1",
            metric,
            idempotency_key=(
                f"maintenance:{application.series_id}:{application.position}:"
                f"{application.tool.value}:{application.status.value}:"
                f"{application.post_change_run_record_id or 'none'}:"
                f"{application.repaired_run_record_id or 'none'}"
            ),
        )

    @staticmethod
    def _applications(state: SeriesState, tool: Tool) -> tuple[ChangeRequestApplication, ...]:
        return state.applications.get(tool, ())

    def record_post_change(
        self,
        state: SeriesState,
        *,
        change_envelope: RecordEnvelope[Any],
        change: ChangeRequestRecord,
        tool: Tool,
        post_change_commit: str | None,
        participant_id: str,
        recorded_at_utc: UtcInstant,
        test_results: Iterable[TestVectorResult],
        repository: str | Path,
        resulting_task_version: TaskVersionReference | None = None,
        continuation_run: SeriesRun | None = None,
    ) -> ScheduledPostChange:
        failures: list[SeriesFailure] = []
        if state.stopped_after_position is not None:
            failures.append(
                SeriesFailure(
                    code="series-stopped",
                    message=(
                        f"series stopped for both Tools after unrepaired position "
                        f"{state.stopped_after_position}"
                    ),
                    tool=tool,
                )
            )
        if change.series_id != state.definition.series_id or change.source_task != state.definition.source_task:
            failures.append(
                SeriesFailure(
                    code="wrong-series",
                    message="Change_Request does not belong to this series and source Task version",
                    tool=tool,
                )
            )
        expected = len(self._applications(state, tool)) + 1
        if change.position != expected or any(
            len(self._applications(state, other)) < change.position - 1 for other in Tool
        ):
            failures.append(
                SeriesFailure(
                    code="series-order",
                    message=f"position {change.position} is not the next shared series position",
                    tool=tool,
                    details={"expected_for_tool": expected},
                )
            )
        declared = next(
            (item for item in state.definition.changes if item.position == change.position), None
        )
        if (
            declared is None
            or declared.record_id != change_envelope.record_id
            or declared.change_request_id != change.change_request_id
            or declared.version != change.version
        ):
            failures.append(
                SeriesFailure(
                    code="undeclared-change-version",
                    message="Change_Request version is not the declared series version",
                    tool=tool,
                )
            )

        previous = self._applications(state, tool)[-1] if self._applications(state, tool) else None
        if previous is None:
            pre_run = state.baselines[tool]
        elif previous.status == ApplicationStatus.REPAIRED:
            assert previous.repaired_commit is not None and previous.repaired_run_record_id is not None
            pre_run = SeriesRun(
                run_record_id=previous.repaired_run_record_id,
                write_sequence=1,
                tool=tool,
                commit=previous.repaired_commit,
                task_version=state.definition.source_task,
                experimental_condition=state.definition.experimental_condition,
                property_level=state.definition.property_level,
                run_kind=RunKind.POST_CHANGE_VERIFICATION,
                proof_cache_state=ProofCacheState.NOT_AVAILABLE,
                task_outcome=TaskOutcome.FULLY_VERIFIED,
                ended_at_utc=recorded_at_utc,
            )
        elif not self.stop_after_unrepaired and continuation_run is not None:
            pre_run = continuation_run
            if (
                continuation_run.tool != tool
                or continuation_run.task_outcome != TaskOutcome.FULLY_VERIFIED
                or not continuation_run.headline_eligible
            ):
                failures.append(
                    SeriesFailure(
                        code="invalid-reference-repair",
                        message="continue policy requires a fully verified Headline-Eligible reference Repair",
                        tool=tool,
                    )
                )
        else:
            pre_run = state.baselines[tool]
            failures.append(
                SeriesFailure(
                    code="missing-previous-repair",
                    message="the previous repaired commit is required as the next pre-change commit",
                    tool=tool,
                )
            )

        if post_change_commit is None:
            failures.append(
                SeriesFailure(
                    code="missing-post-change-commit",
                    message="post-change commit is required",
                    tool=tool,
                )
            )
        elif not git_is_ancestor(repository, pre_run.commit, post_change_commit):
            failures.append(
                SeriesFailure(
                    code="post-change-not-descendant",
                    message="post-change commit is not a descendant of the pre-change commit",
                    tool=tool,
                    details={"pre_change": pre_run.commit, "post_change": post_change_commit},
                )
            )

        counterpart = Tool.CREUSOT if tool == Tool.GNATPROVE else Tool.GNATPROVE
        counterpart_at_position = next(
            (
                item
                for item in self._applications(state, counterpart)
                if item.position == change.position
            ),
            None,
        )
        if counterpart_at_position is not None and (
            counterpart_at_position.change_request_id != change.change_request_id
            or counterpart_at_position.change_request_version != change.version
        ):
            failures.append(
                SeriesFailure(
                    code="change-version-mismatch",
                    message="Change_Request version differs from the version recorded for the other Tool",
                    tool=tool,
                )
            )

        expected_vectors = {item.test_vector_id for item in change.post_change_test_vectors}
        statuses: dict[str, list[TestResultStatus]] = {identifier: [] for identifier in expected_vectors}
        for result in test_results:
            if result.test_vector_id in statuses:
                statuses[result.test_vector_id].append(result.status)
        failed = tuple(
            sorted(identifier for identifier, values in statuses.items() if TestResultStatus.FAIL in values)
        )
        skipped = tuple(
            sorted(
                identifier
                for identifier, values in statuses.items()
                if not values or TestResultStatus.NOT_EXECUTED in values or TestResultStatus.PASS not in values
            )
        )
        if failed:
            failures.append(
                SeriesFailure(
                    code="post-change-tests-failed",
                    message="post-change commit failed applicable Test_Vectors",
                    tool=tool,
                    details={"test_vector_ids": failed},
                )
            )
        if skipped:
            failures.append(
                SeriesFailure(
                    code="post-change-tests-not-executed",
                    message="post-change commit did not execute applicable Test_Vectors",
                    tool=tool,
                    details={"test_vector_ids": skipped},
                )
            )
        if failures:
            raise SeriesRejected(tuple(failures))
        assert post_change_commit is not None

        sign_off_task = resulting_task_version or change.source_task
        changed_without_sign_off = (
            change.neutral_specification_change.changed
            and not self._complete_sign_off(sign_off_task)
        )
        application = ChangeRequestApplication(
            change_request_record_id=change_envelope.record_id,
            change_request_id=change.change_request_id,
            change_request_version=change.version,
            series_id=change.series_id,
            position=change.position,
            tool=tool,
            experimental_condition=state.definition.experimental_condition,
            property_level=state.definition.property_level,
            participant_id=participant_id,
            pre_change_commit=pre_run.commit,
            pre_change_run_record_id=pre_run.run_record_id,
            post_change_commit=post_change_commit,
            post_change_recorded_at_utc=recorded_at_utc,
            scoring=(
                RepairScoring.UNSCORED if changed_without_sign_off else RepairScoring.SCORED
            ),
            scoring_reason=(
                "changed Neutral_Specification has no complete approving Sign_Off"
                if changed_without_sign_off
                else None
            ),
            status=ApplicationStatus.POST_CHANGE_ACCEPTED,
        )
        request = RunRequest(
            request_id=uuid4(),
            task_version=sign_off_task,
            tool=tool,
            solution_commit=post_change_commit,
            experimental_condition=state.definition.experimental_condition,
            property_level=state.definition.property_level,
            requester=RunRequester(kind=RequesterKind.EXPERIMENTER, identifier="maintenance-coordinator"),
            run_kind=RunKind.POST_CHANGE_VERIFICATION,
            change_request_id=change.change_request_id,
        )
        self.operations.enqueue(
            request.request_id,
            request.model_dump(mode="json"),
            idempotency_key=f"post-change:{change.series_id}:{change.position}:{tool.value}",
        )
        progress = self._append_progress(
            application,
            change_request_record_id=change_envelope.record_id,
            generated_at_utc=recorded_at_utc,
        )
        applications = dict(state.applications)
        applications[tool] = (*self._applications(state, tool), application)
        return ScheduledPostChange(
            state=state.model_copy(update={"applications": applications}),
            application=application,
            run_request=request,
            progress_record=progress,
        )

    def record_metrics(
        self,
        state: SeriesState,
        *,
        tool: Tool,
        post_change_run_record_id: UUID,
        goal_deltas: GoalDeltaCounts,
        change_line_counts: DiffLineCounts,
        repair: RepairSelection,
        generated_at_utc: UtcInstant,
    ) -> tuple[SeriesState, RecordEnvelope[Any]]:
        applications = dict(state.applications)
        if not self._applications(state, tool):
            raise SeriesRejected(
                (
                    SeriesFailure(
                        code="missing-application",
                        message="cannot record maintenance metrics before post-change acceptance",
                        tool=tool,
                    ),
                )
            )
        current = self._applications(state, tool)[-1]
        update: dict[str, Any] = {
            "post_change_run_record_id": post_change_run_record_id,
            "status": (
                ApplicationStatus.REPAIRED
                if repair.status == RepairStatus.REPAIRED
                else ApplicationStatus.UNREPAIRED
                if repair.status == RepairStatus.UNREPAIRED
                else ApplicationStatus.REPAIR_IN_PROGRESS
            ),
        }
        if repair.status == RepairStatus.REPAIRED:
            update.update(
                repaired_commit=repair.repaired_commit,
                repaired_run_record_id=repair.repaired_run_record_id,
            )
        revised = current.model_copy(update=update)
        applications[tool] = (*self._applications(state, tool)[:-1], revised)
        stopped = state.stopped_after_position
        if repair.status == RepairStatus.UNREPAIRED and self.stop_after_unrepaired:
            stopped = current.position
        next_state = state.model_copy(
            update={"applications": applications, "stopped_after_position": stopped}
        )
        envelope = self._append_progress(
            revised,
            change_request_record_id=revised.change_request_record_id,
            generated_at_utc=generated_at_utc,
            value=MaintenanceMetricValue(
                application=revised,
                goal_deltas=goal_deltas,
                change_line_counts=change_line_counts,
                repair=repair,
            ),
        )
        return next_state, envelope
