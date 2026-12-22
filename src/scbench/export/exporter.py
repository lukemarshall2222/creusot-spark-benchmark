"""Consistent, correction-aware CSV/JSON snapshot export with atomic publication."""

from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from scbench.archive import ArtifactArchive, read_detail_object
from scbench.core import DetailObjectRef, UtcInstant, canonical_payload_bytes
from scbench.store import (
    RecordEnvelope,
    RecordType,
    ResultsStore,
    envelope_digest,
    payload_digest,
)
from scbench.store.corrections import CorrectionRecordPayload
from scbench.export.schema import ExportField, ExportFormat, ExportSchema, ExportSchemaRegistry

UNAVAILABLE_MARKER = "__UNAVAILABLE__"
NOT_APPLICABLE_MARKER = "__NOT_APPLICABLE__"


class ExportIssue:
    def __init__(self, record_id: str, reason: str) -> None:
        self.record_id = record_id
        self.reason = reason

    def __repr__(self) -> str:
        return f"ExportIssue(record_id={self.record_id!r}, reason={self.reason!r})"


class ExportFailure(RuntimeError):
    def __init__(self, issues: tuple[ExportIssue, ...]):
        self.issues = issues
        super().__init__("; ".join(f"{issue.record_id}: {issue.reason}" for issue in issues))


@dataclass(frozen=True, slots=True)
class ExportResult:
    destination: Path
    snapshot_highest_sequence: int
    record_counts: dict[str, int]
    json_path: Path
    csv_paths: tuple[Path, ...]


def _parts(pointer: str) -> tuple[str, ...]:
    return tuple(token.replace("~1", "/").replace("~0", "~") for token in pointer.lstrip("/").split("/"))


def _get(document: Any, pointer: str) -> Any:
    value = document
    for part in _parts(pointer):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def _set(document: Any, pointer: str, replacement: Any) -> None:
    parts = _parts(pointer)
    parent = document
    for part in parts[:-1]:
        parent = parent[int(part)] if isinstance(parent, list) else parent[part]
    if isinstance(parent, list):
        parent[int(parts[-1])] = deepcopy(replacement)
    else:
        parent[parts[-1]] = deepcopy(replacement)


def _effective_snapshot(
    records: tuple[RecordEnvelope[Any], ...]
) -> dict[UUID, tuple[Any, tuple[UUID, ...]]]:
    originals = {record.record_id: record.decoded_payload() for record in records}
    corrections: dict[UUID, list[tuple[int, UUID, CorrectionRecordPayload]]] = {}
    for envelope in records:
        if envelope.record_type != RecordType.CORRECTION:
            continue
        correction = CorrectionRecordPayload.model_validate(envelope.decoded_payload())
        corrections.setdefault(correction.target_record_id, []).append(
            (envelope.write_sequence, envelope.record_id, correction)
        )
    output: dict[UUID, tuple[Any, tuple[UUID, ...]]] = {}
    for identifier, original in originals.items():
        effective = deepcopy(original)
        chain: list[UUID] = []
        for _, correction_id, correction in sorted(corrections.get(identifier, ()), key=lambda item: item[0]):
            chain.append(correction_id)
            for change in correction.changes:
                # Correction validation has already guaranteed the path exists.
                _get(effective, change.field)
                _set(effective, change.field, change.replacement)
        output[identifier] = (effective, tuple(chain))
    return output


def _participant_arms(
    records: tuple[RecordEnvelope[Any], ...], effective: Mapping[UUID, tuple[Any, tuple[UUID, ...]]]
) -> dict[str, str]:
    arms: dict[str, str] = {}
    for envelope in records:
        if envelope.record_type == RecordType.PARTICIPANT_METADATA:
            payload = effective[envelope.record_id][0]
            arms[str(payload["participant_id"])] = str(payload["arm"])
    return arms


def _marker(state: str, reason: str) -> str:
    return f"{UNAVAILABLE_MARKER}:{reason}" if state == "unavailable" else f"{NOT_APPLICABLE_MARKER}:{reason}"


def _scalar_or_marker(value: Any, *, reason: str) -> Any:
    if value is None:
        return f"{UNAVAILABLE_MARKER}:{reason}"
    if isinstance(value, Mapping) and value.get("state") in {"unavailable", "not_applicable"}:
        return _marker(str(value["state"]), str(value.get("reason_code", "unspecified")))
    return value


def _detail_rows(payload: Mapping[str, Any], archive: ArtifactArchive | None) -> dict[str, list[dict[str, Any]]]:
    references = payload.get("detail_objects") or {}
    if not references:
        return {}
    if archive is None:
        raise ValueError("an ArtifactArchive is required to export normalized detail-object rows")
    result: dict[str, list[dict[str, Any]]] = {}
    for name, raw_reference in sorted(references.items()):
        reference = DetailObjectRef.model_validate(raw_reference)
        result[name] = read_detail_object(archive, reference).to_dicts()
    return result


