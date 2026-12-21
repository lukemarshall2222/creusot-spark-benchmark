from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from scbench.core import (
    Arm,
    ExperimentalCondition,
    Hash,
    InteractiveLabel,
    PropertyLevel,
    SourceLocation,
    Tool,
    Track,
    Unavailable,
    UtcInstant,
    VersionedRuleRef,
    content_hash,
)
from scbench.corpus import ResultsStoreTaskRegistry
from scbench.export import SnapshotExporter
from scbench.imagebuild import built_solver_identities
from scbench.protocol import (
    AssignedPair,
    AssignmentRecord,
    AssignmentService,
    ParticipantService,
    ReviewDecision,
    ReviewerCommunity,
    ReviewerEntry,
    SignOffService,
    SignOffSubmission,
    SignedToolSpecification,
    neutral_specification_hash,
)
from scbench.reports import ConditionSlice, EnvironmentIdentity, ReportRun, build_track_report
from scbench.source import SpecificationAnalysis
from scbench.source.models import SpecificationElementRecord
from scbench.store import RecordType, check_integrity
from tests.corpus_helpers import hash_data, make_configuration, task_data
from tests.e2e.harness import PHASES, TOOLS, TRACKS


class FixtureSpecificationResolver:
    def __init__(self, analyses: dict[tuple[Tool, str], SpecificationAnalysis]) -> None:
        self.analyses = analyses

    def specification_at(
        self, tool: Tool, commit: str, extraction_rule: VersionedRuleRef
    ) -> SpecificationAnalysis:
        analysis = self.analyses[(tool, commit)]
        assert analysis.extraction_rule == extraction_rule
        return analysis


def _fixture_analysis(root: Path, tool: Tool, track: int) -> tuple[str, SpecificationAnalysis]:
    files = [path for path in sorted(root.rglob("*")) if path.is_file()]
    payload = b"".join(
        path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0"
        for path in files
    )
    commit = hashlib.sha256(payload).hexdigest()[:40]
    digest = Hash.from_hex(content_hash("task29-fixture-specification-v1", payload))
    rule = VersionedRuleRef(
        id=f"task29-{tool.value.casefold()}-specification",
        version="1",
        content_hash=Hash.from_hex(content_hash("task29-rule-v1", tool.value.encode())),
    )
    element = SpecificationElementRecord(
        identity=f"track-{track}-{tool.value}",
        kind="pinned-fixture-source",
        span=SourceLocation(repo_path=files[0].relative_to(root).as_posix(), line=1),
        canonical_tokens=(digest.hex,),
        dependencies=(),
        merkle_hash=digest,
    )
    return commit, SpecificationAnalysis(
        specification_hash=Unavailable.with_value(digest),
        extraction_rule=rule,
        extraction_mode="name-resolved",
        elements=(element,),
        element_merkle_map={element.identity: digest},
    )


def _participant() -> dict[str, object]:
    return {
        "participant_id": "E2E-P001",
        "arm": "expert",
        "prior_experience": {
            "ada": 4,
            "spark": 4,
            "rust": 4,
            "creusot": 4,
            "other_verification_tools": {},
        },
        "training_hours_gnatprove": "0",
        "training_hours_creusot": "0",
        "develops_tools": (),
        "experience_scale_rule": {
            "id": "task29-experience",
            "version": "1",
            "content_hash": hash_data("task29-experience"),
        },
    }


