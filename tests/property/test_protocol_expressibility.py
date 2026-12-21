from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from hypothesis import given, settings, strategies as st

from scbench.core import Expressibility, Tool, Track, UtcInstant
from scbench.protocol import ExpressibilityJudgment, ExpressibilityService
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    InMemoryResultsStore,
    original_value_hash,
)


NOW = UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))
VALUES = tuple(Expressibility)


class CorpusStub:
    task = SimpleNamespace(task_id="task", version="1", track=Track.CONCURRENCY_COVERAGE)

    def resolve_task_version(self, task_id, version):  # type: ignore[no-untyped-def]
        if (task_id, version) != ("task", "1"):
            raise LookupError
        return self.task

    def versions(self, task_id=None):  # type: ignore[no-untyped-def]
        return (self.task,) if task_id in (None, "task") else ()


def judgment(value: Expressibility, tool: Tool, version: str = "current") -> ExpressibilityJudgment:
    return ExpressibilityJudgment(
        task_id="task",
        task_version="1",
        tool=tool,
        tool_version=version,
        expressibility=value,
        unexpressed_constructs_or_properties=("construct",),
        covered_neutral_specification_parts=("covered",),
        rationale_category="category",
        rationale_text="generated review",
        reviewer_id="reviewer",
        reviewer_community="SPARK" if tool == Tool.GNATPROVE else "Creusot",
        judgment_date_utc=NOW,
        configuration_version="v1",
    )


# Feature: spark-creusot-controlled-benchmark, Property 32: Latest Expressibility Judgment controls coverage and exclusion
# **Validates: Requirements 25.4, 25.5, 25.7, 25.8, 29.1, 29.2, 29.3, 29.4, 29.5, 29.6**
@settings(max_examples=100)
@given(
    history=st.lists(st.sampled_from(VALUES), min_size=1, max_size=6),
    corrected_latest=st.sampled_from(VALUES),
    other_version=st.booleans(),
)
def test_latest_expressibility_controls_coverage_and_exclusion(
    history: list[Expressibility],
    corrected_latest: Expressibility,
    other_version: bool,
) -> None:
    store = InMemoryResultsStore()
    service = ExpressibilityService(
        store,
        CorpusStub(),  # type: ignore[arg-type]
        rationale_categories_by_configuration={"v1": frozenset({"category"})},
    )
    envelopes = [
        service.submit(judgment(value, Tool.GNATPROVE), idempotency_key=f"j-{index}")
        for index, value in enumerate(history)
    ]
    latest_envelope = envelopes[-1]
    CorrectionService(store).submit(
        CorrectionRecordPayload(
            target_record_id=latest_envelope.record_id,
            changes=(
                CorrectionChange(
                    field="/expressibility",
                    original_value_hash=original_value_hash(history[-1].value),
                    replacement=corrected_latest.value,
                ),
            ),
            reason="generated reviewer correction",
            corrector="reviewer",
        ),
        idempotency_key="latest-correction",
    )
    creusot_version = "old" if other_version else "current"
    service.submit(
        judgment(Expressibility.EXPRESSIBLE, Tool.CREUSOT, creusot_version),
        idempotency_key="creusot",
    )

    latest = service.latest("task", "1", Tool.GNATPROVE)
    assert latest.judgment_id == latest_envelope.record_id
    assert latest.judgment.expressibility == corrected_latest
    matrix = service.coverage_matrix(
        {Tool.GNATPROVE: "current", Tool.CREUSOT: "current"}
    )
    should_include = corrected_latest == Expressibility.EXPRESSIBLE
    assert (("task", "1") in matrix.full_metric_comparison) == should_include
    assert matrix.rows[0].cells[Tool.CREUSOT].judged_on_another_tool_version == other_version
    assert bool(matrix.excluded) == (not should_include)

    counts = service.outcome_counts(
        (("task", "1", Tool.GNATPROVE, "partially verified"),)
    )
    assert counts.not_expressible_pairs == int(
        corrected_latest == Expressibility.NOT_EXPRESSIBLE
    )
    assert ("partially verified" in counts.task_outcome_counts) == (
        corrected_latest != Expressibility.NOT_EXPRESSIBLE
    )
    assert service.counts_as_tool_failure("task", "1", Tool.GNATPROVE) == (
        corrected_latest != Expressibility.NOT_EXPRESSIBLE
    )
