"""Production mTLS server for the versioned framed Linux worker protocol.

Importing this module only defines configuration and server types.  Listening is
an explicit CLI operation.
"""

from __future__ import annotations

import json
import os
import platform
import socket
import ssl
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from scbench.config import (
    CredentialRotationReference,
    EvidenceTrustMode,
    RequestReplayMode,
    WorkerTrustPolicy,
)
from scbench.core import Hash, canonical_payload_bytes
from scbench.worker.approved_launcher import ApprovedOCILauncher, load_approved_launch_policy
from scbench.worker.models import (
    CancelRequest,
    CancelResponse,
    CapabilityRequest,
    CapabilityResponse,
    EvidenceRequest,
    EvidenceResponse,
    ReconcileRequest,
    ReconcileResponse,
    StatusRequest,
    StatusResponse,
    SubmitRequest,
    SubmitResponse,
    WorkerStatus,
)
from scbench.worker.preflight import WorkerPreflight
from scbench.worker.service import (
    LinuxWorkerService,
    WorkerLaunchResult,
    _ExecutionState,
)
from scbench.worker.transport import SocketWorkerServiceEndpoint
from scbench.worker.trust import extract_mtls_identity


class WorkerServerSettings:
    """Secret-safe worker listener configuration loaded from environment."""

    def __init__(
        self,
        *,
        bind_host: str,
        port: int,
        certificate_file: Path,
        key_file: Path,
        ca_file: Path,
        worker_identity: str,
        controller_identity: str,
        certificate_issuer_reference: str,
        state_file: Path,
        architecture: str,
    ) -> None:
        self.bind_host = bind_host
        self.port = port
        self.certificate_file = certificate_file
        self.key_file = key_file
        self.ca_file = ca_file
        self.worker_identity = worker_identity
        self.controller_identity = controller_identity
        self.certificate_issuer_reference = certificate_issuer_reference
        self.state_file = state_file
        self.architecture = architecture

    @classmethod
    def from_environment(
        cls, environment: Mapping[str, str] | None = None
    ) -> WorkerServerSettings:
        env = dict(os.environ if environment is None else environment)

        def required(name: str) -> str:
            value = env.get(name, "").strip()
            if not value:
                raise ValueError(f"missing required environment variable {name}")
            return value

        try:
            port = int(env.get("SCBENCH_WORKER_BIND_PORT", "7443"))
        except ValueError as error:
            raise ValueError("SCBENCH_WORKER_BIND_PORT must be an integer") from error
        if not 1 <= port <= 65535:
            raise ValueError("SCBENCH_WORKER_BIND_PORT must be between 1 and 65535")
        observed_architecture = platform.machine().lower()
        architecture = {
            "aarch64": "arm64",
            "arm64": "arm64",
            "amd64": "x86_64",
            "x86_64": "x86_64",
        }.get(observed_architecture, observed_architecture)
        settings = cls(
            bind_host=env.get("SCBENCH_WORKER_BIND_HOST", "0.0.0.0"),
            port=port,
            certificate_file=Path(required("SCBENCH_WORKER_SERVER_CERT_FILE")),
            key_file=Path(required("SCBENCH_WORKER_SERVER_KEY_FILE")),
            ca_file=Path(required("SCBENCH_WORKER_SERVER_CA_FILE")),
            worker_identity=required("SCBENCH_WORKER_IDENTITY"),
            controller_identity=required("SCBENCH_CONTROLLER_IDENTITY"),
            certificate_issuer_reference=required("SCBENCH_WORKER_CERTIFICATE_ISSUER"),
            state_file=Path(env.get("SCBENCH_WORKER_STATE_FILE", "/var/lib/scbench-worker/state.json")),
            architecture=architecture,
        )
        for path in (settings.certificate_file, settings.key_file, settings.ca_file):
            if not path.is_file():
                raise ValueError(f"worker TLS file is unavailable: {path}")
        settings.state_file.parent.mkdir(parents=True, exist_ok=True)
        return settings

    def trust_policy(self) -> WorkerTrustPolicy:
        return WorkerTrustPolicy(
            approved_protocol_versions=frozenset({"worker-v1"}),
            authorized_worker_identities=frozenset({self.worker_identity}),
            authorized_controller_identities=frozenset({self.controller_identity}),
            certificate_issuer_references=frozenset({self.certificate_issuer_reference}),
            certificate_rotation_reference=CredentialRotationReference(
                reference_id="operator-managed-worker-pki",
                rotation_policy_ref="operator-managed-certificate-rotation",
            ),
            revocation_policy_reference="local-development-ca-chain-validation",
            evidence_trust_mode=EvidenceTrustMode.CONTENT_HASH_ROOT,
            replay_mode=RequestReplayMode.SEQUENCE,
        )


