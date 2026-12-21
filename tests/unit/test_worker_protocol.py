from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from scbench.config import EvidenceTrustMode
from scbench.core import Hash, UtcInstant, canonical_payload_bytes
from scbench.ops import DispatchState, InMemoryOperationsStore
from scbench.store import InMemoryResultsStore, RecordType
from scbench.worker import (
    AuthenticationError,
    AuthorizationError,
    CancelRequest,
    ControllerWorkerClient,
    EvidenceVerificationResult,
    LinuxWorkerService,
    OutputObject,
    ReplayError,
    RequestBinding,
    StatusRequest,
    WorkerLaunchResult,
    WorkerObservationEvidence,
    WorkerPreflight,
    WorkerStatus,
    create_rooted_manifest,
    create_signed_manifest,
    parse_verified_certificate_identity,
    public_worker_schemas,
    verify_evidence_manifest,
)
from tests.worker_helpers import (
    CONFIGURATION_LOCK,
    CONTROLLER_IDENTITY,
    IMAGE_DIGEST,
    INPUT_BYTES,
    WORKER_IDENTITY,
    peer,
    plan,
    raw_hash,
    trust_policy,
)


def instant() -> UtcInstant:
    return UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))


def service_for(
    execution_plan,
    *,
    operations=None,
    results=None,
    launcher=None,
    configuration_lock=CONFIGURATION_LOCK,
    image_digest=IMAGE_DIGEST,
    objects=None,
    policy=None,
    cancels=None,
    signer=None,
):
    object_values = {"source-snapshot": INPUT_BYTES} if objects is None else objects
    preflight = WorkerPreflight(
        object_loader=object_values.get,
        results_store=results,
    )
    return LinuxWorkerService(
        worker_identity=WORKER_IDENTITY,
        architecture="x86_64",
        policy=policy or trust_policy(),
        preflight=preflight,
        configuration_lock_loader=lambda _plan: configuration_lock,
        image_manifest_inspector=lambda _plan: image_digest,
        launcher=launcher or (lambda _plan: WorkerLaunchResult(status=WorkerStatus.RUNNING)),
        canceller=(lambda item: cancels.append(item)) if cancels is not None else None,
        evidence_signer=signer,
    )


def client_for(service, operations, *, policy=None, output_objects=None, verifier=None):
    return ControllerWorkerClient(
        service=service,
        operations=operations,
        policy=policy or trust_policy(),
        controller_peer=peer(CONTROLLER_IDENTITY),
        authenticated_worker_peer=peer(WORKER_IDENTITY),
        worker_identity=WORKER_IDENTITY,
        output_object_loader=(output_objects or {}).get,
        signature_verifier=verifier,
    )


def test_public_wire_schemas_and_execution_plan_bytes_are_deterministic() -> None:
    execution_plan = plan()
    local_bytes = execution_plan.canonical_bytes()
    remote_bytes = execution_plan.canonical_bytes()
    parsed = type(execution_plan).from_canonical_bytes(remote_bytes, execution_plan.plan_hash)

    assert local_bytes == remote_bytes
    assert parsed == execution_plan
    assert execution_plan.verify_hash()
    first = public_worker_schemas()
    second = public_worker_schemas()
    assert canonical_payload_bytes(first) == canonical_payload_bytes(second)
    assert {item["schema_version"] for item in first.values()} == {"worker-wire-schema-v1"}


def test_dispatch_is_persisted_before_launch_and_returns_worker_observations() -> None:
    execution_plan = plan()
    operations = InMemoryOperationsStore()
    execution_id = uuid4()
    operations.enqueue(execution_id, {"request": "run"}, idempotency_key=str(execution_id))
    output = b"terminal evidence\n"
    output_ref = OutputObject(
        object_id="result", role="tool-log", content_hash=raw_hash(output), byte_size=len(output)
    )

    def launch(received):
        persisted = operations.get_dispatch(received.worker_execution_id.root)
        assert persisted.canonical_plan_bytes == received.canonical_bytes()
        return WorkerLaunchResult(
            status=WorkerStatus.SUCCEEDED,
            output_objects=(output_ref,),
            observations=WorkerObservationEvidence(
                solver_identities=({"name": "z3", "hash": "worker-observed"},),
                proof_cache={"isolated": True},
                hardware={"class": "worker-class"},
                resource_limits={"cgroup": "observed"},
                gates=({"gate": "settings", "passed": True},),
            ),
        )

    service = service_for(execution_plan, operations=operations, launcher=launch)
    client = client_for(service, operations, output_objects={"result": output})

    capability = client.inspect_capability()
    response = client.dispatch(execution_id, execution_plan)
    verification = client.retrieve_and_verify_evidence(execution_plan)

    assert capability.operating_system == "Linux"
    assert response.status == WorkerStatus.SUCCEEDED
    assert verification.accepted and verification.accepted_object_ids == ("result",)
    dispatch = operations.get_dispatch(execution_plan.worker_execution_id.root)
    assert dispatch.state == DispatchState.SUCCEEDED
    assert dispatch.terminal_evidence_digest is not None


