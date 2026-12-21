"""Strict common value types used by record and configuration models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, Literal, Self, TypeVar
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    field_serializer,
    field_validator,
    model_validator,
)

from scbench.core.enums import ExclusionFlagReason

T = TypeVar("T")


class StrictModel(BaseModel):
    """Base model that rejects fields outside its declared schema."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Hash(StrictModel):
    """A lowercase SHA-256 digest with an explicit algorithm tag."""

    algorithm: Literal["sha256"] = "sha256"
    hex: str

    @field_validator("hex")
    @classmethod
    def validate_hex(cls, value: str) -> str:
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("hash must contain exactly 64 lowercase hexadecimal characters")
        return value

    @classmethod
    def from_hex(cls, value: str) -> Self:
        return cls(hex=value)

    def __str__(self) -> str:
        return self.hex


class UtcInstant(RootModel[datetime]):
    """An RFC 3339 UTC instant with exact millisecond precision."""

    @model_validator(mode="before")
    @classmethod
    def validate_instant(cls, value: Any) -> Any:
        if isinstance(value, dict) and set(value) == {"root"}:
            value = value["root"]
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if not isinstance(value, datetime):
            raise ValueError("UTC instant must be a datetime or RFC 3339 string")
        if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
            raise ValueError("UTC instant must include a UTC offset")
        if value.microsecond % 1_000:
            raise ValueError("UTC instant must have millisecond precision")
        return value.astimezone(timezone.utc)

    @field_serializer("root")
    def serialize_instant(self, value: datetime) -> str:
        return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def __str__(self) -> str:
        return self.root.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class DurationMs(RootModel[int]):
    """A non-negative duration represented as integer milliseconds."""

    @field_validator("root")
    @classmethod
    def validate_duration(cls, value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("duration must be an integer number of milliseconds")
        if value < 0:
            raise ValueError("duration cannot be negative")
        return value


class CpuTimeMs(DurationMs):
    """A CPU-time duration, distinct from elapsed wall-clock time."""


class WallClockTimeMs(DurationMs):
    """An elapsed wall-clock duration, distinct from CPU time."""


class Unavailable(StrictModel, Generic[T]):
    """A value or an explicit unavailable/not-applicable state."""

    state: Literal["value", "unavailable", "not_applicable"]
    value: T | None = None
    reason_code: str | None = None
    detail: str | None = None

    @model_validator(mode="after")
    def validate_state_fields(self) -> Self:
        if self.state == "value":
            if self.value is None:
                raise ValueError("value state requires a value")
            if self.reason_code is not None or self.detail is not None:
                raise ValueError("value state cannot carry a reason or detail")
        else:
            if self.value is not None:
                raise ValueError("non-value states cannot carry a value")
            if self.reason_code is None or not self.reason_code.strip():
                raise ValueError("non-value states require a reason code")
        return self

    @classmethod
    def with_value(cls, value: T) -> Self:
        return cls(state="value", value=value)

    @classmethod
    def unavailable(cls, reason_code: str, detail: str | None = None) -> Self:
        return cls(state="unavailable", reason_code=reason_code, detail=detail)

    @classmethod
    def not_applicable(cls, reason_code: str, detail: str | None = None) -> Self:
        return cls(state="not_applicable", reason_code=reason_code, detail=detail)


class SourceLocation(StrictModel):
    repo_path: str = Field(min_length=1)
    line: int = Field(ge=1)
    column: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    end_column: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.repo_path.startswith("/") or ".." in self.repo_path.split("/"):
            raise ValueError("repo_path must be a repository-relative path")
        if self.end_line is None and self.end_column is not None:
            raise ValueError("end_column requires end_line")
        if self.end_line is not None and self.end_line < self.line:
            raise ValueError("end_line cannot precede line")
        if (
            self.end_line == self.line
            and self.column is not None
            and self.end_column is not None
            and self.end_column < self.column
        ):
            raise ValueError("end_column cannot precede column on the same line")
        return self


class EvidenceRef(StrictModel):
    record_id: UUID | None = None
    artifact_hash: Hash | None = None
    artifact_path: str | None = None
    json_pointer: str | None = None

    @model_validator(mode="after")
    def require_reference(self) -> Self:
        if not any(
            value is not None
            for value in (
                self.record_id,
                self.artifact_hash,
                self.artifact_path,
                self.json_pointer,
            )
        ):
            raise ValueError("evidence reference must identify at least one source")
        return self


class ExclusionFlag(StrictModel):
    """Stable structured evidence for one gate acceptance criterion."""

    reason_code: ExclusionFlagReason
    gate: str = Field(min_length=1)
    criterion: str = Field(min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)
    record_refs: tuple[UUID, ...] = ()
    artifact_refs: tuple[EvidenceRef, ...] = ()


class VersionedRuleRef(StrictModel):
    id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    content_hash: Hash


class DetailObjectRef(StrictModel):
    role: str = Field(min_length=1)
    row_count: int = Field(ge=0)
    schema_version: str = Field(min_length=1)
    byte_size: int = Field(ge=0)
    content_hash: Hash
