"""Strict corpus Task definitions and immutable registered Task versions."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, JsonValue, field_validator

from scbench.core import (
    ExperimentalCondition,
    Hash,
    IntegerSemantics,
    Permission,
    PortDirection,
    PropertyLevel,
    SeedSource,
    StrictModel,
    TerminationScope,
    Tool,
    Track,
    canonical_payload_bytes,
)

TASK_SCHEMA_VERSION = "task-schema-v1"
TASK_HASH_DOMAIN = "task-version-v1"


class ContentAddressedSource(StrictModel):
    """A repository-relative source or bundle protected by its content hash."""

    repository_path: str = Field(min_length=1)
    content_hash: Hash

    @field_validator("repository_path")
    @classmethod
    def validate_repository_path(cls, value: str) -> str:
        if value.startswith("/") or ".." in value.split("/"):
            raise ValueError("repository_path must be repository-relative")
        return value


class NeutralSpecification(StrictModel):
    statement: str = Field(min_length=1)


class ToolSpecification(StrictModel):
    statement: str = Field(min_length=1)
    source: ContentAddressedSource


class JsonFixture(StrictModel):
    kind: Literal["json"]
    value: JsonValue

    @field_validator("value")
    @classmethod
    def validate_canonical_json(cls, value: JsonValue) -> JsonValue:
        # Reject non-finite floats even though Python's JSON value type admits them.
        canonical_payload_bytes(value)
        return value


class BinaryFixture(StrictModel):
    kind: Literal["binary"]
    content_hash: Hash
    media_type: str = Field(min_length=1)
    byte_size: int = Field(ge=0)


DataFixture = Annotated[JsonFixture | BinaryFixture, Field(discriminator="kind")]


class ExpectedError(StrictModel):
    kind: str = Field(min_length=1)


class TestVector(StrictModel):
    test_vector_id: str = Field(min_length=1)
    input: DataFixture
    expected_output: DataFixture | None = None
    expected_error: ExpectedError | None = None


class WorkloadInput(StrictModel):
    input: DataFixture
    expected_output: DataFixture


class Workload(StrictModel):
    inputs: list[WorkloadInput]


class BaselineLanguage(StrEnum):
    C = "C"
    PLAIN_RUST = "plain Rust"


class UnverifiedBaseline(StrictModel):
    language: BaselineLanguage
    source: ContentAddressedSource


class ProverSettingsReference(StrictModel):
    tool: Tool
    condition: ExperimentalCondition
    settings_id: str = Field(min_length=1)


class ConcurrencyProperty(StrictModel):
    property_id: str = Field(min_length=1)
    statement: str = Field(min_length=1)


class TaskDefinition(StrictModel):
    """The complete author-supplied definition whose fields are content-addressed."""

    task_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    track: Track
    neutral_specification: NeutralSpecification
    spark_specification: ToolSpecification
    creusot_specification: ToolSpecification
    integer_semantics: IntegerSemantics
    property_levels: list[PropertyLevel]
    termination_scope: TerminationScope
    interactive_proof: Permission
    escape_hatches: Permission
    prover_settings: list[ProverSettingsReference]
    test_vectors: list[TestVector]
    workload: Workload
    unverified_baseline: UnverifiedBaseline
    seed_source: SeedSource
    port_direction: PortDirection
    feature_tags: list[str] = Field(default_factory=list)
    concurrency_properties: list[ConcurrencyProperty] = Field(default_factory=list)


class ConfigurationVersionReference(StrictModel):
    version: str = Field(min_length=1)
    content_hash: Hash


class TaskVersionReference(StrictModel):
    task_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    # Run Records include the immutable Task hash. Request documents created
    # before resolution may omit it; reproduction refuses such an old record.
    content_hash: Hash | None = None


class TaskVersion(TaskDefinition):
    """An immutable registered Task definition and its registration provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[TASK_SCHEMA_VERSION] = TASK_SCHEMA_VERSION
    registration_configuration: ConfigurationVersionReference
    content_hash: Hash
