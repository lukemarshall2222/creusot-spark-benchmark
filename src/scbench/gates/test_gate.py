"""Shared Test Vector gate and Specification Review Alert storage."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import Field

from scbench.core import EvidenceRef, ExclusionFlag, ExclusionFlagReason, StrictModel, TaskOutcome
from scbench.gates.engine import GateContext, GateRegistry
from scbench.run.models import RunRecord
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore


class SpecificationReviewAlert(StrictModel):
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    property_level: str = Field(min_length=1)
    run_record_id: UUID
    execution_id: UUID
    failing_test_vector_ids: tuple[str, ...] = Field(min_length=1)


def test_vector_findings(run: RunRecord, task: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    expected = tuple(vector.test_vector_id for vector in task.test_vectors)
    statuses: dict[str, set[str]] = {identifier: set() for identifier in expected}
    for result in run.execution_evidence.test_vector_results:
        identifier = result.get("test_vector_id")
        if identifier in statuses:
            statuses[identifier].add(str(result.get("status", "")))
    failed = tuple(sorted(identifier for identifier, values in statuses.items() if "fail" in values))
    not_executed = tuple(
        sorted(
            identifier
            for identifier, values in statuses.items()
            if "not executed" in values or not ({"pass", "fail"} & values)
        )
    )
    return failed, not_executed


def register_test_gate(registry: GateRegistry) -> None:
    @registry.register("test-vector", "Requirements 32.1 and 32.2")
    def test_vector(context: GateContext):
        failed, not_executed = test_vector_findings(context.run, context.task)
        flags: list[ExclusionFlag] = []
        if failed:
            flags.append(
                ExclusionFlag(
                    reason_code=ExclusionFlagReason.TESTS_FAILED,
                    gate="test-vector",
                    criterion="Requirement 32.1",
                    evidence={"test_vector_ids": failed},
                    artifact_refs=(
                        EvidenceRef(json_pointer="/execution_evidence/test_vector_results"),
                    ),
                )
            )
        if not_executed:
            flags.append(
                ExclusionFlag(
                    reason_code=ExclusionFlagReason.TESTS_NOT_EXECUTED,
                    gate="test-vector",
                    criterion="Requirement 32.2",
                    evidence={"test_vector_ids": not_executed},
                    artifact_refs=(
                        EvidenceRef(json_pointer="/execution_evidence/test_vector_results"),
                    ),
                )
            )
        return tuple(flags)


def store_specification_review_alert(
    store: ResultsStore,
    run_envelope: RecordEnvelope[Any],
    run: RunRecord,
    task: Any,
) -> RecordEnvelope[Any] | None:
    """Append at most one alert for one fully verified Run."""

    failed, _ = test_vector_findings(run, task)
    if run.task_outcome != TaskOutcome.FULLY_VERIFIED or not failed:
        return None
    alert = SpecificationReviewAlert(
        task_id=run.task_version.task_id,
        task_version=run.task_version.version,
        tool=run.tool.value,
        property_level=run.property_level.value,
        run_record_id=run_envelope.record_id,
        execution_id=run.execution_id,
        failing_test_vector_ids=failed,
    )
    return store.append(
        RecordType.SPECIFICATION_REVIEW_ALERT,
        "specification-review-alert-v1",
        alert,
        idempotency_key=f"specification-review-alert:{run_envelope.record_id}",
    )
