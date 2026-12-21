from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from hypothesis import given, settings

from scbench.core import UtcInstant, canonical_payload_bytes
from scbench.export import SnapshotExporter
from scbench.store import envelope_digest, payload_digest
from tests.property.export_helpers import (
    export_cases,
    json_rows,
    make_export_store,
    validate_typed_row,
)


# Feature: spark-creusot-controlled-benchmark, Property 42: JSON export round trips without changing Run Records
# **Validates: Requirements 45.1, 45.3, 45.4, 45.6**
@settings(max_examples=100)
@given(case=export_cases)
def test_property_42_json_export_round_trips_without_changing_run_records(
    case: dict[str, object],
) -> None:
    store, run_id = make_export_store(case)
    snapshot = {str(envelope.record_id): envelope for envelope in store.records()}

    with TemporaryDirectory() as temporary:
        result = SnapshotExporter(store).export(Path(temporary) / "published")
        document = json.loads(result.json_path.read_text(encoding="utf-8"))
        imported = json_rows(document)

        assert set(imported) == set(snapshot)
        assert result.snapshot_highest_sequence == len(snapshot)
        assert sum(document["record_counts"].values()) == len(snapshot)
        for identifier, row in imported.items():
            source = snapshot[identifier]
            schema = document["schemas"][row["record_type"]]
            validate_typed_row(row, schema)
            assert row["export_schema_version"] == schema["version"]
            assert row["record_count"] == document["record_counts"][row["record_type"]]
            imported_payload_bytes = canonical_payload_bytes(row["stored_payload"])
            assert imported_payload_bytes == source.canonical_payload_bytes
            recomputed_payload_hash = payload_digest(imported_payload_bytes)
            assert recomputed_payload_hash.hex == row["payload_hash"] == source.payload_hash.hex
            recomputed_content_hash = envelope_digest(
                record_id=UUID(row["record_id"]),
                record_type=row["record_type"],
                schema_version=row["record_schema_version"],
                write_sequence=row["write_sequence"],
                write_timestamp_utc=UtcInstant(row["write_timestamp_utc"]),
                payload_hash=row["payload_hash"],
            )
            assert recomputed_content_hash.hex == row["content_hash"] == source.content_hash.hex

        run_row = imported[run_id]
        assert run_row["stored_payload"]["nested"]["title"] == case["title"]
        assert run_row["effective_payload"]["nested"]["title"] == case["replacement"]
        assert run_row["original_record_id"] == run_id
        assert len(run_row["correction_ids"]) == 1
