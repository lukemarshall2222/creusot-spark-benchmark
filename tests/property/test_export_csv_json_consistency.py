from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import given, settings

from scbench.export import SnapshotExporter
from tests.property.export_helpers import (
    SAFE_INTEGER,
    distinct_availability_encodings,
    export_cases,
    import_csv_rows,
    json_rows,
    make_export_store,
    validate_typed_row,
)


# Feature: spark-creusot-controlled-benchmark, Property 43: CSV and JSON exports are fieldwise consistent
# **Validates: Requirements 45.1, 45.2, 45.3, 45.5, 45.7**
@settings(max_examples=100)
@given(case=export_cases)
def test_property_43_csv_and_json_exports_are_fieldwise_consistent(
    case: dict[str, object],
) -> None:
    store, run_id = make_export_store(case)
    snapshot = {str(envelope.record_id): envelope for envelope in store.records()}

    with TemporaryDirectory() as temporary:
        result = SnapshotExporter(store).export(Path(temporary) / "published")
        document = json.loads(result.json_path.read_text(encoding="utf-8"))
        imported_json = json_rows(document)
        imported_csv = import_csv_rows(result.destination)

        assert set(imported_csv) == set(imported_json) == set(snapshot)
        for identifier, json_row in imported_json.items():
            validate_typed_row(
                json_row,
                document["schemas"][json_row["record_type"]],
            )
            assert imported_csv[identifier] == json_row
            assert imported_csv[identifier]["record_id"] == identifier
            assert imported_csv[identifier]["payload_hash"] == snapshot[identifier].payload_hash.hex
            assert imported_csv[identifier]["content_hash"] == snapshot[identifier].content_hash.hex

        run_row = imported_json[run_id]
        nested = run_row["effective_payload"]["nested"]
        assert nested["unavailable"]["state"] == "unavailable"
        assert nested["not_applicable"]["state"] == "not_applicable"
        assert nested["zero"] == 0
        assert nested["empty"] == ""
        assert len(distinct_availability_encodings(run_row)) == 4
        number = case["number"]
        expected_number = str(number) if abs(number) > SAFE_INTEGER else number
        assert nested["large_integer"] == expected_number
        assert imported_csv[run_id]["correction_ids"] == run_row["correction_ids"]
        assert run_row["original_record_id"] == run_id
