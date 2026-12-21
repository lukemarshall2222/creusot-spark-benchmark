"""Public, versioned canonical-JSON models for the Linux worker protocol."""

from __future__ import annotations

import base64
from enum import StrEnum
from typing import Any, Literal

from pydantic import ConfigDict, Field, model_validator

from scbench.core import Hash, StrictModel, UtcInstant, canonical_payload_bytes, content_hash
from scbench.run.models import WorkerExecutionId

WORKER_PROTOCOL_VERSION = "worker-v1"
WORKER_SCHEMA_VERSION = "worker-wire-schema-v1"
EVIDENCE_MANIFEST_SCHEMA_VERSION = "worker-evidence-manifest-v1"
WORKER_SCHEMA_HASH_DOMAIN = "worker-public-schema-v1"
EVIDENCE_MANIFEST_HASH_DOMAIN = "worker-evidence-manifest-v1"
EVIDENCE_SIGNATURE_DOMAIN = b"worker-evidence-signature-v1\0"


class WorkerMessage(StrictModel):
    """A frozen wire value whose bytes are independent of the transport."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[WORKER_SCHEMA_VERSION] = WORKER_SCHEMA_VERSION
    protocol_version: Literal[WORKER_PROTOCOL_VERSION] = WORKER_PROTOCOL_VERSION

    def canonical_bytes(self) -> bytes:
        return canonical_payload_bytes(self)


class RequestBinding(StrictModel):
    """Replay and cross-execution binding carried by every execution request."""

    controller_identity: str = Field(min_length=1)
    worker_identity: str = Field(min_length=1)
    worker_execution_id: WorkerExecutionId
    plan_hash: Hash
    request_sequence: int | None = Field(default=None, ge=0)
    nonce: str | None = Field(default=None, min_length=16, max_length=256)
    sent_at: UtcInstant

    @model_validator(mode="after")
    def exactly_one_replay_value(self) -> "RequestBinding":
        if (self.request_sequence is None) == (self.nonce is None):
            raise ValueError("exactly one of request_sequence or nonce is required")
        return self


class CapabilityRequest(WorkerMessage):
    controller_identity: str = Field(min_length=1)
    worker_identity: str = Field(min_length=1)
    offered_protocol_versions: tuple[str, ...] = Field(min_length=1)
    request_sequence: int = Field(ge=0)
    sent_at: UtcInstant


class WorkerScientificCapabilities(StrictModel):
    launches_scientific_processes: Literal[True] = True
    solver_identity_observation: bool
    proof_cache_observation: bool
    hardware_observation: bool
    resource_limit_observation: bool
    gate_observation: bool
    path_round_trip: bool = False
    bind_mount_round_trip: bool = False
    executable_bit_round_trip: bool = False
    monotonic_clock_observation: bool = False
    process_cgroup_isolation: bool = False
    image_platform_observation: bool = False


class CapabilityResponse(WorkerMessage):
    worker_identity: str = Field(min_length=1)
    selected_protocol_version: str = Field(min_length=1)
    supported_protocol_versions: tuple[str, ...] = Field(min_length=1)
    operating_system: Literal["Linux"] = "Linux"
    architecture: str = Field(min_length=1)
    linux_kernel: str | None = None
    virtualization_mode: str | None = None
    emulation_mode: str | None = None
    provider_name: str | None = None
    provider_version: str | None = None
    allocated_cpu_count: int | None = Field(default=None, ge=1)
    allocated_memory_bytes: int | None = Field(default=None, ge=1)
    shared_filesystem_mode: str | None = None
    supported_image_platforms: frozenset[str] = Field(default_factory=frozenset)
    capabilities: WorkerScientificCapabilities


class SubmitRequest(WorkerMessage):
    binding: RequestBinding
    plan_bytes_base64: str = Field(min_length=1)

    @classmethod
    def from_plan_bytes(cls, *, binding: RequestBinding, plan_bytes: bytes) -> "SubmitRequest":
        return cls(binding=binding, plan_bytes_base64=base64.b64encode(plan_bytes).decode("ascii"))

    def plan_bytes(self) -> bytes:
        try:
            return base64.b64decode(self.plan_bytes_base64, validate=True)
        except ValueError as error:
            raise ValueError("plan_bytes_base64 is not valid canonical base64") from error


class WorkerStatus(StrEnum):
    ACCEPTED = "accepted"
    PREFLIGHT = "preflight"
    RUNNING = "running"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUSED = "refused"

    @property
    def terminal(self) -> bool:
        return self in {
            WorkerStatus.SUCCEEDED,
            WorkerStatus.FAILED,
            WorkerStatus.CANCELLED,
            WorkerStatus.REFUSED,
        }

    @property
    def rank(self) -> int:
        return {
            WorkerStatus.ACCEPTED: 0,
            WorkerStatus.PREFLIGHT: 1,
            WorkerStatus.RUNNING: 2,
            WorkerStatus.CANCELLING: 3,
            WorkerStatus.SUCCEEDED: 4,
            WorkerStatus.FAILED: 4,
            WorkerStatus.CANCELLED: 4,
            WorkerStatus.REFUSED: 4,
        }[self]


class WorkerObservationEvidence(StrictModel):
    """Scientific observations produced inside the worker, not the Controller."""

    solver_identities: tuple[dict[str, Any], ...] = ()
    proof_cache: dict[str, Any] = Field(default_factory=dict)
    hardware: dict[str, Any] = Field(default_factory=dict)
    resource_limits: dict[str, Any] = Field(default_factory=dict)
    gates: tuple[dict[str, Any], ...] = ()


class PreflightMismatch(StrictModel):
    kind: Literal[
        "worker-identity",
        "plan-hash",
        "configuration-lock-hash",
        "image-manifest-digest",
        "input-object-hash",
        "input-object-missing",
    ]
    subject: str = Field(min_length=1)
    expected: str = Field(min_length=1)
    observed: str = Field(min_length=1)


class SubmitResponse(WorkerMessage):
    worker_identity: str = Field(min_length=1)
    worker_execution_id: WorkerExecutionId
    plan_hash: Hash
    status: WorkerStatus
    heartbeat_sequence: int = Field(ge=0)
    mismatches: tuple[PreflightMismatch, ...] = ()


class StatusRequest(WorkerMessage):
    binding: RequestBinding


class StatusResponse(WorkerMessage):
    worker_identity: str = Field(min_length=1)
    worker_execution_id: WorkerExecutionId
    plan_hash: Hash
    status: WorkerStatus
    heartbeat_sequence: int = Field(ge=0)
    heartbeat_at: UtcInstant
    observations: WorkerObservationEvidence = Field(default_factory=WorkerObservationEvidence)
    terminal_evidence_digest: Hash | None = None


class CancelRequest(WorkerMessage):
    binding: RequestBinding
    reason: str = Field(min_length=1)


class CancelResponse(StatusResponse):
    cancellation_recorded: Literal[True] = True


class ReconcileRequest(WorkerMessage):
    binding: RequestBinding


class ReconcileResponse(StatusResponse):
    compatible_execution_found: bool


class EvidenceRequest(WorkerMessage):
    binding: RequestBinding


class OutputObject(StrictModel):
    object_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    content_hash: Hash
    byte_size: int = Field(ge=0)


class SignatureMetadata(StrictModel):
    algorithm: str = Field(min_length=1)
    signing_key_reference: str = Field(min_length=1)
    signature_base64: str = Field(min_length=1)


class EvidenceManifest(StrictModel):
    """Canonical terminal evidence authenticated by signature or manifest root."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[EVIDENCE_MANIFEST_SCHEMA_VERSION] = EVIDENCE_MANIFEST_SCHEMA_VERSION
    worker_identity: str = Field(min_length=1)
    worker_execution_id: WorkerExecutionId
    plan_hash: Hash
    terminal_status: WorkerStatus
    output_objects: tuple[OutputObject, ...] = ()
    observations: WorkerObservationEvidence = Field(default_factory=WorkerObservationEvidence)
    signature: SignatureMetadata | None = None
    rooted_hash: Hash | None = None

    @model_validator(mode="after")
    def terminal_and_exact_authentication(self) -> "EvidenceManifest":
        if not self.terminal_status.terminal:
            raise ValueError("Evidence Manifest status must be terminal")
        if (self.signature is None) == (self.rooted_hash is None):
            raise ValueError("exactly one signature or rooted_hash is required")
        object_ids = [item.object_id for item in self.output_objects]
        if len(object_ids) != len(set(object_ids)):
            raise ValueError("Evidence Manifest output object IDs must be unique")
        return self

    def unsigned_bytes(self) -> bytes:
        values = self.model_dump(mode="python", exclude={"signature", "rooted_hash"})
        return canonical_payload_bytes(values)

    def canonical_bytes(self) -> bytes:
        return canonical_payload_bytes(self)

    def manifest_digest(self) -> Hash:
        return Hash.from_hex(content_hash(EVIDENCE_MANIFEST_HASH_DOMAIN, self.canonical_bytes()))


class EvidenceResponse(WorkerMessage):
    worker_identity: str = Field(min_length=1)
    worker_execution_id: WorkerExecutionId
    plan_hash: Hash
    manifest: EvidenceManifest


WIRE_MESSAGE_MODELS = (
    CapabilityRequest,
    CapabilityResponse,
    SubmitRequest,
    SubmitResponse,
    StatusRequest,
    StatusResponse,
    CancelRequest,
    CancelResponse,
    ReconcileRequest,
    ReconcileResponse,
    EvidenceRequest,
    EvidenceResponse,
    EvidenceManifest,
)


def public_worker_schemas() -> dict[str, dict[str, Any]]:
    """Return public schemas and deterministic hashes for publication."""

    result: dict[str, dict[str, Any]] = {}
    for model in WIRE_MESSAGE_MODELS:
        schema = model.model_json_schema()
        schema_bytes = canonical_payload_bytes(schema)
        result[model.__name__] = {
            "schema_version": WORKER_SCHEMA_VERSION,
            "content_hash": content_hash(WORKER_SCHEMA_HASH_DOMAIN, schema_bytes),
            "schema": schema,
        }
    return result
