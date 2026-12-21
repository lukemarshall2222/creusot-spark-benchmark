"""Crash-safe Controller reconciliation for interrupted worker executions."""

from __future__ import annotations

from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field, field_validator

from scbench.core import StrictModel, UtcInstant, canonical_payload_bytes, content_hash
from scbench.ops import DispatchState, OperationsStore, ReconciliationState, WorkerDispatchState
from scbench.store import RecordEnvelope, RecordType, ResultsStore
from scbench.worker.models import ReconcileResponse, WorkerStatus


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


class ReconciliationDecision(StrEnum):
    STALE_NOOP = "stale-noop"
    RESUMED = "resumed"
    TERMINAL = "terminal"
    ABSENT = "absent"
    CONFLICT = "conflict"
    WAITING_FOR_EVIDENCE = "waiting-for-evidence"


class IntegrityReviewEvidence(StrictModel):
    """Secret-free immutable evidence for one rejected reconciliation message."""

    worker_execution_id: UUID
    conflict_kind: str = Field(min_length=1)
    persisted_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    accepted_terminal_status: str | None = None
    observed_terminal_status: str | None = None
    accepted_evidence_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_evidence_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_endpoint_id: str = Field(min_length=1, max_length=256)
    occurred_at: UtcInstant

    @field_validator("source_endpoint_id")
    @classmethod
    def safe_endpoint_identifier(cls, value: str) -> str:
        if any(character in value for character in "\r\n\0"):
            raise ValueError("source endpoint ID contains unsafe control characters")
        return value


class ReconciliationResult(StrictModel):
    decision: ReconciliationDecision
    dispatch: WorkerDispatchState
    integrity_review_record_id: UUID | None = None


