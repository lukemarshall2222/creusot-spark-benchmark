from datetime import datetime, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from scbench.core import (
    CpuTimeMs,
    DetailObjectRef,
    EvidenceRef,
    ExclusionFlagReason,
    Hash,
    SourceLocation,
    StrictModel,
    Unavailable,
    UtcInstant,
    VersionedRuleRef,
    WallClockTimeMs,
)


class ExampleModel(StrictModel):
    count: int


def test_hash_requires_lowercase_sha256_hex() -> None:
    digest = Hash(hex="ab" * 32)

    assert digest.algorithm == "sha256"
    assert str(digest) == "ab" * 32
    with pytest.raises(ValidationError):
        Hash(hex="AB" * 32)


def test_utc_instant_requires_utc_and_millisecond_precision() -> None:
    instant = UtcInstant("2025-01-02T03:04:05.678Z")

    assert instant.root == datetime(2025, 1, 2, 3, 4, 5, 678000, tzinfo=timezone.utc)
    assert str(instant) == "2025-01-02T03:04:05.678Z"
    assert instant.model_dump_json() == '"2025-01-02T03:04:05.678Z"'

    with pytest.raises(ValidationError):
        UtcInstant("2025-01-02T03:04:05.678")
    with pytest.raises(ValidationError):
        UtcInstant("2025-01-02T03:04:05.678001Z")


def test_cpu_and_wall_clock_values_are_distinct_tags() -> None:
    cpu = CpuTimeMs(12)
    wall = WallClockTimeMs(12)

    assert type(cpu) is CpuTimeMs
    assert type(wall) is WallClockTimeMs
    assert cpu.root == wall.root == 12


def test_unavailable_states_require_their_corresponding_fields() -> None:
    value = Unavailable[int].with_value(0)
    unavailable = Unavailable[int].unavailable("not-reported")
    not_applicable = Unavailable[int].not_applicable("wrong-tool")

    assert value.model_dump() == {
        "state": "value",
        "value": 0,
        "reason_code": None,
        "detail": None,
    }
    assert unavailable.state == "unavailable"
    assert not_applicable.state == "not_applicable"
    with pytest.raises(ValidationError):
        Unavailable[int](state="unavailable")
    with pytest.raises(ValidationError):
        Unavailable[int](state="value", value=0, reason_code="unexpected")


def test_source_and_evidence_references_are_strict_and_structured() -> None:
    digest = Hash(hex="01" * 32)
    location = SourceLocation(
        repo_path="src/example.rs", line=4, column=None, end_line=6
    )
    evidence = EvidenceRef(
        record_id=UUID("01234567-89ab-cdef-0123-456789abcdef"),
        artifact_hash=digest,
        artifact_path="logs/tool.out",
    )
    rule = VersionedRuleRef(id="goal-categories", version="1", content_hash=digest)
    detail = DetailObjectRef(
        role="solver-attempts",
        row_count=0,
        schema_version="1",
        byte_size=0,
        content_hash=digest,
    )

    assert location.column is None
    assert evidence.artifact_hash == digest
    assert rule.content_hash == detail.content_hash
    with pytest.raises(ValidationError):
        SourceLocation(repo_path="../outside", line=1)
    with pytest.raises(ValidationError):
        EvidenceRef()


def test_strict_model_and_closed_enums_reject_unknown_values() -> None:
    with pytest.raises(ValidationError):
        ExampleModel(count=1, extra_field=True)
    with pytest.raises(ValueError):
        ExclusionFlagReason("some-new-reason")

    assert len(ExclusionFlagReason) == 16
