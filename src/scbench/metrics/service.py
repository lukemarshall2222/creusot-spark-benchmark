"""Adapters from corrected store/archive evidence to pure metric functions."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from scbench.archive import ArtifactArchive, read_detail_object
from scbench.config.models import ExperimentConfiguration
from scbench.core import EvidenceRef, Hash, StrictModel, Track, UtcInstant
from scbench.corpus.models import TaskVersion
from scbench.metrics.framework import DerivedMetricRecord
from scbench.metrics.track2 import BorrowAttributionRules, derive_track2_metrics
from scbench.metrics.track3 import Track3RunInput, derive_track3_results
from scbench.metrics.track4 import derive_track4_metrics
from scbench.run.models import RunRecord
from scbench.store import EffectiveRecord, RecordType, ResultsStore, effective_record


class EffectiveRunMetricInput(StrictModel):
    effective: EffectiveRecord
    write_sequence: int
    run: RunRecord
    root_goals: tuple[dict[str, Any], ...]


def load_effective_run_metric_input(
    store: ResultsStore,
    archive: ArtifactArchive,
    record_id: UUID,
) -> EffectiveRunMetricInput:
    """Read one corrected Run and its content-addressed root-goal detail object."""

    envelope = store.get(record_id)
    if envelope.record_type != RecordType.RUN:
        raise ValueError("metric source must be a Run_Record")
    corrected = effective_record(store, record_id)
    run = RunRecord.model_validate(corrected.effective_payload)
    reference = run.detail_objects.get("root-goals")
    rows = () if reference is None else tuple(read_detail_object(archive, reference).to_dicts())
    return EffectiveRunMetricInput(
        effective=corrected,
        write_sequence=envelope.write_sequence,
        run=run,
        root_goals=rows,
    )


def _dimensions(run: RunRecord, task: TaskVersion) -> dict[str, str | int | bool | None]:
    return {
        "task_id": task.task_id,
        "task_version": task.version,
        "track": int(task.track),
        "tool": run.tool.value,
        "experimental_condition": run.experimental_condition.value,
        "property_level": run.property_level.value,
    }


def derive_run_track_metrics(
    source: EffectiveRunMetricInput,
    task: TaskVersion,
    configuration: ExperimentConfiguration,
    configuration_hash: Hash,
    *,
    generated_at_utc: UtcInstant,
    borrow_rules: BorrowAttributionRules | None = None,
) -> tuple[DerivedMetricRecord, ...]:
    """Dispatch only the Track 2, 3, or 4 formulas applicable to one Run."""

    run = source.run
    dimensions = _dimensions(run, task)
    common = {
        "configuration_version": configuration.configuration_version,
        "configuration_hash": configuration_hash,
        "generated_at_utc": generated_at_utc,
    }
    if task.track == Track.OWNERSHIP_AND_MUTABLE_BORROWS:
        lines = () if run.source_analysis is None else run.source_analysis.lines.lines
        record = derive_track2_metrics(
            source.root_goals,
            lines,
            rules=borrow_rules,
            source_record_id=source.effective.original_record_id,
            correction_ids=source.effective.correction_ids,
            dimensions=dimensions,
            **common,
        )
        return (_with_root_evidence(record, run),)
    if task.track == Track.MACHINE_ARITHMETIC_AND_CRYPTO:
        result = derive_track3_results(
            (
                Track3RunInput(
                    source_record_id=source.effective.original_record_id,
                    correction_ids=source.effective.correction_ids,
                    write_sequence=source.write_sequence,
                    task_id=task.task_id,
                    task_version=task.version,
                    tool=run.tool,
                    experimental_condition=run.experimental_condition,
                    property_level=run.property_level,
                    integer_semantics=task.integer_semantics,
                    headline_eligible=not run.exclusion_flags,
                    task_outcome=run.task_outcome,
                    root_goals=source.root_goals,
                    times=run.collection_summary.get("timings", {}),
                ),
            ),
            **common,
        )
        return tuple(_with_root_evidence(item, run) for item in result)
    if task.track == Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE:
        lines = () if run.source_analysis is None else run.source_analysis.lines.lines
        record = derive_track4_metrics(
            source.root_goals,
            lines,
            aorte_goal_set=configuration.rules.aorte_goal_sets.get(run.tool),
            origin_available=(
                run.source_analysis is not None
                and run.source_analysis.lines.copied_counts.state == "value"
                and run.source_analysis.lines.participant_counts.state == "value"
            ),
            source_record_id=source.effective.original_record_id,
            correction_ids=source.effective.correction_ids,
            dimensions=dimensions,
            **common,
        )
        return (_with_root_evidence(record, run),)
    return ()


def _with_root_evidence(record: DerivedMetricRecord, run: RunRecord) -> DerivedMetricRecord:
    reference = run.detail_objects.get("root-goals")
    if reference is None:
        return record
    return record.model_copy(
        update={
            "artifact_evidence": (
                EvidenceRef(artifact_hash=reference.content_hash, artifact_path="detail/root-goals"),
            )
        }
    )