class WorkerReconciler:
    """Resolve an interruption before a scheduler may dispatch a replacement."""

    def __init__(self, operations: OperationsStore, results: ResultsStore | None = None) -> None:
        self.operations = operations
        self.results = results

    def mark_interrupted(
        self, worker_execution_id: UUID, *, reason: str
    ) -> WorkerDispatchState:
        return self.operations.begin_reconciliation(worker_execution_id, reason=reason)

    def mark_expired_leases(self, at: UtcInstant) -> tuple[WorkerDispatchState, ...]:
        """Durably enter reconciliation for every nonterminal expired lease."""

        return tuple(
            self.operations.begin_reconciliation(
                item.worker_execution_id, reason="worker lease expired"
            )
            for item in self.operations.expired_dispatches(at)
        )

    def replacement_dispatch_allowed(
        self, worker_execution_id: UUID, *, plan_hash: str
    ) -> bool:
        return self.operations.replacement_dispatch_allowed(
            worker_execution_id, plan_hash=plan_hash
        )

    def _conflict(
        self,
        current: WorkerDispatchState,
        response: ReconcileResponse,
        *,
        kind: str,
        source_endpoint_id: str,
    ) -> ReconciliationResult:
        evidence = IntegrityReviewEvidence(
            worker_execution_id=current.worker_execution_id,
            conflict_kind=kind,
            persisted_plan_hash=current.plan_hash,
            observed_plan_hash=str(response.plan_hash),
            accepted_terminal_status=(current.state.value if current.state.terminal else None),
            observed_terminal_status=(response.status.value if response.status.terminal else None),
            accepted_evidence_digest=current.terminal_evidence_digest,
            observed_evidence_digest=(
                str(response.terminal_evidence_digest)
                if response.terminal_evidence_digest is not None
                else None
            ),
            source_endpoint_id=source_endpoint_id,
            occurred_at=response.heartbeat_at,
        )
        record_id: UUID | None = None
        if self.results is not None:
            fingerprint = content_hash(
                "worker-reconciliation-conflict-v1", canonical_payload_bytes(evidence)
            )
            envelope = self.results.append(
                RecordType.AUDIT,
                "worker-integrity-review-v1",
                evidence,
                idempotency_key=f"worker-reconciliation-conflict:{fingerprint}",
            )
            record_id = envelope.record_id
        if current.reconciliation_state in {
            ReconciliationState.REQUIRED,
            ReconciliationState.QUERYING,
        }:
            current = self.operations.resolve_reconciliation(
                current.worker_execution_id, ReconciliationState.CONFLICT
            )
        return ReconciliationResult(
            decision=ReconciliationDecision.CONFLICT,
            dispatch=current,
            integrity_review_record_id=record_id,
        )

    def accept(
        self,
        response: ReconcileResponse,
        *,
        source_endpoint_id: str,
        lease_expires_at: UtcInstant | None = None,
    ) -> ReconciliationResult:
        """Apply one response monotonically; stale compatible responses are no-ops."""

        current = self.operations.get_dispatch(response.worker_execution_id.root)
        if current.reconciliation_state not in {
            ReconciliationState.REQUIRED,
            ReconciliationState.QUERYING,
        }:
            if current.reconciliation_state == ReconciliationState.CONFLICT:
                return ReconciliationResult(
                    decision=ReconciliationDecision.CONFLICT, dispatch=current
                )
            if current.state.terminal:
                observed_digest = (
                    str(response.terminal_evidence_digest)
                    if response.terminal_evidence_digest is not None
                    else None
                )
                if (
                    str(response.plan_hash) == current.plan_hash
                    and (
                        (
                            response.status == WorkerStatus(current.state.value)
                            and observed_digest == current.terminal_evidence_digest
                        )
                        or (
                            not response.status.terminal
                            and response.heartbeat_sequence <= current.heartbeat_sequence
                        )
                    )
                ):
                    return ReconciliationResult(
                        decision=ReconciliationDecision.STALE_NOOP, dispatch=current
                    )
                return self._conflict(
                    current,
                    response,
                    kind=(
                        "plan-hash-mismatch"
                        if str(response.plan_hash) != current.plan_hash
                        else "incompatible-terminal-evidence"
                    ),
                    source_endpoint_id=source_endpoint_id,
                )
            raise ValueError("reconciliation was not required for this dispatch")
        if str(response.plan_hash) != current.plan_hash:
            return self._conflict(
                current,
                response,
                kind="plan-hash-mismatch",
                source_endpoint_id=source_endpoint_id,
            )
        if not response.compatible_execution_found:
            resolved = self.operations.resolve_reconciliation(
                current.worker_execution_id, ReconciliationState.ABSENT
            )
            return ReconciliationResult(
                decision=ReconciliationDecision.ABSENT, dispatch=resolved
            )

        observed_state = _STATUS_TO_DISPATCH[response.status]
        observed_digest = (
            str(response.terminal_evidence_digest)
            if response.terminal_evidence_digest is not None
            else None
        )
        if current.state.terminal:
            if observed_state != current.state or observed_digest != current.terminal_evidence_digest:
                return self._conflict(
                    current,
                    response,
                    kind="incompatible-terminal-evidence",
                    source_endpoint_id=source_endpoint_id,
                )
            resolved = self.operations.resolve_reconciliation(
                current.worker_execution_id, ReconciliationState.TERMINAL
            )
            return ReconciliationResult(
                decision=ReconciliationDecision.STALE_NOOP, dispatch=resolved
            )
        if response.heartbeat_sequence < current.heartbeat_sequence:
            return ReconciliationResult(
                decision=ReconciliationDecision.STALE_NOOP, dispatch=current
            )
        if response.status.terminal and observed_digest is None:
            return ReconciliationResult(
                decision=ReconciliationDecision.WAITING_FOR_EVIDENCE, dispatch=current
            )
        try:
            updated = self.operations.advance_dispatch(
                current.worker_execution_id,
                observed_state,
                heartbeat_sequence=response.heartbeat_sequence,
                heartbeat_at=response.heartbeat_at,
                terminal_evidence_digest=observed_digest,
                lease_expires_at=lease_expires_at,
            )
        except ValueError:
            return self._conflict(
                current,
                response,
                kind="incompatible-monotonic-status",
                source_endpoint_id=source_endpoint_id,
            )
        outcome = (
            ReconciliationState.TERMINAL
            if response.status.terminal
            else ReconciliationState.RESUMED
        )
        updated = self.operations.resolve_reconciliation(
            current.worker_execution_id, outcome
        )
        return ReconciliationResult(
            decision=(
                ReconciliationDecision.TERMINAL
                if response.status.terminal
                else ReconciliationDecision.RESUMED
            ),
            dispatch=updated,
        )

    def append_terminal_record(
        self,
        worker_execution_id: UUID,
        *,
        record_type: RecordType,
        schema_version: str,
        payload: Any,
    ) -> RecordEnvelope[Any]:
        """Append/finalize exactly once after compatible terminal evidence."""

        if self.results is None:
            raise RuntimeError("terminal record append requires a Results Store")
        dispatch = self.operations.get_dispatch(worker_execution_id)
        if not dispatch.state.terminal or dispatch.terminal_evidence_digest is None:
            raise ValueError("compatible terminal evidence has not been accepted")
        envelope = self.results.append(
            record_type,
            schema_version,
            payload,
            idempotency_key=f"execution:{dispatch.execution_id}",
        )
        self.operations.finalize(dispatch.execution_id, envelope.record_id)
        return envelope
