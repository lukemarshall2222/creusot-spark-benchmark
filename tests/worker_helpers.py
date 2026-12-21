from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from uuid import UUID, uuid4

from scbench.config import (
    CONFIGURATION_HASH_DOMAIN,
    ApprovalStatus,
    CredentialRotationReference,
    EvidenceTrustMode,
    RequestReplayMode,
    WorkerTrustPolicy,
)
from scbench.core import Hash, UtcInstant, content_hash
from scbench.corpus.models import ConfigurationVersionReference
from scbench.run import ExecutionPlan, ExecutionStage, InputObjectRef
from scbench.worker import AuthenticatedPeer
from tests.run_helpers import request

CONTROLLER_IDENTITY = "spiffe://scbench/controller"
WORKER_IDENTITY = "spiffe://scbench/worker-1"
CONFIGURATION_LOCK = b'{"configuration":"study-1"}'
INPUT_BYTES = b"immutable input\n"
IMAGE_DIGEST = Hash.from_hex(content_hash("worker-test-image-v1", b"image"))


def raw_hash(value: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(value).hexdigest())


def trust_policy(
    *,
    evidence_mode: EvidenceTrustMode = EvidenceTrustMode.CONTENT_HASH_ROOT,
    replay_mode: RequestReplayMode = RequestReplayMode.SEQUENCE,
) -> WorkerTrustPolicy:
    return WorkerTrustPolicy(
        approved_protocol_versions=frozenset({"worker-v1"}),
        authorized_worker_identities=frozenset({WORKER_IDENTITY}),
        authorized_controller_identities=frozenset({CONTROLLER_IDENTITY}),
        certificate_issuer_references=frozenset({"commonName=scbench-test-ca"}),
        certificate_rotation_reference=CredentialRotationReference(
            reference_id="vault/pki/worker", rotation_policy_ref="rotation/30d"
        ),
        revocation_policy_reference="pki/crl-and-ocsp-v1",
        evidence_trust_mode=evidence_mode,
        replay_mode=replay_mode,
        allow_authenticated_unix_socket=True,
        unix_uid_identities={"1000": WORKER_IDENTITY},
    )


def peer(identity: str, *, mechanism: str = "mutual-tls") -> AuthenticatedPeer:
    return AuthenticatedPeer(
        identity=identity,
        mechanism=mechanism,
        issuer_reference="commonName=scbench-test-ca",
        credential_rotation_reference="vault/pki/worker",
        revocation_policy_reference="pki/crl-and-ocsp-v1",
    )


def plan(
    *,
    worker_execution_id: UUID | None = None,
    worker_identity: str = WORKER_IDENTITY,
    input_bytes: bytes = INPUT_BYTES,
) -> ExecutionPlan:
    run_request = request()
    return ExecutionPlan.create(
        request_id=run_request.request_id,
        request=run_request,
        worker_execution_id=worker_execution_id or uuid4(),
        assigned_worker_identity=worker_identity,
        configuration=ConfigurationVersionReference(
            version="study-1",
            content_hash=Hash.from_hex(
                content_hash(CONFIGURATION_HASH_DOMAIN, CONFIGURATION_LOCK)
            ),
        ),
        platform="linux/amd64",
        image_manifest_digest=IMAGE_DIGEST,
        input_objects=(
            InputObjectRef(
                object_id="source-snapshot",
                role="source",
                content_hash=raw_hash(input_bytes),
            ),
        ),
        stages=(ExecutionStage(stage_id="prove", argv=("scientific-tool",)),),
        tracer="exec-observer",
    )
