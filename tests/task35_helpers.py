from __future__ import annotations

import hmac
import socket
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator
from uuid import UUID, uuid4

from scbench.config import EvidenceTrustMode, RequestReplayMode
from scbench.ops import InMemoryOperationsStore
from scbench.store import InMemoryResultsStore
from scbench.worker import (
    ControllerWorkerClient,
    LinuxWorkerService,
    OutputObject,
    SocketWorkerServiceEndpoint,
    SocketWorkerTransport,
    WorkerLaunchResult,
    WorkerObservationEvidence,
    WorkerPreflight,
    WorkerStatus,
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


class EphemeralHmacSigner:
    algorithm = "hmac-sha256-test"
    signing_key_reference = "temporary/task35/worker-signing-key"

    def __init__(self, key: bytes) -> None:
        self._key = key

    def sign(self, payload: bytes) -> bytes:
        return hmac.digest(self._key, payload, "sha256")

    def verify(self, payload: bytes, signature: bytes, **_metadata: object) -> bool:
        return hmac.compare_digest(hmac.digest(self._key, payload, "sha256"), signature)


@dataclass(slots=True)
class InProcessSocketFactory:
    """Run one protocol request through real framed sockets and an injected mTLS peer."""

    service: LinuxWorkerService
    failures: list[BaseException] = field(default_factory=list)

    @contextmanager
    def __call__(self) -> Iterator[socket.socket]:
        controller_socket, worker_socket = socket.socketpair()

        def serve() -> None:
            try:
                with worker_socket:
                    SocketWorkerServiceEndpoint(
                        self.service, peer(CONTROLLER_IDENTITY)
                    ).serve_once(worker_socket)
            except BaseException as error:  # surfaced to the test after the call
                self.failures.append(error)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            with controller_socket:
                yield controller_socket
        finally:
            thread.join(timeout=5)
            if thread.is_alive():
                raise AssertionError("in-process worker transport did not terminate")
            if self.failures:
                raise self.failures.pop(0)


@dataclass(slots=True)
class FakeAuthenticatedWorkerHarness:
    terminal: bool = True
    signature_mode: bool = False
    replay_mode: RequestReplayMode = RequestReplayMode.SEQUENCE
    worker_identity: str = WORKER_IDENTITY
    operations: InMemoryOperationsStore = field(default_factory=InMemoryOperationsStore)
    results: InMemoryResultsStore = field(default_factory=InMemoryResultsStore)
    launches: list[object] = field(default_factory=list)
    cancellations: list[object] = field(default_factory=list)
    output: bytes = b"task35 worker evidence\n"
    execution_plan: Any = field(init=False)
    execution_id: UUID = field(init=False)
    output_ref: OutputObject = field(init=False)
    policy: Any = field(init=False)
    signer: EphemeralHmacSigner = field(init=False)
    service: LinuxWorkerService = field(init=False)
    socket_factory: InProcessSocketFactory | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.execution_plan = plan(worker_identity=self.worker_identity)
        self.execution_id = uuid4()
        self.operations.enqueue(
            self.execution_id,
            {"request": "task35"},
            idempotency_key=str(self.execution_id),
        )
        self.output_ref = OutputObject(
            object_id="task35-output",
            role="tool-log",
            content_hash=raw_hash(self.output),
            byte_size=len(self.output),
        )
        mode = EvidenceTrustMode.SIGNATURE if self.signature_mode else EvidenceTrustMode.CONTENT_HASH_ROOT
        self.policy = trust_policy(evidence_mode=mode, replay_mode=self.replay_mode)
        self.signer = EphemeralHmacSigner(b"task35 ephemeral signing key")

        def launch(execution_plan: object) -> WorkerLaunchResult:
            self.launches.append(execution_plan)
            return WorkerLaunchResult(
                status=WorkerStatus.SUCCEEDED if self.terminal else WorkerStatus.RUNNING,
                output_objects=(self.output_ref,) if self.terminal else (),
                observations=WorkerObservationEvidence(
                    solver_identities=({"name": "fake-solver", "hash": "worker-only"},),
                    proof_cache={"isolated": True},
                    hardware={"operating_system": "Linux", "architecture": "x86_64"},
                    resource_limits={"cgroup_v2": True},
                    gates=({"gate": "protocol", "passed": True},),
                ),
            )

        self.service = LinuxWorkerService(
            worker_identity=self.worker_identity,
            architecture="x86_64",
            policy=self.policy,
            preflight=WorkerPreflight(
                object_loader={"source-snapshot": INPUT_BYTES}.get,
                results_store=self.results,
            ),
            configuration_lock_loader=lambda _plan: CONFIGURATION_LOCK,
            image_manifest_inspector=lambda _plan: IMAGE_DIGEST,
            launcher=launch,
            canceller=lambda execution_plan: self.cancellations.append(execution_plan),
            evidence_signer=self.signer if self.signature_mode else None,
        )

    def client(self, *, socket_transport: bool = False) -> ControllerWorkerClient:
        service = self.service
        if socket_transport:
            self.socket_factory = InProcessSocketFactory(self.service)
            service = SocketWorkerTransport(self.socket_factory)
        return ControllerWorkerClient(
            service=service,
            operations=self.operations,
            policy=self.policy,
            controller_peer=peer(CONTROLLER_IDENTITY),
            authenticated_worker_peer=peer(self.worker_identity),
            worker_identity=self.worker_identity,
            output_object_loader={"task35-output": self.output}.get,
            signature_verifier=self.signer.verify if self.signature_mode else None,
            results_store=self.results,
            endpoint_id=f"endpoint:{self.worker_identity}",
        )

    def dispatch(self, *, socket_transport: bool = False):
        client = self.client(socket_transport=socket_transport)
        response = client.dispatch(self.execution_id, self.execution_plan)
        return client, response