def _run_fields(payload: Mapping[str, Any], arms: Mapping[str, str], *, refused: bool) -> dict[str, Any]:
    request = payload.get("request") or {}
    requester = request.get("requester") or {}
    participant_id = requester.get("identifier") if requester.get("kind") == "participant" else None
    task = payload.get("task_version") or request.get("task_version") or {}
    condition = payload.get("experimental_condition")
    if refused:
        condition = payload.get("valid_experimental_condition")
        if condition is None:
            condition = "no valid Experimental_Condition named"
    flags = payload.get("exclusion_flags") or ()
    reasons = tuple(
        str(flag.get("reason_code")) if isinstance(flag, Mapping) else str(flag)
        for flag in flags
    )
    source_analysis = payload.get("source_analysis") or {}
    interactive = (source_analysis.get("interactive_proof") or {}).get("label")
    return {
        "tool": _scalar_or_marker(payload.get("tool", request.get("tool")), reason="tool-not-recorded"),
        "task_id": _scalar_or_marker(task.get("task_id"), reason="task-not-recorded"),
        "task_version": _scalar_or_marker(task.get("version"), reason="task-version-not-recorded"),
        "participant_id": _scalar_or_marker(participant_id, reason="not-participant-requested"),
        "experimental_condition": _scalar_or_marker(
            condition, reason="experimental-condition-not-recorded"
        ),
        "property_level": _scalar_or_marker(payload.get("property_level", request.get("property_level")), reason="property-level-not-recorded"),
        "arm": _scalar_or_marker(arms.get(str(participant_id)), reason="participant-arm-not-recorded"),
        "exclusion_reason_codes": reasons,
        "interactive_label": _scalar_or_marker(interactive, reason="interactive-label-not-recorded"),
        "pilot_label": "Pilot" if payload.get("pilot", False) else "main study",
        "unscored": "unscored" in reasons,
    }


def _materialize_row(
    envelope: RecordEnvelope[Any],
    effective_payload: Any,
    correction_ids: tuple[UUID, ...],
    *,
    archive: ArtifactArchive | None,
    arms: Mapping[str, str],
    export_schema_version: str,
    record_count: int,
) -> dict[str, Any]:
    original = envelope.decoded_payload()
    row: dict[str, Any] = {
        "export_schema_version": export_schema_version,
        "record_count": record_count,
        "record_id": str(envelope.record_id),
        "record_type": envelope.record_type.value,
        "record_schema_version": envelope.schema_version,
        "write_sequence": envelope.write_sequence,
        "write_timestamp_utc": str(envelope.write_timestamp_utc),
        "payload_hash": envelope.payload_hash.hex,
        "content_hash": envelope.content_hash.hex,
        "original_record_id": str(envelope.record_id),
        "correction_ids": tuple(str(identifier) for identifier in correction_ids),
        "stored_payload": original,
        "effective_payload": effective_payload,
        "detail_objects": _detail_rows(effective_payload, archive) if isinstance(effective_payload, Mapping) else {},
    }
    if envelope.record_type in {RecordType.RUN, RecordType.MUTATION_RUN, RecordType.REFUSED_RUN}:
        row.update(_run_fields(effective_payload, arms, refused=envelope.record_type == RecordType.REFUSED_RUN))
    return row


def _csv_cell(value: Any, field: ExportField) -> str:
    if field.csv_encoding == "canonical-json":
        return canonical_payload_bytes(value).decode("utf-8")
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _parse_csv_cell(value: str, field: ExportField) -> Any:
    if field.csv_encoding == "canonical-json":
        return json.loads(value)
    if field.value_type == "integer":
        return int(value)
    if field.value_type == "boolean":
        if value not in {"true", "false"}:
            raise ValueError(f"invalid CSV boolean {value!r}")
        return value == "true"
    return value


def _validate_hash(row: Mapping[str, Any]) -> None:
    payload_hash = payload_digest(canonical_payload_bytes(row["stored_payload"]))
    if payload_hash.hex != row["payload_hash"]:
        raise ValueError("stored payload does not round-trip to its payload hash")
    content = envelope_digest(
        record_id=UUID(str(row["record_id"])),
        record_type=str(row["record_type"]),
        schema_version=str(row["record_schema_version"]),
        write_sequence=int(row["write_sequence"]),
        write_timestamp_utc=UtcInstant(str(row["write_timestamp_utc"])),
        payload_hash=str(row["payload_hash"]),
    )
    if content.hex != row["content_hash"]:
        raise ValueError("stored envelope fields do not round-trip to the content hash")