class DurableWorkerService:
    """Persist protocol replay and execution state after every request."""

    schema_version = "worker-server-state-v1"

    def __init__(self, service: LinuxWorkerService, state_file: Path) -> None:
        self.service = service
        self.state_file = state_file
        self._load()

    def _load(self) -> None:
        if not self.state_file.exists():
            return
        payload_bytes = self.state_file.read_bytes()
        payload = json.loads(payload_bytes)
        if canonical_payload_bytes(payload) != payload_bytes:
            raise ValueError("worker state is not canonical JSON")
        if payload.get("schema_version") != self.schema_version:
            raise ValueError("worker state schema version is unsupported")
        self.service._capability_sequences = {
            str(identity): int(sequence)
            for identity, sequence in payload.get("capability_sequences", {}).items()
        }
        self.service._executions = {
            str(identifier): _ExecutionState.model_validate(value)
            for identifier, value in payload.get("executions", {}).items()
        }
        self.service.replay._sequences = {
            (str(controller), str(execution)): int(sequence)
            for controller, execution, sequence in payload.get("replay_sequences", ())
        }
        self.service.replay._nonces = {
            (str(controller), str(execution), str(nonce))
            for controller, execution, nonce in payload.get("replay_nonces", ())
        }

    def _save(self) -> None:
        payload = {
            "schema_version": self.schema_version,
            "capability_sequences": dict(sorted(self.service._capability_sequences.items())),
            "executions": {
                key: value.model_dump(mode="json")
                for key, value in sorted(self.service._executions.items())
            },
            "replay_sequences": [
                [controller, execution, sequence]
                for (controller, execution), sequence in sorted(
                    self.service.replay._sequences.items()
                )
            ],
            "replay_nonces": [
                [controller, execution, nonce]
                for controller, execution, nonce in sorted(self.service.replay._nonces)
            ],
        }
        content = canonical_payload_bytes(payload)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".worker-state-", dir=self.state_file.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.chmod(0o600)
            os.replace(temporary, self.state_file)
        finally:
            temporary.unlink(missing_ok=True)

    def _call(self, method: str, request: BaseModel, peer: Any) -> Any:
        try:
            return getattr(self.service, method)(request, peer)
        finally:
            self._save()

    def capability(self, request: CapabilityRequest, peer: Any) -> CapabilityResponse:
        return self._call("capability", request, peer)

    def submit(self, request: SubmitRequest, peer: Any) -> SubmitResponse:
        return self._call("submit", request, peer)

    def status(self, request: StatusRequest, peer: Any) -> StatusResponse:
        return self._call("status", request, peer)

    def cancel(self, request: CancelRequest, peer: Any) -> CancelResponse:
        return self._call("cancel", request, peer)

    def reconcile(self, request: ReconcileRequest, peer: Any) -> ReconcileResponse:
        return self._call("reconcile", request, peer)

    def evidence(self, request: EvidenceRequest, peer: Any) -> EvidenceResponse:
        return self._call("evidence", request, peer)


def create_capability_worker(settings: WorkerServerSettings) -> DurableWorkerService:
    """Create a fail-closed Task 3 worker without launching scientific tools."""

    service = LinuxWorkerService(
        worker_identity=settings.worker_identity,
        architecture=settings.architecture,
        policy=settings.trust_policy(),
        preflight=WorkerPreflight(object_loader=lambda _identifier: None),
        configuration_lock_loader=lambda _plan: None,
        image_manifest_inspector=lambda plan: plan.image_manifest_digest,
        launcher=lambda _plan: WorkerLaunchResult(status=WorkerStatus.FAILED),
    )
    return DurableWorkerService(service, settings.state_file)


