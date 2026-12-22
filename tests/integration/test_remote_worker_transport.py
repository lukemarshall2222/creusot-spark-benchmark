from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scbench.core import UtcInstant, canonical_payload_bytes
from scbench.worker import ReplayError, RequestBinding, StatusRequest, WorkerStatus
from tests.task35_helpers import FakeAuthenticatedWorkerHarness
from tests.worker_helpers import CONTROLLER_IDENTITY, WORKER_IDENTITY, peer

pytestmark = pytest.mark.remote_worker


def _binding(harness: FakeAuthenticatedWorkerHarness, sequence: int) -> RequestBinding:
    return RequestBinding(
        controller_identity=CONTROLLER_IDENTITY,
        worker_identity=WORKER_IDENTITY,
        worker_execution_id=harness.execution_plan.worker_execution_id,
        plan_hash=harness.execution_plan.plan_hash,
        request_sequence=sequence,
        sent_at=UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc)),
    )


def test_ephemeral_authenticated_remote_transport_signature_and_replay(tmp_path) -> None:
    """Requirements 50.3-50.11 and 53.2 over framed in-process sockets."""

    secret = b"task35 temporary private identity material"
    credential = tmp_path / "worker-test.key"
    credential.write_bytes(secret)
    harness = FakeAuthenticatedWorkerHarness(signature_mode=True)
    # Inject temporary key material only into the signer. The protocol models
    # carry stable rotation/revocation references, never the key bytes or path.
    harness.signer._key = credential.read_bytes()

    client = harness.client(socket_transport=True)
    capability = client.inspect_capability()
    local_plan_bytes = harness.execution_plan.canonical_bytes()
    submitted = client.dispatch(harness.execution_id, harness.execution_plan)
    verified = client.retrieve_and_verify_evidence(harness.execution_plan)

    assert capability.worker_identity == WORKER_IDENTITY
    assert capability.operating_system == "Linux"
    assert submitted.status == WorkerStatus.SUCCEEDED
    assert verified.accepted
    dispatch = harness.operations.get_dispatch(harness.execution_plan.worker_execution_id.root)
    assert dispatch.canonical_plan_bytes == local_plan_bytes
    assert dispatch.plan_hash == str(harness.execution_plan.plan_hash)

    transport = client.service
    repeated = StatusRequest(binding=_binding(harness, 10_000))
    assert transport.status(repeated, peer(CONTROLLER_IDENTITY)).status == WorkerStatus.SUCCEEDED
    with pytest.raises(ReplayError, match="stale"):
        transport.status(repeated, peer(CONTROLLER_IDENTITY))

    safe_documents = (
        harness.policy.model_dump(mode="json"),
        peer(WORKER_IDENTITY).model_dump(mode="json"),
        dispatch.model_dump(mode="json"),
        capability.model_dump(mode="json"),
        verified.model_dump(mode="json"),
        {"signing_key_reference": harness.signer.signing_key_reference},
    )
    serialized = canonical_payload_bytes(safe_documents)
    assert secret not in serialized
    assert str(credential).encode() not in serialized
    assert b"rotation/30d" in serialized
    assert b"pki/crl-and-ocsp-v1" in serialized
    assert b"temporary/task35/worker-signing-key" in serialized


def test_remote_transport_mutual_identity_authorization_cancel_and_rooted_evidence() -> None:
    running = FakeAuthenticatedWorkerHarness(terminal=False)
    client = running.client(socket_transport=True)
    assert client.dispatch(running.execution_id, running.execution_plan).status == WorkerStatus.RUNNING
    first = client.cancel(running.execution_plan, "remote operator request")
    second = client.cancel(running.execution_plan, "idempotent repeat")
    assert first.status == second.status == WorkerStatus.CANCELLED
    assert len(running.cancellations) == 1
    assert client.retrieve_and_verify_evidence(running.execution_plan).accepted

    rooted = FakeAuthenticatedWorkerHarness(terminal=True, signature_mode=False)
    rooted_client, response = rooted.dispatch(socket_transport=True)
    assert response.status == WorkerStatus.SUCCEEDED
    evidence = rooted_client.retrieve_and_verify_evidence(rooted.execution_plan)
    assert evidence.accepted and evidence.failures == ()

    unauthorized = FakeAuthenticatedWorkerHarness(terminal=True)
    unauthorized.worker_identity = "spiffe://scbench/not-authorized"
    unauthorized.execution_plan = unauthorized.execution_plan.model_copy(
        update={"assigned_worker_identity": unauthorized.worker_identity}
    )
    with pytest.raises(Exception, match="authorized|assigned|identity"):
        unauthorized.client(socket_transport=True).dispatch(
            unauthorized.execution_id, unauthorized.execution_plan
        )
