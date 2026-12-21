from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from scbench.core import (
    Hash,
    InteractiveLabel,
    ProofCacheState,
    RunStatus,
    TaskOutcome,
    Unavailable,
    UtcInstant,
    WorkerComparability,
    content_hash,
)
from scbench.corpus.models import ConfigurationVersionReference, TaskVersion, TaskVersionReference
from scbench.run.models import EligibilitySnapshot, RunExecutionEvidence, RunRecord, WorkerRecord
from scbench.run.settings import resolve_assigned_settings
from scbench.source.models import (
    EscapeHatchInventory,
    InteractiveProofReport,
    LineClassificationReport,
    SourceAnalysisRecord,
    SpecificationAnalysis,
)
from tests.corpus_helpers import task_data
from tests.run_helpers import configuration_hash, request, run_configuration


NOW = UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))


def digest(value: str) -> Hash:
    return Hash.from_hex(content_hash("gate-test-v1", value.encode()))


def gate_task(
    *,
    vector_ids: tuple[str, ...] = ("v1",),
    interactive_proof: str = "not allowed",
    escape_hatches: str = "not allowed",
) -> TaskVersion:
    values = task_data()
    values["interactive_proof"] = interactive_proof
    values["escape_hatches"] = escape_hatches
    values["test_vectors"] = [
        {
            "test_vector_id": identifier,
            "input": {"kind": "json", "value": identifier},
            "expected_output": {"kind": "json", "value": identifier},
            "expected_error": None,
        }
        for identifier in vector_ids
    ]
    values.update(
        {
            "registration_configuration": {
                "version": "study-1",
                "content_hash": configuration_hash().model_dump(mode="json"),
            },
            "content_hash": digest("task").model_dump(mode="json"),
        }
    )
    return TaskVersion.model_validate(values)


def source_analysis(
    *,
    escape_hatches: EscapeHatchInventory | None = None,
    interactive: InteractiveProofReport | None = None,
) -> SourceAnalysisRecord:
    return SourceAnalysisRecord(
        specification=SpecificationAnalysis(
            specification_hash=Unavailable.with_value(digest("specification"))
        ),
        lines=LineClassificationReport(
            counts=Unavailable.with_value({}),
            copied_counts=Unavailable.not_applicable("no-frozen-specification"),
            participant_counts=Unavailable.not_applicable("no-frozen-specification"),
            blank_lines=0,
            comment_only_lines=0,
        ),
        escape_hatches=escape_hatches or EscapeHatchInventory(),
        interactive_proof=interactive
        or InteractiveProofReport(
            label=InteractiveLabel.FULLY_AUTOMATIC,
            participant_transformations=Unavailable.with_value(0),
            proof_script_lines=Unavailable.with_value(0),
        ),
    )


def gate_run(
    task: TaskVersion | None = None,
    *,
    test_results: tuple[dict[str, Any], ...] = (),
    task_outcome: TaskOutcome | None = TaskOutcome.FULLY_VERIFIED,
    source_analysis: Any | None = None,
    environment: Any | None = None,
    collection_summary: dict[str, Any] | None = None,
    collection_diagnostics: tuple[dict[str, Any], ...] = (),
    exclusion_flags: tuple[Any, ...] = (),
) -> RunRecord:
    task = task or gate_task()
    configuration = run_configuration()
    run_request = request()
    assigned = resolve_assigned_settings(
        run_request, configuration, task_version=task
    ).settings
    assert assigned is not None
    evidence = RunExecutionEvidence(
        started_at=NOW,
        ended_at=NOW,
        start_epoch_ms=1,
        end_epoch_ms=1,
        source_tree_hash=digest("source"),
        proof_cache_state=ProofCacheState.NOT_AVAILABLE,
        test_vector_results=test_results,
    )
    return RunRecord(
        execution_id=uuid4(),
        request=run_request,
        task_version=TaskVersionReference(task_id=task.task_id, version=task.version),
        tool=run_request.valid_tool(),
        property_level=run_request.valid_property_level(),
        experimental_condition=run_request.valid_condition(),
        configuration=ConfigurationVersionReference(
            version=configuration.configuration_version,
            content_hash=configuration_hash(),
        ),
        assigned_settings=assigned,
        execution_plan_hash=digest("plan"),
        solution_commit="a" * 40,
        run_level_budget_ms=1000,
        run_status=RunStatus.COMPLETED,
        task_outcome=task_outcome,
        environment=environment,
        worker=WorkerRecord(
            authenticated_identity=Unavailable.with_value("worker-test-1"),
            assigned_identity=Unavailable.with_value("worker-test-1"),
            architecture=Unavailable.with_value("x86_64"),
            hardware_class_id="test-native",
            virtualization_mode="none",
            emulation_mode="none",
            comparability=WorkerComparability.NATIVE_LINUX_COMPARABLE,
            undetermined_comparability_facts=(),
        ),
        execution_evidence=evidence,
        source_analysis=source_analysis,
        collection_summary=collection_summary or {},
        collection_diagnostics=collection_diagnostics,
        exclusion_flags=exclusion_flags,
        eligibility_snapshot_at_finalization=EligibilitySnapshot(
            determined_at=NOW,
            headline_eligible=not exclusion_flags,
            exclusion_reason_codes=tuple(flag.reason_code.value for flag in exclusion_flags),
        ),
    )
