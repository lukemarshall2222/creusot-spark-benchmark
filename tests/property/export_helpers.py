from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Mapping

from hypothesis import strategies as st

from scbench.core import canonical_payload_bytes
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    InMemoryResultsStore,
    RecordType,
    original_value_hash,
)

SAFE_INTEGER = (1 << 53) - 1
unicode_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)),
    min_size=0,
    max_size=30,
)
large_integer = st.one_of(
    st.integers(min_value=-10_000, max_value=10_000),
    st.sampled_from(
        (
            SAFE_INTEGER,
            -SAFE_INTEGER,
            SAFE_INTEGER + 1,
            -(SAFE_INTEGER + 1),
            10**40,
            -(10**40),
        )
    ),
)
export_cases = st.fixed_dictionaries(
    {
        "title": unicode_text,
        "replacement": unicode_text,
        "number": large_integer,
        "tool": st.sampled_from(("GNATprove", "Creusot")),
        "condition": st.sampled_from(("controlled", "out-of-the-box")),
        "property_level": st.sampled_from(("AoRTE", "functional correctness")),
        "arm": st.sampled_from(("expert", "novice")),
    }
)


def make_export_store(case: Mapping[str, Any]) -> tuple[InMemoryResultsStore, str]:
    store = InMemoryResultsStore()
    participant_id = "participant-雪"
    store.append(
        RecordType.PARTICIPANT_METADATA,
        "participant-metadata-v1",
        {"participant_id": participant_id, "arm": case["arm"]},
        idempotency_key="participant",
    )
    payload = {
        "tool": case["tool"],
        "task_version": {"task_id": "task-λ", "version": "版本-1"},
        "request": {
            "requester": {"kind": "participant", "identifier": participant_id},
            "tool": case["tool"],
            "property_level": case["property_level"],
        },
        "experimental_condition": case["condition"],
        "property_level": case["property_level"],
        "pilot": False,
        "exclusion_flags": [],
        "source_analysis": {"interactive_proof": {"label": "fully automatic"}},
        "nested": {
            "title": case["title"],
            "records": [
                {"label": "α", "values": [0, "", case["number"]]},
                {"label": "🚀", "values": [{"deep": "值"}]},
            ],
            "large_integer": case["number"],
            "zero": 0,
            "empty": "",
            "unavailable": {
                "state": "unavailable",
                "value": None,
                "reason_code": "not-collected",
                "detail": "missing Ω",
            },
            "not_applicable": {
                "state": "not_applicable",
                "value": None,
                "reason_code": "not-relevant",
                "detail": "other Tool",
            },
        },
        "detail_objects": {},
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
            changes=(
                CorrectionChange(
                    field="/nested/title",
                    original_value_hash=original_value_hash(case["title"]),
                    replacement=case["replacement"],
                ),
            ),
            reason="property-generated correction",
            corrector="reviewer-δ",
        ),
        idempotency_key="correction",
    )
    return store, str(run.record_id)


def validate_typed_row(row: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    fields = schema["fields"]
    assert set(row) == {field["name"] for field in fields}
    for field in fields:
        value = row[field["name"]]
        value_type = field["value_type"]
        if value_type == "integer":
            assert isinstance(value, int) and not isinstance(value, bool)
        elif value_type == "boolean":
            assert isinstance(value, bool)
        elif value_type in {"string", "uuid", "timestamp"}:
            assert isinstance(value, str)
        allowed = field.get("allowed_values") or []
        if allowed:
            assert value in allowed


def parse_csv_cell(value: str, field: Mapping[str, Any]) -> Any:
    if field["csv_encoding"] == "canonical-json":
        return json.loads(value)
    if field["value_type"] == "integer":
        return int(value)
    if field["value_type"] == "boolean":
        assert value in {"true", "false"}
        return value == "true"
    return value


def import_csv_rows(export_root: Path) -> dict[str, dict[str, Any]]:
    manifest = json.loads((export_root / "csv" / "manifest.json").read_text(encoding="utf-8"))
    imported: dict[str, dict[str, Any]] = {}
    for record_type, schema in manifest["schemas"].items():
        fields = {field["name"]: field for field in schema["fields"]}
        with (export_root / "csv" / f"{record_type}.csv").open(
            encoding="utf-8", newline=""
        ) as stream:
            for raw in csv.DictReader(stream):
                row = {
                    name: parse_csv_cell(raw[name], field)
                    for name, field in fields.items()
                }
                validate_typed_row(row, schema)
                imported[row["record_id"]] = row
    return imported


def json_rows(document: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        row["record_id"]: row
        for rows in document["records"].values()
        for row in rows
    }


def distinct_availability_encodings(run_row: Mapping[str, Any]) -> set[bytes]:
    nested = run_row["effective_payload"]["nested"]
    return {
        canonical_payload_bytes(nested["unavailable"]),
        canonical_payload_bytes(nested["not_applicable"]),
        canonical_payload_bytes(nested["zero"]),
        canonical_payload_bytes(nested["empty"]),
    }
