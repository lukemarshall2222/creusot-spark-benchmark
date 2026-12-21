"""Task Outcome classification over normalized root and check evidence."""

from __future__ import annotations

from scbench.core import GoalOutcome, RunStatus, TaskOutcome, Tool, Unavailable
from scbench.collect.goals import GoalCollection


def classify_task_outcome(
    *,
    run_status: RunStatus,
    tool: Tool,
    goals: GoalCollection,
) -> Unavailable[TaskOutcome]:
    """Apply the Requirement 15 decision order without changing goal outcomes."""

    if run_status in {RunStatus.TOOL_ERROR, RunStatus.RUN_TIMEOUT}:
        return Unavailable.unavailable("non-completed-run", run_status.value)
    if goals.collection_failed:
        return Unavailable.unavailable("collection-failed")
    if not goals.roots:
        return Unavailable.unavailable("zero-root-goals")

    all_proved = all(
        root.outcome.state == "value" and root.outcome.value == GoalOutcome.PROVED
        for root in goals.roots
    )
    spark_checks_passed = True
    if tool == Tool.GNATPROVE:
        spark_checks_passed = all(
            check.result.state == "value" and check.result.value == "passed"
            for check in goals.checks
        )
    if all_proved and spark_checks_passed:
        return Unavailable.with_value(TaskOutcome.FULLY_VERIFIED)
    return Unavailable.with_value(TaskOutcome.PARTIALLY_VERIFIED)
