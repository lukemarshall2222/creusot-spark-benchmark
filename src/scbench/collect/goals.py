"""Root-goal and SPARK flow/initialization check normalization."""

from __future__ import annotations

from uuid import UUID, uuid5

from pydantic import Field

from scbench.adapters.evidence import NormalizedRun
from scbench.core import (
    GoalCategory,
    GoalOutcome,
    SourceLocation,
    StrictModel,
    Unavailable,
    VersionedRuleRef,
    canonical_payload_bytes,
)
from scbench.collect.goal_identity import make_root_goal_key, root_goal_id


class CollectionFailure(StrictModel):
    code: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    affected_id: str | None = None
    source_location: SourceLocation | None = None
    reported_status: str | None = None


class RootGoalRecord(StrictModel):
    goal_id: str = Field(min_length=1)
    adapter_goal_id: str = Field(min_length=1)
    native_id: str | None = None
    source_location: SourceLocation
    frontend_label: str | None = None
    category: GoalCategory
    outcome: Unavailable[GoalOutcome]
    normalized_root_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class CheckRecord(StrictModel):
    check_id: str = Field(min_length=1)
    adapter_check_id: str = Field(min_length=1)
    source_location: SourceLocation
    category: GoalCategory
    raw_result: str
    result: Unavailable[str]


class GoalCollection(StrictModel):
    roots: tuple[RootGoalRecord, ...]
    checks: tuple[CheckRecord, ...]
    goal_outcome_mapping: VersionedRuleRef
    failures: tuple[CollectionFailure, ...]

    @property
    def collection_failed(self) -> bool:
        return bool(self.failures)


_CHECK_NAMESPACE = UUID("6842618b-22a1-5e2b-a2dc-4f3d5ae195d6")


def _check_id(run: NormalizedRun, adapter_id: str, location: SourceLocation, category: GoalCategory) -> str:
    key = {
        "tool": run.tool.value,
        "native_id": adapter_id,
        "source_location": location,
        "category": category.value,
    }
    return str(uuid5(_CHECK_NAMESPACE, canonical_payload_bytes(key).decode("utf-8")))


def collect_goals(
    run: NormalizedRun,
    *,
    outcome_mapping: VersionedRuleRef | None = None,
) -> GoalCollection:
    """Validate adapter mappings and assign stable root identities.

    The versioned adapter has already interpreted its attempt tree. This layer
    never guesses a replacement for an unavailable or unknown mapped status.
    """

    mapping = outcome_mapping or run.task_outcome.producer
    failures: list[CollectionFailure] = []
    roots: list[RootGoalRecord] = []
    for goal in run.root_goals:
        identifier = root_goal_id(make_root_goal_key(run.tool, goal))
        outcome = goal.outcome.value
        if outcome.state != "value":
            failures.append(CollectionFailure(
                code=outcome.reason_code or "missing-goal-status",
                detail=outcome.detail or "goal has no mapped outcome",
                affected_id=identifier,
                source_location=goal.source_location.value,
                reported_status=outcome.detail,
            ))
        roots.append(RootGoalRecord(
            goal_id=identifier,
            adapter_goal_id=goal.goal_id,
            native_id=goal.native_id,
            source_location=goal.source_location.value,
            frontend_label=goal.frontend_label.value,
            category=goal.category.value,
            outcome=outcome,
            normalized_root_fingerprint=goal.normalized_root_fingerprint.hex,
        ))

    checks: list[CheckRecord] = []
    for check in run.flow_initialization_checks:
        result = check.result.value
        stable_check_id = _check_id(
            run, check.check_id, check.source_location.value, check.category.value
        )
        if result.state != "value":
            failures.append(CollectionFailure(
                code=result.reason_code or "missing-check-status",
                detail=result.detail or "flow/initialization check has no mapped result",
                affected_id=stable_check_id,
                source_location=check.source_location.value,
                reported_status=check.raw_result,
            ))
        checks.append(CheckRecord(
            check_id=stable_check_id,
            adapter_check_id=check.check_id,
            source_location=check.source_location.value,
            category=check.category.value,
            raw_result=check.raw_result,
            result=Unavailable.model_validate(result.model_dump(mode="python")),
        ))

    for issue in run.issues:
        if issue.code == "collection-failed":
            failures.append(CollectionFailure(
                code="adapter-collection-failed",
                detail=issue.detail,
                affected_id=issue.affected_id,
            ))
    if not roots:
        failures.append(CollectionFailure(
            code="zero-root-goals",
            detail="the run produced zero pre-transformation root goals",
        ))

    # De-duplicate adapter diagnostics and collector diagnostics without losing
    # independently affected records.
    unique: dict[tuple[str, str, str | None], CollectionFailure] = {}
    for failure in failures:
        unique[(failure.code, failure.detail, failure.affected_id)] = failure
    return GoalCollection(
        roots=tuple(roots),
        checks=tuple(checks),
        goal_outcome_mapping=mapping,
        failures=tuple(unique.values()),
    )