class SnapshotExporter:
    """Export one immutable snapshot and publish the pair as one directory."""

    def __init__(
        self,
        store: ResultsStore,
        *,
        schemas: ExportSchemaRegistry | None = None,
        archive: ArtifactArchive | None = None,
        fault_injector: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.schemas = schemas or ExportSchemaRegistry()
        self.archive = archive
        self.fault_injector = fault_injector or (lambda _phase: None)

    def export(self, destination: str | Path) -> ExportResult:
        destination_path = Path(destination)
        if destination_path.exists():
            raise FileExistsError(f"export destination already exists: {destination_path}")
        snapshot = self.store.records()
        effective = _effective_snapshot(snapshot)
        arms = _participant_arms(snapshot, effective)
        counts = Counter(envelope.record_type for envelope in snapshot)
        record_types = tuple(sorted(RecordType, key=lambda value: value.value))
        self.schemas.ensure_defaults(record_types)
        rows_by_type: dict[RecordType, list[dict[str, Any]]] = {kind: [] for kind in record_types}
        issues: list[ExportIssue] = []
        for envelope in snapshot:
            try:
                schema = self.schemas.current(ExportFormat.JSON, envelope.record_type)
                row = _materialize_row(
                    envelope,
                    effective[envelope.record_id][0],
                    effective[envelope.record_id][1],
                    archive=self.archive,
                    arms=arms,
                    export_schema_version=schema.version,
                    record_count=counts[envelope.record_type],
                )
                expected = {field.name for field in schema.fields}
                if set(row) != expected:
                    raise ValueError(f"row fields differ from Export_Schema: missing={sorted(expected - set(row))}, extra={sorted(set(row) - expected)}")
                _validate_hash(row)
                rows_by_type[envelope.record_type].append(row)
            except Exception as error:
                issues.append(ExportIssue(str(envelope.record_id), f"{type(error).__name__}: {error}"))
        if issues:
            raise ExportFailure(tuple(issues))

        destination_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".{destination_path.name}-", dir=destination_path.parent))
        try:
            json_path = temporary / "results.json"
            document = {
                "snapshot_highest_sequence": max((row.write_sequence for row in snapshot), default=0),
                "record_counts": {kind.value: counts[kind] for kind in record_types},
                "schemas": {
                    kind.value: self.schemas.current(ExportFormat.JSON, kind).model_dump(mode="json")
                    for kind in record_types
                },
                "records": {kind.value: rows_by_type[kind] for kind in record_types},
            }
            self.fault_injector("serialization")
            json_path.write_bytes(canonical_payload_bytes(document))
            self.fault_injector("after-json-write")

            csv_root = temporary / "csv"
            csv_root.mkdir()
            csv_paths: list[Path] = []
            for kind in record_types:
                schema = self.schemas.current(ExportFormat.CSV, kind)
                path = csv_root / f"{kind.value}.csv"
                with path.open("w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=[field.name for field in schema.fields])
                    writer.writeheader()
                    for row in rows_by_type[kind]:
                        writer.writerow({field.name: _csv_cell(row[field.name], field) for field in schema.fields})
                csv_paths.append(path)
            csv_manifest = {
                "record_counts": {kind.value: counts[kind] for kind in record_types},
                "schemas": {
                    kind.value: self.schemas.current(ExportFormat.CSV, kind).model_dump(mode="json")
                    for kind in record_types
                },
            }
            (csv_root / "manifest.json").write_bytes(canonical_payload_bytes(csv_manifest))
            self.schemas.publish(temporary / "schemas")
            self.fault_injector("after-csv-write")
            self.fault_injector("schema-validation")
            self._verify_temporary(json_path, tuple(csv_paths))
            self.fault_injector("before-publication")
            self.fault_injector("publication")
            os.replace(temporary, destination_path)
            return ExportResult(
                destination=destination_path,
                snapshot_highest_sequence=document["snapshot_highest_sequence"],
                record_counts=document["record_counts"],
                json_path=destination_path / "results.json",
                csv_paths=tuple(destination_path / "csv" / path.name for path in csv_paths),
            )
        except Exception:
            if temporary.exists():
                shutil.rmtree(temporary)
            raise

    def _verify_temporary(self, json_path: Path, csv_paths: tuple[Path, ...]) -> None:
        document = json.loads(json_path.read_text(encoding="utf-8"))
        csv_manifest = json.loads((json_path.parent / "csv" / "manifest.json").read_text(encoding="utf-8"))
        if csv_manifest["record_counts"] != document["record_counts"]:
            raise ValueError("CSV and JSON record counts differ")
        json_rows = {
            str(row["record_id"]): row
            for rows in document["records"].values()
            for row in rows
        }
        for row in json_rows.values():
            _validate_hash(row)
        csv_rows: dict[str, dict[str, Any]] = {}
        for path in csv_paths:
            kind = RecordType(path.stem)
            schema = self.schemas.current(ExportFormat.CSV, kind)
            fields = {field.name: field for field in schema.fields}
            with path.open("r", encoding="utf-8", newline="") as stream:
                for raw in csv.DictReader(stream):
                    parsed = {name: _parse_csv_cell(raw[name], field) for name, field in fields.items()}
                    csv_rows[str(parsed["record_id"])] = parsed
        if set(csv_rows) != set(json_rows):
            raise ValueError("CSV and JSON record identifiers differ")
        for identifier, json_row in json_rows.items():
            if csv_rows[identifier] != json_row:
                raise ValueError(f"CSV and JSON fields differ for {identifier}")
