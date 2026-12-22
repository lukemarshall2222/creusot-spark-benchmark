"""Transport-neutral Linux worker service and secure Controller client."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol
from uuid import UUID

from pydantic import Field

from scbench.config import EvidenceTrustMode, RequestReplayMode, WorkerTrustPolicy
from scbench.core import Hash, StrictModel, UtcInstant
from scbench.ops import DispatchState, OperationsStore
from scbench.store import ResultsStore
from scbench.run.models import ExecutionPlan
from scbench.worker.evidence import (
    EvidenceSignatureVerifier,
    EvidenceSigner,
    EvidenceVerificationResult,
    create_rooted_manifest,
    create_signed_manifest,
    verify_evidence_manifest,
)
from scbench.worker.models import (
    WORKER_PROTOCOL_VERSION,
    CancelRequest,
    CancelResponse,
    CapabilityRequest,
    CapabilityResponse,
    EvidenceManifest,
    EvidenceRequest,
    EvidenceResponse,
    OutputObject,
    ReconcileRequest,
    ReconcileResponse,
    RequestBinding,
    StatusRequest,
    StatusResponse,
    SubmitRequest,
    SubmitResponse,
    WorkerObservationEvidence,
    WorkerScientificCapabilities,
    WorkerStatus,
)
from scbench.worker.preflight import WorkerPreflight
from scbench.worker.recovery import ReconciliationResult, WorkerReconciler
from scbench.worker.trust import (
    AuthenticatedPeer,
    AuthorizationError,
    ReplayProtector,
    authorize_controller,
    authorize_worker,
)


def _now() -> UtcInstant:
    value = datetime.now(timezone.utc)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1_000) * 1_000))


class WorkerProtocolError(RuntimeError):
    pass


class WorkerLaunchResult(StrictModel):
    status: WorkerStatus
    output_objects: tuple[OutputObject, ...] = ()
    observations: WorkerObservationEvidence = Field(default_factory=WorkerObservationEvidence)

    def model_post_init(self, __context: object) -> None:
        if self.status not in {WorkerStatus.RUNNING, WorkerStatus.SUCCEEDED, WorkerStatus.FAILED}:
            raise ValueError("launcher may report running, succeeded, or failed")


class WorkerService(Protocol):
    def capability(self, request: CapabilityRequest, peer: AuthenticatedPeer) -> CapabilityResponse: ...
    def submit(self, request: SubmitRequest, peer: AuthenticatedPeer) -> SubmitResponse: ...
    def status(self, request: StatusRequest, peer: AuthenticatedPeer) -> StatusResponse: ...
    def cancel(self, request: CancelRequest, peer: AuthenticatedPeer) -> CancelResponse: ...
    def reconcile(self, request: ReconcileRequest, peer: AuthenticatedPeer) -> ReconcileResponse: ...
    def evidence(self, request: EvidenceRequest, peer: AuthenticatedPeer) -> EvidenceResponse: ...


class WorkerClient(Protocol):
    def inspect_capability(self) -> CapabilityResponse: ...
    def dispatch(self, execution_id: UUID, plan: ExecutionPlan) -> SubmitResponse: ...
    def status(self, plan: ExecutionPlan) -> StatusResponse: ...
    def cancel(self, plan: ExecutionPlan, reason: str) -> CancelResponse: ...
    def reconcile(self, plan: ExecutionPlan) -> ReconcileResponse: ...
    def mark_interrupted(self, plan: ExecutionPlan, *, reason: str) -> None: ...
    def replacement_dispatch_allowed(self, plan: ExecutionPlan) -> bool: ...
    def retrieve_and_verify_evidence(self, plan: ExecutionPlan) -> EvidenceVerificationResult: ...


class _ExecutionState(StrictModel):
    plan: ExecutionPlan
    status: WorkerStatus
    heartbeat_sequence: int
    heartbeat_at: UtcInstant
    cancellation_recorded: bool = False
    observations: WorkerObservationEvidence = Field(default_factory=WorkerObservationEvidence)
    output_objects: tuple[OutputObject, ...] = ()
    evidence_manifest: EvidenceManifest | None = None


class LinuxWorkerService:
    """Reference worker core. Only its launcher callback may start science processes."""

    def __init__(
        self,
        *,
        worker_identity: str,
        architecture: str,
        policy: WorkerTrustPolicy,
        preflight: WorkerPreflight,
        configuration_lock_loader: Callable[[ExecutionPlan], bytes | None],
        image_manifest_inspector: Callable[[ExecutionPlan], Hash],
        launcher: Callable[[ExecutionPlan], WorkerLaunchResult],
        canceller: Callable[[ExecutionPlan], None] | None = None,
        evidence_signer: EvidenceSigner | None = None,
        operating_system: str = "Linux",
    ) -> None:
        if operating_system != "Linux":
            raise ValueError("LinuxWorkerService cannot run scientific processes off Linux")
        self.worker_identity = worker_identity
        self.architecture = architecture
        self.policy = policy
        self.preflight = preflight
        self.configuration_lock_loader = configuration_lock_loader
        self.image_manifest_inspector = image_manifest_inspector
        self.launcher = launcher
        self.canceller = canceller or (lambda _plan: None)
        self.evidence_signer = evidence_signer
        self.replay = ReplayProtector()
        self._capability_sequences: dict[str, int] = {}
        self._executions: dict[str, _ExecutionState] = {}

    def _authenticate_capability(self, request: CapabilityRequest, peer: AuthenticatedPeer) -> None:
        if peer.identity != request.controller_identity:
            raise AuthorizationError("authenticated Controller differs from message identity")
        authorize_controller(peer.identity, self.policy)
        if request.worker_identity != self.worker_identity:
            raise AuthorizationError("capability request names another worker")
        previous = self._capability_sequences.get(peer.identity, -1)
        if request.request_sequence <= previous:
            raise WorkerProtocolError("stale capability request sequence")
        self._capability_sequences[peer.identity] = request.request_sequence

    def _authenticate(self, binding: RequestBinding, peer: AuthenticatedPeer) -> None:
        if peer.identity != binding.controller_identity:
            raise AuthorizationError("authenticated Controller differs from message identity")
        authorize_controller(peer.identity, self.policy)
        authorize_worker(self.worker_identity, binding.worker_identity, self.policy)
        self.replay.accept(binding, self.policy)

    def _state_for(self, binding: RequestBinding) -> _ExecutionState:
        state = self._executions.get(str(binding.worker_execution_id))
        if state is None:
            raise WorkerProtocolError("unknown WorkerExecutionId")
        if state.plan.plan_hash != binding.plan_hash:
            raise WorkerProtocolError("WorkerExecutionId is bound to another plan hash")
        return state

    def _manifest(self, state: _ExecutionState) -> EvidenceManifest:
        if self.policy.evidence_trust_mode == EvidenceTrustMode.SIGNATURE:
            if self.evidence_signer is None:
                raise WorkerProtocolError("approved signature mode has no configured signer")
            return create_signed_manifest(
                plan=state.plan,
                terminal_status=state.status,
                signer=self.evidence_signer,
                output_objects=state.output_objects,
                observations=state.observations,
            )
        return create_rooted_manifest(
            plan=state.plan,
            terminal_status=state.status,
            output_objects=state.output_objects,
            observations=state.observations,
        )

    def _terminalize(self, state: _ExecutionState) -> _ExecutionState:
        if not state.status.terminal:
            return state
        if state.evidence_manifest is not None:
            return state
        state = state.model_copy(update={"evidence_manifest": self._manifest(state)})
        self._executions[str(state.plan.worker_execution_id)] = state
        return state

    @staticmethod
    def _status_response(state: _ExecutionState, worker_identity: str) -> StatusResponse:
        digest = (
            state.evidence_manifest.manifest_digest()
            if state.evidence_manifest is not None
            else None
        )
        return StatusResponse(
            worker_identity=worker_identity,
            worker_execution_id=state.plan.worker_execution_id,
            plan_hash=state.plan.plan_hash,
            status=state.status,
            heartbeat_sequence=state.heartbeat_sequence,
            heartbeat_at=state.heartbeat_at,
            observations=state.observations,
            terminal_evidence_digest=digest,
        )

    def capability(self, request: CapabilityRequest, peer: AuthenticatedPeer) -> CapabilityResponse:
        self._authenticate_capability(request, peer)
        common = [
            version for version in request.offered_protocol_versions
            if version in self.policy.approved_protocol_versions
        ]
        if WORKER_PROTOCOL_VERSION not in common:
            raise WorkerProtocolError("no mutually approved worker protocol version")
        return CapabilityResponse(
            worker_identity=self.worker_identity,
            selected_protocol_version=WORKER_PROTOCOL_VERSION,
            supported_protocol_versions=tuple(sorted(self.policy.approved_protocol_versions)),
            architecture=self.architecture,
            capabilities=WorkerScientificCapabilities(
                solver_identity_observation=True,
                proof_cache_observation=True,
                hardware_observation=True,
                resource_limit_observation=True,
                gate_observation=True,
            ),
        )

    def submit(self, request: SubmitRequest, peer: AuthenticatedPeer) -> SubmitResponse:
        self._authenticate(request.binding, peer)
        plan_bytes = request.plan_bytes()
        plan = ExecutionPlan.from_canonical_bytes(plan_bytes, request.binding.plan_hash)
        if plan.worker_execution_id != request.binding.worker_execution_id:
            raise WorkerProtocolError("request WorkerExecutionId differs from immutable plan")
        authorize_worker(self.worker_identity, plan.assigned_worker_identity, self.policy)
        key = str(plan.worker_execution_id)
        existing = self._executions.get(key)
        if existing is not None:
            if existing.plan.plan_hash != plan.plan_hash or existing.plan.canonical_bytes() != plan_bytes:
                raise WorkerProtocolError("WorkerExecutionId already identifies another plan")
            return SubmitResponse(
                worker_identity=self.worker_identity,
                worker_execution_id=plan.worker_execution_id,
                plan_hash=plan.plan_hash,
                status=existing.status,
                heartbeat_sequence=existing.heartbeat_sequence,
            )
        state = _ExecutionState(
            plan=plan,
            status=WorkerStatus.PREFLIGHT,
            heartbeat_sequence=1,
            heartbeat_at=_now(),
        )
        self._executions[key] = state
        check = self.preflight.verify(
            plan=plan,
            received_plan_bytes=plan_bytes,
            authenticated_worker_identity=self.worker_identity,
            configuration_lock_bytes=self.configuration_lock_loader(plan),
            observed_image_manifest_digest=self.image_manifest_inspector(plan),
        )
        if not check.accepted:
            state = state.model_copy(update={
                "status": WorkerStatus.REFUSED,
                "heartbeat_sequence": 2,
                "heartbeat_at": _now(),
            })
            self._executions[key] = state
            state = self._terminalize(state)
            return SubmitResponse(
                worker_identity=self.worker_identity,
                worker_execution_id=plan.worker_execution_id,
                plan_hash=plan.plan_hash,
                status=state.status,
                heartbeat_sequence=state.heartbeat_sequence,
                mismatches=check.mismatches,
            )
        launched = self.launcher(plan)
        state = state.model_copy(update={
            "status": launched.status,
            "heartbeat_sequence": 2,
            "heartbeat_at": _now(),
            "observations": launched.observations,
            "output_objects": launched.output_objects,
        })
        self._executions[key] = state
        state = self._terminalize(state)
        return SubmitResponse(
            worker_identity=self.worker_identity,
            worker_execution_id=plan.worker_execution_id,
            plan_hash=plan.plan_hash,
            status=state.status,
            heartbeat_sequence=state.heartbeat_sequence,
        )

    def status(self, request: StatusRequest, peer: AuthenticatedPeer) -> StatusResponse:
        self._authenticate(request.binding, peer)
        state = self._state_for(request.binding)
        return self._status_response(state, self.worker_identity)

    def cancel(self, request: CancelRequest, peer: AuthenticatedPeer) -> CancelResponse:
        self._authenticate(request.binding, peer)
        state = self._state_for(request.binding)
        if not state.status.terminal and not state.cancellation_recorded:
            self.canceller(state.plan)
            state = state.model_copy(update={
                "status": WorkerStatus.CANCELLED,
                "cancellation_recorded": True,
                "heartbeat_sequence": state.heartbeat_sequence + 1,
                "heartbeat_at": _now(),
            })
            self._executions[str(state.plan.worker_execution_id)] = state
            state = self._terminalize(state)
        response = self._status_response(state, self.worker_identity)
        return CancelResponse(**response.model_dump(mode="python"), cancellation_recorded=True)

    def reconcile(self, request: ReconcileRequest, peer: AuthenticatedPeer) -> ReconcileResponse:
        self._authenticate(request.binding, peer)
        state = self._state_for(request.binding)
        response = self._status_response(state, self.worker_identity)
        return ReconcileResponse(
            **response.model_dump(mode="python"), compatible_execution_found=True
        )

    def evidence(self, request: EvidenceRequest, peer: AuthenticatedPeer) -> EvidenceResponse:
        self._authenticate(request.binding, peer)
        state = self._state_for(request.binding)
        state = self._terminalize(state)
        if state.evidence_manifest is None:
            raise WorkerProtocolError("execution has no terminal evidence")
        return EvidenceResponse(
            worker_identity=self.worker_identity,
            worker_execution_id=state.plan.worker_execution_id,
            plan_hash=state.plan.plan_hash,
            manifest=state.evidence_manifest,
        )


_STATUS_TO_DISPATCH = {
    WorkerStatus.ACCEPTED: DispatchState.ACCEPTED,
    WorkerStatus.PREFLIGHT: DispatchState.PREFLIGHT,
    WorkerStatus.RUNNING: DispatchState.RUNNING,
    WorkerStatus.CANCELLING: DispatchState.CANCELLING,
    WorkerStatus.SUCCEEDED: DispatchState.SUCCEEDED,
    WorkerStatus.FAILED: DispatchState.FAILED,
    WorkerStatus.CANCELLED: DispatchState.CANCELLED,
    WorkerStatus.REFUSED: DispatchState.REFUSED,
}


class ControllerWorkerClient:
    """Controller client that journals dispatch before the worker can acknowledge it."""

    def __init__(
        self,
        *,
        service: WorkerService,
        operations: OperationsStore,
        policy: WorkerTrustPolicy,
        controller_peer: AuthenticatedPeer,
        authenticated_worker_peer: AuthenticatedPeer,
        worker_identity: str,
        output_object_loader: Callable[[str], bytes | None],
        signature_verifier: EvidenceSignatureVerifier | None = None,
        lease_duration: timedelta = timedelta(minutes=5),
        results_store: ResultsStore | None = None,
        endpoint_id: str | None = None,
    ) -> None:
        self.service = service
        self.operations = operations
        self.policy = policy
        self.controller_peer = controller_peer
        self.authenticated_worker_peer = authenticated_worker_peer
        self.worker_identity = worker_identity
        self.output_object_loader = output_object_loader
        self.signature_verifier = signature_verifier
        self.lease_duration = lease_duration
        self.endpoint_id = endpoint_id or worker_identity
        self.reconciler = WorkerReconciler(operations, results_store)
        self._sequence = 0
        self._known_plans: dict[str, ExecutionPlan] = {}

    def _lease_expiry(self) -> UtcInstant:
        value = datetime.now(timezone.utc) + self.lease_duration
        return UtcInstant(value.replace(microsecond=(value.microsecond // 1_000) * 1_000))

    def _next_binding(self, plan: ExecutionPlan) -> RequestBinding:
        self._sequence += 1
        values: dict[str, object] = {
            "controller_identity": self.controller_peer.identity,
            "worker_identity": self.worker_identity,
            "worker_execution_id": plan.worker_execution_id,
            "plan_hash": plan.plan_hash,
            "sent_at": _now(),
        }
        if self.policy.replay_mode == RequestReplayMode.SEQUENCE:
            values["request_sequence"] = self._sequence
        else:
            values["nonce"] = secrets.token_urlsafe(24)
        return RequestBinding(**values)

    def _verify_worker(self, identity: str, assigned: str) -> None:
        if identity != self.authenticated_worker_peer.identity:
            raise AuthorizationError("wire response identity differs from authenticated worker")
        authorize_worker(identity, assigned, self.policy)

    def inspect_capability(self) -> CapabilityResponse:
        self._sequence += 1
        request = CapabilityRequest(
            controller_identity=self.controller_peer.identity,
            worker_identity=self.worker_identity,
            offered_protocol_versions=tuple(sorted(self.policy.approved_protocol_versions)),
            request_sequence=self._sequence,
            sent_at=_now(),
        )
        response = self.service.capability(request, self.controller_peer)
        self._verify_worker(response.worker_identity, self.worker_identity)
        if response.selected_protocol_version != WORKER_PROTOCOL_VERSION:
            raise WorkerProtocolError("worker selected an unsupported protocol version")
        return response

    def dispatch(self, execution_id: UUID, plan: ExecutionPlan) -> SubmitResponse:
        self._verify_worker(self.authenticated_worker_peer.identity, plan.assigned_worker_identity)
        if plan.assigned_worker_identity != self.worker_identity:
            raise AuthorizationError("client endpoint differs from assigned worker")
        plan_bytes = plan.canonical_bytes()
        lease = self._lease_expiry()
        self.operations.persist_dispatch(
            execution_id=execution_id,
            worker_execution_id=plan.worker_execution_id.root,
            plan_hash=str(plan.plan_hash),
            canonical_plan_bytes=plan_bytes,
            assigned_worker_identity=plan.assigned_worker_identity,
            lease_expires_at=lease,
        )
        self._known_plans[str(plan.worker_execution_id)] = plan
        response = self.service.submit(
            SubmitRequest.from_plan_bytes(binding=self._next_binding(plan), plan_bytes=plan_bytes),
            self.controller_peer,
        )
        self._verify_worker(response.worker_identity, plan.assigned_worker_identity)
        digest: str | None = None
        if response.status.terminal:
            evidence = self.service.evidence(
                EvidenceRequest(binding=self._next_binding(plan)), self.controller_peer
            )
            digest = str(evidence.manifest.manifest_digest())
        self.operations.advance_dispatch(
            plan.worker_execution_id.root,
            _STATUS_TO_DISPATCH[response.status],
            heartbeat_sequence=response.heartbeat_sequence,
            heartbeat_at=_now(),
            terminal_evidence_digest=digest,
            lease_expires_at=self._lease_expiry(),
        )
        return response

    def status(self, plan: ExecutionPlan) -> StatusResponse:
        response = self.service.status(
            StatusRequest(binding=self._next_binding(plan)), self.controller_peer
        )
        self._verify_worker(response.worker_identity, plan.assigned_worker_identity)
        self.operations.advance_dispatch(
            plan.worker_execution_id.root,
            _STATUS_TO_DISPATCH[response.status],
            heartbeat_sequence=response.heartbeat_sequence,
            heartbeat_at=response.heartbeat_at,
            terminal_evidence_digest=(
                str(response.terminal_evidence_digest)
                if response.terminal_evidence_digest is not None
                else None
            ),
            lease_expires_at=self._lease_expiry(),
        )
        return response

    def cancel(self, plan: ExecutionPlan, reason: str) -> CancelResponse:
        self.operations.request_dispatch_cancellation(plan.worker_execution_id.root)
        response = self.service.cancel(
            CancelRequest(binding=self._next_binding(plan), reason=reason),
            self.controller_peer,
        )
        self._verify_worker(response.worker_identity, plan.assigned_worker_identity)
        self.operations.advance_dispatch(
            plan.worker_execution_id.root,
            _STATUS_TO_DISPATCH[response.status],
            heartbeat_sequence=response.heartbeat_sequence,
            heartbeat_at=response.heartbeat_at,
            terminal_evidence_digest=(
                str(response.terminal_evidence_digest)
                if response.terminal_evidence_digest is not None
                else None
            ),
            lease_expires_at=self._lease_expiry(),
        )
        return response

    def reconcile(self, plan: ExecutionPlan) -> ReconcileResponse:
        self.reconciler.mark_interrupted(
            plan.worker_execution_id.root, reason="worker connectivity interrupted"
        )
        response = self.service.reconcile(
            ReconcileRequest(binding=self._next_binding(plan)), self.controller_peer
        )
        self._verify_worker(response.worker_identity, plan.assigned_worker_identity)
        self.reconciler.accept(
            response,
            source_endpoint_id=self.endpoint_id,
            lease_expires_at=self._lease_expiry(),
        )
        return response

    def mark_interrupted(self, plan: ExecutionPlan, *, reason: str) -> None:
        self.reconciler.mark_interrupted(plan.worker_execution_id.root, reason=reason)

    def replacement_dispatch_allowed(self, plan: ExecutionPlan) -> bool:
        return self.reconciler.replacement_dispatch_allowed(
            plan.worker_execution_id.root, plan_hash=str(plan.plan_hash)
        )

    def retrieve_and_verify_evidence(self, plan: ExecutionPlan) -> EvidenceVerificationResult:
        response = self.service.evidence(
            EvidenceRequest(binding=self._next_binding(plan)), self.controller_peer
        )
        self._verify_worker(response.worker_identity, plan.assigned_worker_identity)
        key = str(plan.worker_execution_id)
        if key not in self._known_plans:
            persisted = self.operations.get_dispatch(plan.worker_execution_id.root)
            recovered = ExecutionPlan.from_canonical_bytes(
                persisted.canonical_plan_bytes,
                Hash.from_hex(persisted.plan_hash),
            )
            if recovered.plan_hash != plan.plan_hash or recovered != plan:
                raise WorkerProtocolError(
                    "persisted dispatch plan differs from the evidence request plan"
                )
            self._known_plans[key] = recovered
        return verify_evidence_manifest(
            response.manifest,
            authenticated_worker_identity=self.authenticated_worker_peer.identity,
            known_plans=self._known_plans,
            policy=self.policy,
            object_loader=self.output_object_loader,
            signature_verifier=self.signature_verifier,
            source_endpoint_id=self.endpoint_id,
        )