def test_each_relevant_track_runs_the_complete_pinned_protocol(e2e_harness, tmp_path: Path) -> None:
    """Requirements 10.1, 17.3, 30.8, 39.4, 41.2, 43.10, 45.8, 48.5."""

    store = e2e_harness.store
    corpus = ResultsStoreTaskRegistry(store)
    tasks = {}
    analyses: dict[tuple[Tool, str], SpecificationAnalysis] = {}
    signed_sources: dict[tuple[int, Tool], tuple[str, SpecificationAnalysis]] = {}

    for track_number in TRACKS:
        task_id = f"e2e-track-{track_number}"
        configuration = make_configuration(task_id=task_id)
        definition = task_data(track=Track(track_number), task_id=task_id)
        task = corpus.register_task(definition, configuration)
        tasks[track_number] = task
        assert corpus.resolve_task_version(task_id, "1").content_hash == task.content_hash
        for tool_name, tool in (("gnatprove", Tool.GNATPROVE), ("creusot", Tool.CREUSOT)):
            fixture = (
                e2e_harness.fixture_roots[tool_name]
                / e2e_harness.descriptor(track_number, tool_name)["fixture"]
            ).resolve()
            commit, analysis = _fixture_analysis(fixture, tool, track_number)
            analyses[(tool, commit)] = analysis
            signed_sources[(track_number, tool)] = (commit, analysis)

    resolver = FixtureSpecificationResolver(analyses)
    signoffs = SignOffService(store, corpus, resolver)
    now = UtcInstant(datetime.now(timezone.utc))
    for track_number, task in tasks.items():
        spark_commit, spark = signed_sources[(track_number, Tool.GNATPROVE)]
        creusot_commit, creusot = signed_sources[(track_number, Tool.CREUSOT)]
        envelope = signoffs.submit(
            SignOffSubmission(
                task_id=task.task_id,
                task_version=task.version,
                neutral_specification_hash=neutral_specification_hash(task.neutral_specification),
                spark=SignedToolSpecification(
                    specification_hash=spark.specification_hash.value,
                    commit=spark_commit,
                    tool_version=e2e_harness.manifest.gnatprove.spark_version,
                    extraction_rule=spark.extraction_rule,
                ),
                creusot=SignedToolSpecification(
                    specification_hash=creusot.specification_hash.value,
                    commit=creusot_commit,
                    tool_version=e2e_harness.manifest.creusot.creusot_version,
                    extraction_rule=creusot.extraction_rule,
                ),
                reviewers=(
                    ReviewerEntry(
                        reviewer_id="task29-spark-reviewer",
                        community=ReviewerCommunity.SPARK,
                        decision=ReviewDecision.APPROVED,
                    ),
                    ReviewerEntry(
                        reviewer_id="task29-creusot-reviewer",
                        community=ReviewerCommunity.CREUSOT,
                        decision=ReviewDecision.APPROVED,
                    ),
                ),
                signed_at_utc=now,
            ),
            idempotency_key=f"task29-signoff:{track_number}",
        )
        assert envelope.decoded_payload()["status"] == "complete approving"
        assert len(signoffs.frozen_specifications(task.task_id, "1", Tool.GNATPROVE)) == 1
        assert len(signoffs.frozen_specifications(task.task_id, "1", Tool.CREUSOT)) == 1

    participants = ParticipantService(store, experience_minimum=0, experience_maximum=4)
    participants.submit(_participant(), idempotency_key="task29-participant")
    pairs = tuple(
        AssignedPair(
            task_id=f"e2e-track-{track}",
            tool=tool,
            position=index,
        )
        for index, (track, tool) in enumerate(
            ((track, tool) for track in TRACKS for tool in Tool), start=1
        )
    )
    assignments = AssignmentService(store, corpus, participants)
    assignments.submit(
        AssignmentRecord(
            participant_id="E2E-P001",
            pairs=pairs,
            assigned_at_utc=now,
            randomization_seed=29,
            configuration_version="task29-e2e-v1",
        ),
        idempotency_key="task29-assignment",
    )

    phase_records = []
    report_runs = []
    minimum_mutations = int(e2e_harness.scenario["minimum_mutations"])
    for track_number in TRACKS:
        for tool_name, tool in (("gnatprove", Tool.GNATPROVE), ("creusot", Tool.CREUSOT)):
            for phase in PHASES:
                count = minimum_mutations if phase == "mutation" else 1
                for ordinal in range(count):
                    observed = e2e_harness.run_phase(track_number, tool_name, phase, ordinal=ordinal)
                    assert observed.artifact_hashes, f"{tool_name} {phase} produced no evidence"
                    record_type = RecordType.MUTATION_RUN if phase in {"control", "mutation"} else (
                        RecordType.PERFORMANCE if phase == "performance" else RecordType.RUN
                    )
                    envelope = e2e_harness.append_phase(
                        observed,
                        condition=ExperimentalCondition.CONTROLLED.value,
                        record_type=record_type,
                        extra={
                            "participant_id": "E2E-P001",
                            "ordinal": ordinal,
                            "base_run": f"track-{track_number}-{tool_name}",
                            "cold_run": phase in {"sweep", "control", "mutation", "change_request", "reproduction"},
                        },
                    )
                    phase_records.append(envelope)
                    payload = envelope.decoded_payload()
                    assert payload["experimental_condition"] == "controlled"
                    assert payload["artifact_hashes"] == observed.artifact_hashes
                    if phase == "normal":
                        report_runs.append(
                            ReportRun(
                                run_id=envelope.record_id,
                                task_id=f"e2e-track-{track_number}",
                                task_version="1",
                                track=Track(track_number),
                                tool=tool,
                                experimental_condition=ExperimentalCondition.CONTROLLED,
                                property_level=(
                                    PropertyLevel.AORTE
                                    if track_number == 4
                                    else PropertyLevel.FUNCTIONAL_CORRECTNESS
                                ),
                                arm=Arm.EXPERT,
                                interactive_label=InteractiveLabel.FULLY_AUTOMATIC,
                                numeric_metrics={"artifact_count": Unavailable.with_value(Decimal(len(observed.artifact_hashes)))},
                                numeric_units={"artifact_count": "artifacts"},
                                numeric_observation_units={"artifact_count": "Run"},
                                categorical_metrics={"phase": "normal"},
                                environment=EnvironmentIdentity(
                                    image_digest=e2e_harness.images[tool_name].rsplit("@sha256:", 1)[1],
                                    tool_version=(
                                        e2e_harness.manifest.gnatprove.spark_version
                                        if tool == Tool.GNATPROVE
                                        else e2e_harness.manifest.creusot.creusot_version
                                    ),
                                    why3_version=(
                                        "pinned-in-gnatprove-image"
                                        if tool == Tool.GNATPROVE
                                        else e2e_harness.manifest.creusot.why3_version
                                    ),
                                    solver_identities=tuple(
                                        identity.executable_hash.hex
                                        for identity in built_solver_identities(e2e_harness.manifest)
                                    ),
                                ),
                                configuration_version="task29-e2e-v1",
                            )
                        )

    assert len(store.records(RecordType.TASK_VERSION)) == len(TRACKS)
    assert len(store.records(RecordType.FROZEN_SPECIFICATION)) == len(TRACKS) * 2
    assert len(phase_records) == len(TRACKS) * len(TOOLS) * (
        len(PHASES) - 1 + minimum_mutations
    )
    assert all(assignments.assignment_condition("E2E-P001", f"e2e-track-{track}", tool).exclusion_reason is None for track in TRACKS for tool in Tool)

    controlled = ConditionSlice.create(ExperimentalCondition.CONTROLLED, report_runs)
    for track_number in TRACKS:
        report = build_track_report(
            controlled,
            track=Track(track_number),
            quantile_method="linear",
        )
        assert report.experimental_condition == ExperimentalCondition.CONTROLLED
        assert report.headline_tables
        assert all(
            table.experimental_condition == ExperimentalCondition.CONTROLLED
            for table in report.headline_tables
        )

    export = SnapshotExporter(store).export(tmp_path / "task29-export")
    assert export.record_counts[RecordType.RUN.value] > 0
    assert export.json_path.is_file()
    integrity = check_integrity(store)
    assert integrity.report.valid
    assert integrity.report.records_checked == export.snapshot_highest_sequence