def test_worker_preflight_collects_every_mismatch_and_appends_one_refusal() -> None:
    execution_plan = plan()
    results = InMemoryResultsStore()
    checker = WorkerPreflight(object_loader=lambda _object_id: b"corrupt", results_store=results)
    changed_bytes = execution_plan.canonical_bytes() + b" "

    first = checker.verify(
        plan=execution_plan,
        received_plan_bytes=changed_bytes,
        authenticated_worker_identity="spiffe://scbench/worker/wrong",
        configuration_lock_bytes=b"wrong lock",
        observed_image_manifest_digest=raw_hash(b"wrong image"),
    )
    second = checker.verify(
        plan=execution_plan,
        received_plan_bytes=changed_bytes,
        authenticated_worker_identity="spiffe://scbench/worker/wrong",
        configuration_lock_bytes=b"wrong lock",
        observed_image_manifest_digest=raw_hash(b"wrong image"),
    )

    assert not first.accepted
    assert {item.kind for item in first.mismatches} == {
        "worker-identity",
        "plan-hash",
        "configuration-lock-hash",
        "image-manifest-digest",
        "input-object-hash",
    }
    assert second.refused_record == first.refused_record
    assert len(results.records(RecordType.REFUSED_RUN)) == 1
    assert first.refused_record is not None
    assert first.refused_record.no_verification_process_started


def test_preflight_refusal_never_invokes_launcher() -> None:
    execution_plan = plan()
    operations = InMemoryOperationsStore()
    execution_id = uuid4()
    operations.enqueue(execution_id, {}, idempotency_key=str(execution_id))
    launches: list[object] = []
    results = InMemoryResultsStore()
    service = service_for(
        execution_plan,
        results=results,
        configuration_lock=b"wrong",
        image_digest=raw_hash(b"wrong"),
        objects={},
        launcher=lambda item: launches.append(item) or WorkerLaunchResult(status=WorkerStatus.SUCCEEDED),
    )
    response = client_for(service, operations).dispatch(execution_id, execution_plan)

    assert response.status == WorkerStatus.REFUSED
    assert launches == []
    assert {item.kind for item in response.mismatches} == {
        "configuration-lock-hash", "image-manifest-digest", "input-object-missing"
    }
    assert len(results.records(RecordType.REFUSED_RUN)) == 1


def test_authorization_replay_and_certificate_parsing_fail_closed() -> None:
    policy = trust_policy()
    certificate = {
        "issuer": ((('commonName', 'scbench-test-ca'),),),
        "subjectAltName": (("URI", WORKER_IDENTITY),),
    }
    authenticated = parse_verified_certificate_identity(
        certificate, policy, revocation_checker=lambda _certificate: True
    )
    assert authenticated.identity == WORKER_IDENTITY

    with pytest.raises(AuthenticationError, match="exactly one URI"):
        parse_verified_certificate_identity(
            {**certificate, "subjectAltName": (("URI", WORKER_IDENTITY), ("URI", "spiffe://other"))},
            policy,
            revocation_checker=lambda _certificate: True,
        )
    with pytest.raises(AuthenticationError, match="revoked"):
        parse_verified_certificate_identity(
            certificate, policy, revocation_checker=lambda _certificate: False
        )

    execution_plan = plan()
    service = service_for(execution_plan, policy=policy)
    binding = RequestBinding(
        controller_identity=CONTROLLER_IDENTITY,
        worker_identity=WORKER_IDENTITY,
        worker_execution_id=execution_plan.worker_execution_id,
        plan_hash=execution_plan.plan_hash,
        request_sequence=1,
        sent_at=instant(),
    )
    # Seed a valid execution with a direct submit through a client.
    operations = InMemoryOperationsStore()
    execution_id = uuid4()
    operations.enqueue(execution_id, {}, idempotency_key=str(execution_id))
    client_for(service, operations, policy=policy).dispatch(execution_id, execution_plan)
    request = StatusRequest(binding=binding.model_copy(update={"request_sequence": 100}))
    service.status(request, peer(CONTROLLER_IDENTITY))
    with pytest.raises(ReplayError, match="stale"):
        service.status(request, peer(CONTROLLER_IDENTITY))
    with pytest.raises(AuthorizationError):
        service.status(
            StatusRequest(binding=binding.model_copy(update={"request_sequence": 101})),
            peer("spiffe://unauthorized/controller"),
        )


