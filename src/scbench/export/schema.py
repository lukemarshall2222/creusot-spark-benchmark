"""Versioned schemas for each exported record type and format."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import Field

from scbench.core import StrictModel, canonical_payload_bytes
from scbench.store import RecordType


class ExportFormat(StrEnum):
    CSV = "csv"
    JSON = "json"


class ExportField(StrictModel):
    name: str = Field(min_length=1)
    value_type: Literal["string", "integer", "boolean", "json", "uuid", "timestamp"]
    required: bool = True
    unit: str | None = None
    allowed_values: tuple[str, ...] = ()
    csv_encoding: Literal["scalar", "canonical-json"] = "scalar"


class ExportSchema(StrictModel):
    format: ExportFormat
    record_type: RecordType
    version: str = Field(pattern=r"^v[1-9][0-9]*$")
    fields: tuple[ExportField, ...]
    unavailable_marker: str = "__UNAVAILABLE__"
    not_applicable_marker: str = "__NOT_APPLICABLE__"

    def structural_bytes(self) -> bytes:
        return canonical_payload_bytes({
            "format": self.format,
            "record_type": self.record_type,
            "fields": self.fields,
            "unavailable_marker": self.unavailable_marker,
            "not_applicable_marker": self.not_applicable_marker,
        })


BASE_FIELDS = (
    ExportField(name="export_schema_version", value_type="string"),
    ExportField(name="record_count", value_type="integer"),
    ExportField(name="record_id", value_type="uuid"),
    ExportField(name="record_type", value_type="string"),
    ExportField(name="record_schema_version", value_type="string"),
    ExportField(name="write_sequence", value_type="integer"),
    ExportField(name="write_timestamp_utc", value_type="timestamp"),
    ExportField(name="payload_hash", value_type="string"),
    ExportField(name="content_hash", value_type="string"),
    ExportField(name="original_record_id", value_type="uuid"),
    ExportField(name="correction_ids", value_type="json", csv_encoding="canonical-json"),
    ExportField(name="stored_payload", value_type="json", csv_encoding="canonical-json"),
    ExportField(name="effective_payload", value_type="json", csv_encoding="canonical-json"),
    ExportField(name="detail_objects", value_type="json", csv_encoding="canonical-json"),
)
RUN_FIELDS = (
    ExportField(name="tool", value_type="string"),
    ExportField(name="task_id", value_type="string"),
    ExportField(name="task_version", value_type="string"),
    ExportField(name="participant_id", value_type="string"),
    ExportField(name="experimental_condition", value_type="string"),
    ExportField(name="property_level", value_type="string"),
    ExportField(name="arm", value_type="string"),
    ExportField(name="exclusion_reason_codes", value_type="json", csv_encoding="canonical-json"),
    ExportField(name="interactive_label", value_type="string"),
    ExportField(name="pilot_label", value_type="string", allowed_values=("Pilot", "main study")),
    ExportField(name="unscored", value_type="boolean"),
)


class ExportSchemaRegistry:
    """Keep all schema versions and allocate a new version for every change."""

    def __init__(self) -> None:
        self._schemas: dict[tuple[ExportFormat, RecordType], list[ExportSchema]] = {}

    def register(
        self,
        format: ExportFormat | str,
        record_type: RecordType | str,
        fields: tuple[ExportField, ...],
        *,
        version: str | None = None,
    ) -> ExportSchema:
        key = (ExportFormat(format), RecordType(record_type))
        versions = self._schemas.setdefault(key, [])
        candidate_version = version or f"v{len(versions) + 1}"
        candidate = ExportSchema(
            format=key[0], record_type=key[1], version=candidate_version, fields=fields
        )
        same_version = next((schema for schema in versions if schema.version == candidate_version), None)
        if same_version is not None:
            if same_version.structural_bytes() != candidate.structural_bytes():
                raise ValueError(f"Export_Schema {key[0].value}/{key[1].value}/{candidate_version} is already published")
            return same_version
        if versions and versions[-1].structural_bytes() == candidate.structural_bytes():
            return versions[-1]
        if version is not None and version != f"v{len(versions) + 1}":
            raise ValueError("new Export_Schema versions must be monotonic and unused")
        versions.append(candidate)
        return candidate

    def ensure_defaults(self, record_types: tuple[RecordType, ...]) -> tuple[ExportSchema, ...]:
        result: list[ExportSchema] = []
        for record_type in record_types:
            fields = BASE_FIELDS + (RUN_FIELDS if record_type in {RecordType.RUN, RecordType.MUTATION_RUN, RecordType.REFUSED_RUN} else ())
            for format in ExportFormat:
                result.append(self.register(format, record_type, fields))
        return tuple(result)

    def current(self, format: ExportFormat | str, record_type: RecordType | str) -> ExportSchema:
        key = (ExportFormat(format), RecordType(record_type))
        try:
            return self._schemas[key][-1]
        except (KeyError, IndexError) as error:
            raise KeyError(f"no Export_Schema for {key[0].value}/{key[1].value}") from error

    def versions(self, format: ExportFormat | str, record_type: RecordType | str) -> tuple[ExportSchema, ...]:
        return tuple(self._schemas.get((ExportFormat(format), RecordType(record_type)), ()))

    def publish(self, destination: str | Path) -> tuple[Path, ...]:
        root = Path(destination)
        root.mkdir(parents=True, exist_ok=True)
        published: list[Path] = []
        for versions in self._schemas.values():
            for schema in versions:
                path = root / schema.format.value / schema.record_type.value / f"{schema.version}.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                content = canonical_payload_bytes(schema.model_dump(mode="json"))
                if path.exists() and path.read_bytes() != content:
                    raise ValueError(f"published Export_Schema changed: {path}")
                if not path.exists():
                    path.write_bytes(content)
                published.append(path)
        return tuple(published)
