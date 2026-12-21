from __future__ import annotations

import csv
import json
from pathlib import Path
from uuid import uuid4

import pytest

from scbench.archive import DetailRole, FilesystemArchive, write_detail_object
from scbench.core import Hash
from scbench.export import (
    ExportFailure,
    ExportField,
    ExportFormat,
    ExportSchemaRegistry,
    SnapshotExporter,
)
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    InMemoryResultsStore,
    RecordType,
    original_value_hash,
)


def hash_value(character: str = "a") -> Hash:
    return Hash.from_hex(character * 64)


def append_export_fixture(store: InMemoryResultsStore, archive: FilesystemArchive):
    detail = write_detail_object(
        archive,
        DetailRole.ROOT_GOALS,
        ({"run_id": "run-1", "goal_id": "g1", "category": "assertion", "outcome": "proved"},),
    )
    store.append(
        RecordType.PARTICIPANT_METADATA,
        "participant-metadata-v1",
        {"participant_id": "p1", "arm": "expert"},
        idempotency_key="participant",
    )
    payload = {
        "tool": "GNATprove",
        "task_version": {"task_id": "task", "version": "v1"},
        "request": {
            "requester": {"kind": "participant", "identifier": "p1"},
            "tool": "GNATprove",
            "property_level": "AoRTE",
        },
        "experimental_condition": "controlled",
        "property_level": "AoRTE",
        "pilot": False,
        "exclusion_flags": [{"reason_code": "unscored"}],
        "source_analysis": {"interactive_proof": {"label": "fully automatic"}},
        "detail_objects": {"root-goals": detail.model_dump(mode="json")},
        "availability_examples": {
            "missing": {"state": "unavailable", "reason_code": "not-collected", "value": None, "detail": None},
            "irrelevant": {"state": "not_applicable", "reason_code": "not-SPARK", "value": None, "detail": None},
        },
    }
    run = store.append(
        RecordType.RUN,
        "run-record-v1",
        payload,
        idempotency_key="run",
    )
    CorrectionService(store).submit(
        CorrectionRecordPayload(
            target_record_id=run.record_id,
            changes=(CorrectionChange(
                field="/property_level",
                original_value_hash=original_value_hash("AoRTE"),
                replacement="functional correctness",
            ),),
            reason="corrected transcription",
            corrector="reviewer",
        ),
        idempotency_key="correction",
    )
    return run


def test_schema_evolution_keeps_prior_versions() -> None:
    registry = ExportSchemaRegistry()
    first = registry.register(
        ExportFormat.JSON,
        RecordType.RUN,
        (ExportField(name="record_id", value_type="uuid"),),
    )
    same = registry.register(
        ExportFormat.JSON,
        RecordType.RUN,
        (ExportField(name="record_id", value_type="uuid"),),
    )
    second = registry.register(
        ExportFormat.JSON,
        RecordType.RUN,
        (
            ExportField(name="record_id", value_type="uuid"),
            ExportField(name="tool", value_type="string"),
        ),
    )
    assert first.version == same.version == "v1"
    assert second.version == "v2"
    assert [schema.version for schema in registry.versions(ExportFormat.JSON, RecordType.RUN)] == ["v1", "v2"]
    with pytest.raises(ValueError):
        registry.register(
            ExportFormat.JSON,
            RecordType.RUN,
            (ExportField(name="different", value_type="string"),),
            version="v1",
        )


def test_export_round_trip_nested_csv_corrections_and_markers(tmp_path: Path) -> None:
    store = InMemoryResultsStore()
    archive = FilesystemArchive(tmp_path / "archive")
    run = append_export_fixture(store, archive)

    result = SnapshotExporter(store, archive=archive).export(tmp_path / "published")
    assert result.destination.exists()
    document = json.loads(result.json_path.read_text())
    run_row = next(
        row for row in document["records"][RecordType.RUN.value]
        if row["record_id"] == str(run.record_id)
    )
    assert run_row["stored_payload"]["property_level"] == "AoRTE"
    assert run_row["effective_payload"]["property_level"] == "functional correctness"
    assert len(run_row["correction_ids"]) == 1
    assert run_row["unscored"] is True
    assert run_row["detail_objects"]["root-goals"][0]["goal_id"] == "g1"
    missing = run_row["effective_payload"]["availability_examples"]["missing"]
    irrelevant = run_row["effective_payload"]["availability_examples"]["irrelevant"]
    assert missing["state"] == "unavailable"
    assert irrelevant["state"] == "not_applicable"

    run_csv = next(path for path in result.csv_paths if path.stem == RecordType.RUN.value)
    with run_csv.open(newline="") as stream:
        csv_row = next(csv.DictReader(stream))
    nested = json.loads(csv_row["detail_objects"])
    effective = json.loads(csv_row["effective_payload"])
    assert nested["root-goals"][0]["category"] == "assertion"
    assert effective["availability_examples"]["missing"]["state"] == "unavailable"
    assert effective["availability_examples"]["irrelevant"]["state"] == "not_applicable"


def test_one_format_failure_publishes_neither(tmp_path: Path) -> None:
    store = InMemoryResultsStore()
    archive = FilesystemArchive(tmp_path / "archive")
    append_export_fixture(store, archive)
    destination = tmp_path / "must-not-exist"

    def fail_after_json(phase: str) -> None:
        if phase == "after-json-write":
            raise OSError("injected CSV-side failure")

    with pytest.raises(OSError, match="injected"):
        SnapshotExporter(store, archive=archive, fault_injector=fail_after_json).export(destination)
    assert not destination.exists()


def test_invalid_record_reports_identifier_and_publishes_nothing(tmp_path: Path) -> None:
    store = InMemoryResultsStore()
    broken = store.append(
        RecordType.RUN,
        "run-record-v1",
        {"experimental_condition": "controlled", "detail_objects": {"missing": {"bad": "reference"}}},
        idempotency_key="broken",
    )
    destination = tmp_path / "invalid"
    with pytest.raises(ExportFailure) as raised:
        SnapshotExporter(store).export(destination)
    assert raised.value.issues[0].record_id == str(broken.record_id)
    assert not destination.exists()