def test_status_is_monotonic_and_cancel_is_idempotent() -> None:
    execution_plan = plan()
    operations = InMemoryOperationsStore()
    execution_id = uuid4()
    operations.enqueue(execution_id, {}, idempotency_key=str(execution_id))
    cancellations: list[object] = []
    service = service_for(execution_plan, cancels=cancellations)
    client = client_for(service, operations)
    client.dispatch(execution_id, execution_plan)

    running = client.status(execution_plan)
    first = client.cancel(execution_plan, "operator request")
    second = client.cancel(execution_plan, "operator request repeated")
    after = client.status(execution_plan)

    assert running.status == WorkerStatus.RUNNING
    assert first.status == second.status == after.status == WorkerStatus.CANCELLED
    assert first.heartbeat_sequence == second.heartbeat_sequence == after.heartbeat_sequence
    assert len(cancellations) == 1
    dispatch = operations.get_dispatch(execution_plan.worker_execution_id.root)
    assert dispatch.state == DispatchState.CANCELLED
    with pytest.raises(ValueError, match="immutable"):
        operations.advance_dispatch(
            execution_plan.worker_execution_id.root,
            DispatchState.FAILED,
            heartbeat_sequence=dispatch.heartbeat_sequence + 1,
            heartbeat_at=instant(),
            terminal_evidence_digest="0" * 64,
        )


class HmacSigner:
    algorithm = "hmac-sha256-test"
    signing_key_reference = "ephemeral-test-key"

    def __init__(self, key: bytes) -> None:
        self._key = key

    def sign(self, payload: bytes) -> bytes:
        return hmac.digest(self._key, payload, "sha256")


def test_manifest_root_signature_and_transported_output_verification() -> None:
    execution_plan = plan()
    output = b"verified output"
    reference = OutputObject(
        object_id="output", role="log", content_hash=raw_hash(output), byte_size=len(output)
    )
    rooted = create_rooted_manifest(
        plan=execution_plan,
        terminal_status=WorkerStatus.SUCCEEDED,
        output_objects=(reference,),
    )
    accepted = verify_evidence_manifest(
        rooted,
        authenticated_worker_identity=WORKER_IDENTITY,
        known_plans={str(execution_plan.worker_execution_id): execution_plan},
        policy=trust_policy(),
        object_loader={"output": output}.get,
    )
    assert accepted.accepted

    corrupted_root = rooted.model_copy(update={"rooted_hash": raw_hash(b"wrong-root")})
    corrupted_output = verify_evidence_manifest(
        corrupted_root,
        authenticated_worker_identity=WORKER_IDENTITY,
        known_plans={str(execution_plan.worker_execution_id): execution_plan},
        policy=trust_policy(),
        object_loader={"output": b"corrupt"}.get,
    )
    assert not corrupted_output.accepted
    assert corrupted_output.absent_object_ids == ("output",)
    assert {item.code for item in corrupted_output.failures} >= {
        "invalid-evidence-manifest-root", "output-object-transport-mismatch"
    }

    key = b"ephemeral test key"
    signer = HmacSigner(key)
    signed = create_signed_manifest(
        plan=execution_plan,
        terminal_status=WorkerStatus.SUCCEEDED,
        signer=signer,
        output_objects=(reference,),
    )
    signature_policy = trust_policy(evidence_mode=EvidenceTrustMode.SIGNATURE)
    verified = verify_evidence_manifest(
        signed,
        authenticated_worker_identity=WORKER_IDENTITY,
        known_plans={str(execution_plan.worker_execution_id): execution_plan},
        policy=signature_policy,
        object_loader={"output": output}.get,
        signature_verifier=lambda payload, signature, **_metadata: hmac.compare_digest(
            hmac.digest(key, payload, "sha256"), signature
        ),
    )
    assert verified.accepted
    denied = verify_evidence_manifest(
        signed,
        authenticated_worker_identity=WORKER_IDENTITY,
        known_plans={str(execution_plan.worker_execution_id): execution_plan},
        policy=signature_policy,
        object_loader={"output": output}.get,
        signature_verifier=lambda *_args, **_kwargs: False,
    )
    assert not denied.accepted
    assert {item.code for item in denied.failures} == {"invalid-evidence-signature"}