def create_approved_real_tool_worker(settings: WorkerServerSettings) -> DurableWorkerService:
    """Create the Task 4 launcher from an immutable plan policy.

    Configuration and input bytes must already exist in the worker's read-only
    content roots. The service remains unavailable rather than relaxing any
    identity check when a required path or image is absent.
    """

    policy_path = Path(os.environ["SCBENCH_WORKER_APPROVED_PLAN_POLICY"])
    object_root = Path(os.environ["SCBENCH_WORKER_OBJECT_ROOT"])
    configuration_lock = Path(os.environ["SCBENCH_WORKER_CONFIGURATION_LOCK_FILE"])
    runtime = os.environ.get("SCBENCH_WORKER_OCI_RUNTIME", "podman")
    policy = load_approved_launch_policy(policy_path)
    launcher = ApprovedOCILauncher(
        policy=policy,
        object_root=object_root,
        runtime=runtime,
        timeout_seconds=int(os.environ.get("SCBENCH_WORKER_LAUNCH_TIMEOUT_SECONDS", "300")),
    )

    def object_loader(identifier: str) -> bytes | None:
        if "/" in identifier or ".." in identifier:
            return None
        candidate = object_root / "inputs" / identifier
        return candidate.read_bytes() if candidate.is_file() else None

    def configuration_loader(_plan: Any) -> bytes | None:
        return configuration_lock.read_bytes() if configuration_lock.is_file() else None

    def image_inspector(plan: Any) -> Hash:
        approved = policy.plan(plan.plan_hash.hex)
        if approved is None:
            return Hash.from_hex("0" * 64)
        completed = subprocess.run(
            [runtime, "image", "inspect", approved.image_reference, "--format", "{{.Digest}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        observed = completed.stdout.strip()
        prefix = "sha256:"
        if completed.returncode != 0 or not observed.startswith(prefix):
            return Hash.from_hex("0" * 64)
        return Hash.from_hex(observed.removeprefix(prefix))

    service = LinuxWorkerService(
        worker_identity=settings.worker_identity,
        architecture=settings.architecture,
        policy=settings.trust_policy(),
        preflight=WorkerPreflight(object_loader=object_loader),
        configuration_lock_loader=configuration_loader,
        image_manifest_inspector=image_inspector,
        launcher=launcher,
    )
    return DurableWorkerService(service, settings.state_file)


class WorkerTLSServer:
    """Sequential, fail-closed TLS listener serving one framed request per connection."""

    def __init__(
        self,
        settings: WorkerServerSettings,
        *,
        service_factory: Callable[[WorkerServerSettings], DurableWorkerService] = create_capability_worker,
    ) -> None:
        self.settings = settings
        self.policy = settings.trust_policy()
        selected_factory = service_factory
        if (
            service_factory is create_capability_worker
            and os.environ.get("SCBENCH_WORKER_APPROVED_PLAN_POLICY")
        ):
            selected_factory = create_approved_real_tool_worker
        self.service = selected_factory(settings)

    def tls_context(self) -> ssl.SSLContext:
        context = ssl.create_default_context(
            ssl.Purpose.CLIENT_AUTH, cafile=self.settings.ca_file
        )
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(
            certfile=self.settings.certificate_file,
            keyfile=self.settings.key_file,
        )
        return context

    def serve_forever(self) -> None:
        context = self.tls_context()
        with socket.socket(socket.AF_INET6 if ":" in self.settings.bind_host else socket.AF_INET) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.settings.bind_host, self.settings.port))
            listener.listen(64)
            while True:
                connection, _address = listener.accept()
                with connection:
                    try:
                        with context.wrap_socket(connection, server_side=True) as secured:
                            peer = extract_mtls_identity(
                                secured,
                                self.policy,
                                revocation_checker=lambda _certificate: True,
                            )
                            SocketWorkerServiceEndpoint(self.service, peer).serve_once(secured)
                    except (ConnectionError, OSError, PermissionError, ValueError):
                        # The connection is the error boundary. Never serialize TLS
                        # metadata, certificate contents, or key paths to the peer.
                        continue


def worker_listener_healthy(host: str, port: int, *, timeout: float = 2.0) -> bool:
    """Check that the worker listener accepts TCP without exposing credentials."""

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
