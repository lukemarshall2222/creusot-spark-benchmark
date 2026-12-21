"""Deterministic schema-versioned Parquet detail objects."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import polars as pl
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from scbench.archive.fs import ArtifactArchive
from scbench.core import DetailObjectRef, Hash


class DetailRole(StrEnum):
    ROOT_GOALS = "root-goals"
    ATTEMPT_TREES = "attempt-trees"
    SOLVER_ATTEMPTS = "solver-attempts"
    SOLVER_INPUTS = "solver-inputs"


@dataclass(frozen=True, slots=True)
class DetailSchema:
    version: str
    arrow_schema: pa.Schema
    sort_keys: tuple[str, ...]


def _schema(fields: list[tuple[str, pa.DataType]], *, role: str, version: str) -> pa.Schema:
    return pa.schema(
        [pa.field(name, data_type, nullable=True) for name, data_type in fields],
        metadata={
            b"scbench.detail_role": role.encode("ascii"),
            b"scbench.schema_version": version.encode("ascii"),
        },
    )


DETAIL_SCHEMAS: dict[DetailRole, DetailSchema] = {
    DetailRole.ROOT_GOALS: DetailSchema(
        "root-goals-v1",
        _schema(
            [
                ("run_id", pa.string()),
                ("goal_id", pa.string()),
                ("native_id", pa.string()),
                ("source_path", pa.string()),
                ("source_line", pa.int64()),
                ("source_column", pa.int64()),
                ("enclosing_item", pa.string()),
                ("label", pa.string()),
                ("category", pa.string()),
                ("outcome", pa.string()),
                ("cache_origin", pa.string()),
                ("proof_means", pa.string()),
                ("normalized_fingerprint", pa.string()),
                ("evidence_json", pa.string()),
            ],
            role=DetailRole.ROOT_GOALS.value,
            version="root-goals-v1",
        ),
        ("run_id", "goal_id"),
    ),
    DetailRole.ATTEMPT_TREES: DetailSchema(
        "attempt-trees-v1",
        _schema(
            [
                ("run_id", pa.string()),
                ("goal_id", pa.string()),
                ("node_id", pa.string()),
                ("parent_node_id", pa.string()),
                ("path", pa.string()),
                ("transformation", pa.string()),
                ("sibling_index", pa.int64()),
                ("subgoal_fingerprint", pa.string()),
                ("outcome", pa.string()),
                ("solver_attempt_ids_json", pa.string()),
                ("evidence_json", pa.string()),
            ],
            role=DetailRole.ATTEMPT_TREES.value,
            version="attempt-trees-v1",
        ),
        ("run_id", "goal_id", "path", "node_id"),
    ),
    DetailRole.SOLVER_ATTEMPTS: DetailSchema(
        "solver-attempts-v2",
        _schema(
            [
                ("run_id", pa.string()),
                ("attempt_id", pa.string()),
                ("goal_id", pa.string()),
                ("node_id", pa.string()),
                ("solver_name", pa.string()),
                ("solver_version", pa.string()),
                ("solver_binary_hash", pa.string()),
                ("raw_result", pa.string()),
                ("result", pa.string()),
                ("solver_time_ms", pa.int64()),
                ("resource_count", pa.int64()),
                ("solver_input_hash", pa.string()),
                ("normalization_json", pa.string()),
                ("evidence_json", pa.string()),
            ],
            role=DetailRole.SOLVER_ATTEMPTS.value,
            version="solver-attempts-v2",
        ),
        ("run_id", "goal_id", "node_id", "attempt_id"),
    ),
    DetailRole.SOLVER_INPUTS: DetailSchema(
        "solver-inputs-v2",
        _schema(
            [
                ("run_id", pa.string()),
                ("input_id", pa.string()),
                ("attempt_id", pa.string()),
                ("goal_id", pa.string()),
                ("node_id", pa.string()),
                ("solver_name", pa.string()),
                ("solver_version", pa.string()),
                ("solver_binary_hash", pa.string()),
                ("language", pa.string()),
                ("byte_size", pa.int64()),
                ("assertion_count", pa.int64()),
                ("quantified_formula_count", pa.int64()),
                ("declared_symbol_count", pa.int64()),
                ("counting_rules_version", pa.string()),
                ("artifact_hash", pa.string()),
                ("measurement_state_json", pa.string()),
            ],
            role=DetailRole.SOLVER_INPUTS.value,
            version="solver-inputs-v2",
        ),
        ("run_id", "goal_id", "node_id", "attempt_id", "input_id"),
    ),
}


class DetailObjectError(ValueError):
    """Raised when detail content or its archived representation is invalid."""


def _to_arrow_table(
    role: DetailRole,
    rows: pl.DataFrame | Iterable[Mapping[str, Any]],
) -> pa.Table:
    detail_schema = DETAIL_SCHEMAS[role]
    names = detail_schema.arrow_schema.names
    if isinstance(rows, pl.DataFrame):
        supplied = set(rows.columns)
        records = rows.to_dicts()
    else:
        records = [dict(row) for row in rows]
        supplied = set().union(*(record.keys() for record in records)) if records else set()
    unknown = supplied - set(names)
    if unknown:
        raise DetailObjectError(f"unknown {role.value} detail columns: {sorted(unknown)!r}")
    normalized = [{name: record.get(name) for name in names} for record in records]
    try:
        table = pa.Table.from_pylist(normalized, schema=detail_schema.arrow_schema)
    except (pa.ArrowInvalid, pa.ArrowTypeError) as error:
        raise DetailObjectError(str(error)) from error
    if table.num_rows:
        indices = pc.sort_indices(
            table,
            sort_keys=[(key, "ascending") for key in detail_schema.sort_keys],
            null_placement="at_end",
        )
        table = table.take(indices)
    return table


def deterministic_parquet_bytes(
    role: DetailRole | str,
    rows: pl.DataFrame | Iterable[Mapping[str, Any]],
) -> tuple[bytes, int, str]:
    """Serialize logical rows with fixed schema, ordering, and writer options."""

    selected = DetailRole(role)
    table = _to_arrow_table(selected, rows)
    destination = io.BytesIO()
    pq.write_table(
        table,
        destination,
        version="2.6",
        compression="zstd",
        compression_level=9,
        use_dictionary=False,
        write_statistics=False,
        data_page_version="1.0",
        row_group_size=65_536,
        use_byte_stream_split=False,
        write_page_index=False,
    )
    return destination.getvalue(), table.num_rows, DETAIL_SCHEMAS[selected].version


def write_detail_object(
    archive: ArtifactArchive,
    role: DetailRole | str,
    rows: pl.DataFrame | Iterable[Mapping[str, Any]],
) -> DetailObjectRef:
    selected = DetailRole(role)
    content, row_count, schema_version = deterministic_parquet_bytes(selected, rows)
    archived = archive.put_bytes(content)
    return DetailObjectRef(
        role=selected.value,
        row_count=row_count,
        schema_version=schema_version,
        byte_size=archived.byte_size,
        content_hash=archived.content_hash,
    )


def _read_object_bytes(archive: ArtifactArchive, reference: DetailObjectRef) -> bytes:
    with archive.open_object(reference.content_hash) as source:
        content = source.read()
    actual = Hash.from_hex(hashlib.sha256(content).hexdigest())
    if actual != reference.content_hash:
        raise DetailObjectError(
            f"detail object hash mismatch: expected {reference.content_hash.hex}, got {actual.hex}"
        )
    if len(content) != reference.byte_size:
        raise DetailObjectError(
            f"detail object size mismatch: expected {reference.byte_size}, got {len(content)}"
        )
    return content


def validate_detail_object(archive: ArtifactArchive, reference: DetailObjectRef) -> None:
    try:
        role = DetailRole(reference.role)
    except ValueError as error:
        raise DetailObjectError(f"unknown detail role {reference.role!r}") from error
    specification = DETAIL_SCHEMAS[role]
    if reference.schema_version != specification.version:
        raise DetailObjectError(
            f"detail schema version mismatch: expected {specification.version}, got {reference.schema_version}"
        )
    content = _read_object_bytes(archive, reference)
    try:
        parquet = pq.ParquetFile(io.BytesIO(content))
        schema = parquet.schema_arrow
    except (pa.ArrowInvalid, OSError) as error:
        raise DetailObjectError(f"invalid Parquet detail object: {error}") from error
    if not schema.equals(specification.arrow_schema, check_metadata=True):
        raise DetailObjectError("detail object schema or metadata does not match its role and version")
    if parquet.metadata.num_rows != reference.row_count:
        raise DetailObjectError(
            f"detail row count mismatch: expected {reference.row_count}, got {parquet.metadata.num_rows}"
        )


def read_detail_object(archive: ArtifactArchive, reference: DetailObjectRef) -> pl.DataFrame:
    validate_detail_object(archive, reference)
    content = _read_object_bytes(archive, reference)
    return pl.read_parquet(io.BytesIO(content))
