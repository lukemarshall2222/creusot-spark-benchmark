"""Expressibility Judgments, Track 7 coverage, and outcome accounting."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable
from uuid import UUID

from pydantic import Field, model_validator

from scbench.core import Expressibility, StrictModel, Tool, Track, UtcInstant
from scbench.corpus.registry import ResultsStoreTaskRegistry, TaskResolutionError
from scbench.store import RecordEnvelope, RecordType, ResultsStore, effective_record


class JudgmentCommunity(str):
    """Pydantic-friendly closed community values are validated by the model."""


class ExpressibilityJudgment(StrictModel):
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    tool: Tool
    tool_version: str = Field(min_length=1)
    expressibility: Expressibility
    unexpressed_constructs_or_properties: tuple[str, ...] = ()
    covered_neutral_specification_parts: tuple[str, ...] = ()
    rationale_category: str = Field(min_length=1)
    rationale_text: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    reviewer_community: str = Field(pattern=r"^(SPARK|Creusot)$")
    judgment_date_utc: UtcInstant
    configuration_version: str = Field(min_length=1)

    @model_validator(mode="after")
    def require_value_details(self) -> "ExpressibilityJudgment":
        if (
            self.expressibility
            in {Expressibility.PARTIALLY_EXPRESSIBLE, Expressibility.NOT_EXPRESSIBLE}
            and not self.unexpressed_constructs_or_properties
        ):
            raise ValueError(
                "partially/not expressible judgments must name an unexpressed construct or property"
            )
        if (
            self.expressibility == Expressibility.PARTIALLY_EXPRESSIBLE
            and not self.covered_neutral_specification_parts
        ):
            raise ValueError(
                "partially expressible judgments must list covered Neutral_Specification parts"
            )
        return self


class JudgmentIssue(StrictModel):
    field: str
    code: str
    message: str
    submitted_value: Any | None = None


class ExpressibilityJudgmentRejected(ValueError):
    def __init__(self, issues: tuple[JudgmentIssue, ...]):
        self.issues = issues
        super().__init__("; ".join(f"{issue.field}: {issue.message}" for issue in issues))


class EffectiveJudgment(StrictModel):
    judgment_id: UUID
    write_sequence: int
    judgment: ExpressibilityJudgment
    correction_ids: tuple[UUID, ...] = ()


class CoverageCell(StrictModel):
    tool: Tool
    value: Expressibility | None = None
    judgment_tool_version: str | None = None
    current_tool_version: str
    judgment_id: UUID | None = None
    unjudged: bool = False
    judged_on_another_tool_version: bool = False


class CoverageRow(StrictModel):
    task_id: str
    task_version: str
    cells: dict[Tool, CoverageCell]


class CoverageExclusionCause(StrictModel):
    tool: Tool
    cell_value: str
    judgment_id: UUID | None = None


class CoverageExclusion(StrictModel):
    task_id: str
    task_version: str
    causes: tuple[CoverageExclusionCause, ...]


class CoverageMatrix(StrictModel):
    rows: tuple[CoverageRow, ...]
    full_metric_comparison: tuple[tuple[str, str], ...]
    excluded: tuple[CoverageExclusion, ...]


class ExpressibilityOutcomeCounts(StrictModel):
    not_expressible_pairs: int = Field(ge=0)
    partially_expressible_pairs: int = Field(ge=0)
    task_outcome_counts: dict[str, int]


class ExpressibilityService:
    def __init__(
        self,
        store: ResultsStore,
        corpus: ResultsStoreTaskRegistry,
        *,
        rationale_categories_by_configuration: dict[str, frozenset[str]],
    ) -> None:
        self.store = store
        self.corpus = corpus
        self.rationale_categories_by_configuration = rationale_categories_by_configuration

    def submit(
        self,
        submitted: ExpressibilityJudgment | dict[str, object],
        *,
        idempotency_key: str,
    ) -> RecordEnvelope[Any]:
        try:
            candidate = ExpressibilityJudgment.model_validate(submitted)
        except ValueError as error:
            details = getattr(error, "errors", lambda: [])()
            issues = tuple(
                JudgmentIssue(
                    field=".".join(str(item) for item in detail.get("loc", ())) or "$",
                    code=str(detail.get("type", "invalid-judgment")),
                    message=str(detail.get("msg", error)),
                    submitted_value=detail.get("input"),
                )
                for detail in details
            ) or (JudgmentIssue(field="$", code="invalid-judgment", message=str(error)),)
            raise ExpressibilityJudgmentRejected(issues) from error
        issues: list[JudgmentIssue] = []
        try:
            self.corpus.resolve_task_version(candidate.task_id, candidate.task_version)
        except TaskResolutionError:
            issues.append(
                JudgmentIssue(
                    field="task_version",
                    code="unknown-task-version",
                    message="Task ID and version are absent from the corpus",
                    submitted_value=f"{candidate.task_id}/{candidate.task_version}",
                )
            )
        categories = self.rationale_categories_by_configuration.get(candidate.configuration_version)
        if categories is None or candidate.rationale_category not in categories:
            issues.append(
                JudgmentIssue(
                    field="rationale_category",
                    code="unknown-rationale-category",
                    message="category is absent from the submission configuration",
                    submitted_value=candidate.rationale_category,
                )
            )
        if issues:
            raise ExpressibilityJudgmentRejected(tuple(issues))
        return self.store.append(
            RecordType.EXPRESSIBILITY_JUDGMENT,
            "expressibility-judgment-v1",
            candidate,
            idempotency_key=idempotency_key,
        )

    def effective_judgments(self) -> tuple[EffectiveJudgment, ...]:
        result: list[EffectiveJudgment] = []
        for envelope in self.store.records(RecordType.EXPRESSIBILITY_JUDGMENT):
            effective = effective_record(self.store, envelope.record_id)
            result.append(
                EffectiveJudgment(
                    judgment_id=envelope.record_id,
                    write_sequence=envelope.write_sequence,
                    judgment=ExpressibilityJudgment.model_validate(effective.effective_payload),
                    correction_ids=effective.correction_ids,
                )
            )
        return tuple(result)

    def latest(
        self, task_id: str, task_version: str, tool: Tool
    ) -> EffectiveJudgment | None:
        matches = [
            item
            for item in self.effective_judgments()
            if item.judgment.task_id == task_id
            and item.judgment.task_version == task_version
            and item.judgment.tool == tool
        ]
        return max(matches, key=lambda item: item.write_sequence, default=None)

    def coverage_matrix(self, current_tool_versions: dict[Tool, str]) -> CoverageMatrix:
        rows: list[CoverageRow] = []
        included: list[tuple[str, str]] = []
        excluded: list[CoverageExclusion] = []
        track7 = sorted(
            (
                task
                for task in self.corpus.versions()
                if task.track == Track.CONCURRENCY_COVERAGE
            ),
            key=lambda task: (task.task_id, task.version),
        )
        for task in track7:
            cells: dict[Tool, CoverageCell] = {}
            causes: list[CoverageExclusionCause] = []
            for tool in Tool:
                latest = self.latest(task.task_id, task.version, tool)
                if latest is None:
                    cell = CoverageCell(
                        tool=tool,
                        current_tool_version=current_tool_versions[tool],
                        unjudged=True,
                    )
                    causes.append(
                        CoverageExclusionCause(tool=tool, cell_value="unjudged")
                    )
                else:
                    judgment = latest.judgment
                    cell = CoverageCell(
                        tool=tool,
                        value=judgment.expressibility,
                        judgment_tool_version=judgment.tool_version,
                        current_tool_version=current_tool_versions[tool],
                        judgment_id=latest.judgment_id,
                        judged_on_another_tool_version=(
                            judgment.tool_version != current_tool_versions[tool]
                        ),
                    )
                    if judgment.expressibility != Expressibility.EXPRESSIBLE:
                        causes.append(
                            CoverageExclusionCause(
                                tool=tool,
                                cell_value=judgment.expressibility.value,
                                judgment_id=latest.judgment_id,
                            )
                        )
                cells[tool] = cell
            rows.append(CoverageRow(task_id=task.task_id, task_version=task.version, cells=cells))
            if causes:
                excluded.append(
                    CoverageExclusion(
                        task_id=task.task_id,
                        task_version=task.version,
                        causes=tuple(causes),
                    )
                )
            else:
                included.append((task.task_id, task.version))
        return CoverageMatrix(
            rows=tuple(rows),
            full_metric_comparison=tuple(included),
            excluded=tuple(excluded),
        )

    def report_outcome(
        self, task_id: str, task_version: str, tool: Tool
    ) -> dict[str, object] | None:
        latest = self.latest(task_id, task_version, tool)
        if latest is None or latest.judgment.expressibility != Expressibility.NOT_EXPRESSIBLE:
            return None
        return {
            "outcome": Expressibility.NOT_EXPRESSIBLE.value,
            "tool_version": latest.judgment.tool_version,
            "judgment_id": latest.judgment_id,
        }

    def outcome_counts(
        self,
        task_outcomes: Iterable[tuple[str, str, Tool, str]],
    ) -> ExpressibilityOutcomeCounts:
        latest_by_pair: dict[tuple[str, str, Tool], EffectiveJudgment] = {}
        for item in self.effective_judgments():
            key = (item.judgment.task_id, item.judgment.task_version, item.judgment.tool)
            if key not in latest_by_pair or item.write_sequence > latest_by_pair[key].write_sequence:
                latest_by_pair[key] = item
        not_expressible = {
            key
            for key, item in latest_by_pair.items()
            if item.judgment.expressibility == Expressibility.NOT_EXPRESSIBLE
        }
        partially = {
            key
            for key, item in latest_by_pair.items()
            if item.judgment.expressibility == Expressibility.PARTIALLY_EXPRESSIBLE
        }
        outcomes = Counter(
            outcome
            for task_id, task_version, tool, outcome in task_outcomes
            if (task_id, task_version, tool) not in not_expressible
        )
        return ExpressibilityOutcomeCounts(
            not_expressible_pairs=len(not_expressible),
            partially_expressible_pairs=len(partially),
            task_outcome_counts=dict(sorted(outcomes.items())),
        )

    def counts_as_tool_failure(self, task_id: str, task_version: str, tool: Tool) -> bool:
        latest = self.latest(task_id, task_version, tool)
        return latest is None or latest.judgment.expressibility != Expressibility.NOT_EXPRESSIBLE
