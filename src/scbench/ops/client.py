"""Mutable run-queue and execution-journal clients.

Operations state is deliberately separate from the immutable Results Store.  The
in-memory implementation is the reference used by the fake-runtime tests; the
PostgreSQL implementation uses the schema created by ``001_operations.sql``.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID, uuid4

import psycopg
from pydantic import Field
from psycopg.types.json import Jsonb

from scbench.core import StrictModel, UtcInstant


def _utc_now_ms() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=(now.microsecond // 1_000) * 1_000)


class ReconciliationState(StrEnum):
    """Crash-recovery phase kept separately from monotonic worker status."""

    NOT_REQUIRED = "not-required"
    REQUIRED = "required"
    QUERYING = "querying"
    RESUMED = "resumed"
    TERMINAL = "terminal"
    ABSENT = "absent"
    CONFLICT = "conflict"

    @property
    def resolved(self) -> bool:
        return self in {
            ReconciliationState.RESUMED,
            ReconciliationState.TERMINAL,
            ReconciliationState.ABSENT,
            ReconciliationState.CONFLICT,
        }


class DispatchState(StrEnum):
    PERSISTED = "persisted"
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
            DispatchState.SUCCEEDED,
            DispatchState.FAILED,
            DispatchState.CANCELLED,
            DispatchState.REFUSED,
        }

    @property
    def rank(self) -> int:
        return {
            DispatchState.PERSISTED: 0,
            DispatchState.ACCEPTED: 1,
            DispatchState.PREFLIGHT: 2,
            DispatchState.RUNNING: 3,
            DispatchState.CANCELLING: 4,
            DispatchState.SUCCEEDED: 5,
            DispatchState.FAILED: 5,
            DispatchState.CANCELLED: 5,
            DispatchState.REFUSED: 5,
        }[self]


class WorkerDispatchState(StrictModel):
    execution_id: UUID
    worker_execution_id: UUID
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    canonical_plan_bytes: bytes
    assigned_worker_identity: str = Field(min_length=1)
    state: DispatchState
    lease_expires_at: UtcInstant
    heartbeat_sequence: int = Field(ge=0)
    heartbeat_at: UtcInstant
    cancellation_requested: bool = False
    terminal_evidence_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reconciliation_state: ReconciliationState = ReconciliationState.NOT_REQUIRED
    reconciliation_reason: str | None = None
    reconciliation_started_at: UtcInstant | None = None
    reconciliation_resolved_at: UtcInstant | None = None

    @property
    def replacement_dispatch_allowed(self) -> bool:
        """Replacement is safe only after the original worker proved absence."""

        return self.reconciliation_state == ReconciliationState.ABSENT


class OperationState(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    RUNNING = "running"
    FINALIZING = "finalizing"
    TERMINAL = "terminal"


class QueueEntry(StrictModel):
    execution_id: UUID
    idempotency_key: str = Field(min_length=1)
    request_payload: dict[str, Any]
    state: OperationState
    created_at: UtcInstant
    updated_at: UtcInstant
    terminal_record_id: UUID | None = None


class DerivationState(StrEnum):
    QUEUED = "queued"
    COMPLETED = "completed"
    FAILED = "failed"


class DerivationJob(StrictModel):
    job_id: UUID
    idempotency_key: str = Field(min_length=1)
    trigger: str = Field(min_length=1)
    source_record_id: UUID
    correction_record_id: UUID | None = None
    configuration_version: str | None = None
    configuration_hash: str | None = None
    state: DerivationState = DerivationState.QUEUED
    created_at: UtcInstant


class JournalEntry(StrictModel):
    execution_id: UUID
    event_kind: str = Field(min_length=1)
    event_payload: dict[str, Any]
    occurred_at: UtcInstant


class PerformanceHostReservation(StrictModel):
    """Mutable host pin for one Task-version performance series."""

    reservation_id: UUID
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    hardware_id: str = Field(min_length=1)
    cpuset: frozenset[int] | None = None
    created_at: UtcInstant


class ReservationConflict(ValueError):
    """Raised when a Task-version series is already pinned elsewhere."""


class OperationsStore(Protocol):
    def enqueue(self, execution_id: UUID, request_payload: dict[str, Any], *, idempotency_key: str) -> QueueEntry: ...
    def transition(self, execution_id: UUID, state: OperationState, event_kind: str, payload: dict[str, Any] | None = None) -> QueueEntry: ...
    def finalize(self, execution_id: UUID, terminal_record_id: UUID) -> QueueEntry: ...
    def get(self, execution_id: UUID) -> QueueEntry: ...
    def journal(self, execution_id: UUID) -> tuple[JournalEntry, ...]: ...
    def recoverable(self) -> tuple[QueueEntry, ...]: ...
    def persist_dispatch(
        self,
        *,
        execution_id: UUID,
        worker_execution_id: UUID,
        plan_hash: str,
        canonical_plan_bytes: bytes,
        assigned_worker_identity: str,
        lease_expires_at: UtcInstant,
    ) -> WorkerDispatchState: ...
    def advance_dispatch(
        self,
        worker_execution_id: UUID,
        state: DispatchState,
        *,
        heartbeat_sequence: int,
        heartbeat_at: UtcInstant,
        terminal_evidence_digest: str | None = None,
        lease_expires_at: UtcInstant | None = None,
    ) -> WorkerDispatchState: ...
    def request_dispatch_cancellation(self, worker_execution_id: UUID) -> WorkerDispatchState: ...
    def begin_reconciliation(
        self, worker_execution_id: UUID, *, reason: str
    ) -> WorkerDispatchState: ...
    def resolve_reconciliation(
        self, worker_execution_id: UUID, outcome: ReconciliationState
    ) -> WorkerDispatchState: ...
    def replacement_dispatch_allowed(
        self, worker_execution_id: UUID, *, plan_hash: str
    ) -> bool: ...
    def expired_dispatches(self, at: UtcInstant) -> tuple[WorkerDispatchState, ...]: ...
    def get_dispatch(self, worker_execution_id: UUID) -> WorkerDispatchState: ...
    def enqueue_derivation(
        self,
        *,
        trigger: str,
        source_record_id: UUID,
        idempotency_key: str,
        correction_record_id: UUID | None = None,
        configuration_version: str | None = None,
        configuration_hash: str | None = None,
    ) -> DerivationJob: ...
    def derivations(self, state: DerivationState | None = None) -> tuple[DerivationJob, ...]: ...
    def reserve_performance_series(
        self,
        *,
        task_id: str,
        task_version: str,
        hardware_id: str,
        cpuset: frozenset[int] | None,
    ) -> PerformanceHostReservation: ...
    def performance_reservation(self, task_id: str, task_version: str) -> PerformanceHostReservation | None: ...


class InMemoryOperationsStore:
    """Thread-safe operations state with idempotent enqueue/finalize behavior."""

    def __init__(self, *, clock: Callable[[], datetime] = _utc_now_ms) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._queue: dict[UUID, QueueEntry] = {}
        self._keys: dict[str, UUID] = {}
        self._journal: list[JournalEntry] = []
        self._dispatches: dict[UUID, WorkerDispatchState] = {}
        self._dispatch_execution_ids: dict[UUID, UUID] = {}
        self._derivations: dict[UUID, DerivationJob] = {}
        self._derivation_keys: dict[str, UUID] = {}
        self._performance_reservations: dict[tuple[str, str], PerformanceHostReservation] = {}

    def _now(self) -> UtcInstant:
        return UtcInstant(self._clock())

    def enqueue(self, execution_id: UUID, request_payload: dict[str, Any], *, idempotency_key: str) -> QueueEntry:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key cannot be empty")
        with self._lock:
            existing_id = self._keys.get(idempotency_key)
            if existing_id is not None:
                existing = self._queue[existing_id]
                if existing.execution_id != execution_id or existing.request_payload != request_payload:
                    raise ValueError("operations idempotency key already identifies another request")
                return existing
            if execution_id in self._queue:
                raise ValueError(f"execution {execution_id} is already queued")
            now = self._now()
            entry = QueueEntry(
                execution_id=execution_id,
                idempotency_key=idempotency_key,
                request_payload=request_payload,
                state=OperationState.QUEUED,
                created_at=now,
                updated_at=now,
            )
            self._queue[execution_id] = entry
            self._keys[idempotency_key] = execution_id
            self._journal.append(JournalEntry(
                execution_id=execution_id,
                event_kind="queued",
                event_payload={},
                occurred_at=now,
            ))
            return entry

    def transition(self, execution_id: UUID, state: OperationState, event_kind: str, payload: dict[str, Any] | None = None) -> QueueEntry:
        allowed = {
            OperationState.QUEUED: {OperationState.LEASED, OperationState.RUNNING, OperationState.FINALIZING},
            OperationState.LEASED: {OperationState.RUNNING, OperationState.FINALIZING},
            OperationState.RUNNING: {OperationState.FINALIZING},
            OperationState.FINALIZING: {OperationState.TERMINAL},
            OperationState.TERMINAL: set(),
        }
        with self._lock:
            current = self.get(execution_id)
            if state == current.state:
                return current
            if state not in allowed[current.state]:
                raise ValueError(f"invalid operations transition {current.state.value} -> {state.value}")
            now = self._now()
            updated = current.model_copy(update={"state": state, "updated_at": now})
            self._queue[execution_id] = updated
            self._journal.append(JournalEntry(
                execution_id=execution_id,
                event_kind=event_kind,
                event_payload=payload or {},
                occurred_at=now,
            ))
            return updated

    def finalize(self, execution_id: UUID, terminal_record_id: UUID) -> QueueEntry:
        with self._lock:
            current = self.get(execution_id)
            if current.state == OperationState.TERMINAL:
                if current.terminal_record_id != terminal_record_id:
                    raise ValueError("execution already identifies another terminal record")
                return current
            if current.state != OperationState.FINALIZING:
                current = self.transition(execution_id, OperationState.FINALIZING, "finalizing")
            now = self._now()
            terminal = current.model_copy(update={
                "state": OperationState.TERMINAL,
                "terminal_record_id": terminal_record_id,
                "updated_at": now,
            })
            self._queue[execution_id] = terminal
            self._journal.append(JournalEntry(
                execution_id=execution_id,
                event_kind="terminal-recorded",
                event_payload={"record_id": str(terminal_record_id)},
                occurred_at=now,
            ))
            return terminal

    def get(self, execution_id: UUID) -> QueueEntry:
        try:
            return self._queue[execution_id]
        except KeyError as error:
            raise KeyError(f"unknown execution {execution_id}") from error

    def journal(self, execution_id: UUID) -> tuple[JournalEntry, ...]:
        return tuple(entry for entry in self._journal if entry.execution_id == execution_id)

    def recoverable(self) -> tuple[QueueEntry, ...]:
        with self._lock:
            return tuple(
                entry for entry in self._queue.values()
                if entry.state in {OperationState.LEASED, OperationState.RUNNING, OperationState.FINALIZING}
            )

    def persist_dispatch(
        self,
        *,
        execution_id: UUID,
        worker_execution_id: UUID,
        plan_hash: str,
        canonical_plan_bytes: bytes,
        assigned_worker_identity: str,
        lease_expires_at: UtcInstant,
    ) -> WorkerDispatchState:
        with self._lock:
            existing = self._dispatches.get(worker_execution_id)
            if existing is not None:
                if (
                    existing.execution_id != execution_id
                    or existing.plan_hash != plan_hash
                    or existing.canonical_plan_bytes != canonical_plan_bytes
                    or existing.assigned_worker_identity != assigned_worker_identity
                ):
                    raise ValueError("WorkerExecutionId already identifies another immutable dispatch")
                return existing
            other = self._dispatch_execution_ids.get(execution_id)
            if other is not None:
                raise ValueError("execution already has a different WorkerExecutionId")
            now = self._now()
            dispatch = WorkerDispatchState(
                execution_id=execution_id,
                worker_execution_id=worker_execution_id,
                plan_hash=plan_hash,
                canonical_plan_bytes=canonical_plan_bytes,
                assigned_worker_identity=assigned_worker_identity,
                state=DispatchState.PERSISTED,
                lease_expires_at=lease_expires_at,
                heartbeat_sequence=0,
                heartbeat_at=now,
            )
            self._dispatches[worker_execution_id] = dispatch
            self._dispatch_execution_ids[execution_id] = worker_execution_id
            return dispatch

    def get_dispatch(self, worker_execution_id: UUID) -> WorkerDispatchState:
        try:
            return self._dispatches[worker_execution_id]
        except KeyError as error:
            raise KeyError(f"unknown worker execution {worker_execution_id}") from error

    def advance_dispatch(
        self,
        worker_execution_id: UUID,
        state: DispatchState,
        *,
        heartbeat_sequence: int,
        heartbeat_at: UtcInstant,
        terminal_evidence_digest: str | None = None,
        lease_expires_at: UtcInstant | None = None,
    ) -> WorkerDispatchState:
        with self._lock:
            current = self.get_dispatch(worker_execution_id)
            if current.state.terminal:
                if (
                    state != current.state
                    or terminal_evidence_digest != current.terminal_evidence_digest
                ):
                    raise ValueError("terminal worker dispatch state is immutable")
                return current
            if state.rank < current.state.rank:
                raise ValueError("worker dispatch state cannot move backwards")
            if heartbeat_sequence < current.heartbeat_sequence:
                raise ValueError("worker heartbeat sequence cannot move backwards")
            if heartbeat_sequence == current.heartbeat_sequence and state == current.state:
                return current
            if state.terminal and not terminal_evidence_digest:
                raise ValueError("terminal worker dispatch state requires evidence digest")
            updated = current.model_copy(update={
                "state": state,
                "heartbeat_sequence": heartbeat_sequence,
                "heartbeat_at": heartbeat_at,
                "terminal_evidence_digest": terminal_evidence_digest,
                "lease_expires_at": lease_expires_at or current.lease_expires_at,
            })
            self._dispatches[worker_execution_id] = updated
            return updated

    def request_dispatch_cancellation(self, worker_execution_id: UUID) -> WorkerDispatchState:
        with self._lock:
            current = self.get_dispatch(worker_execution_id)
            if current.cancellation_requested or current.state.terminal:
                return current
            updated = current.model_copy(update={
                "state": DispatchState.CANCELLING,
                "cancellation_requested": True,
                "heartbeat_at": self._now(),
            })
            self._dispatches[worker_execution_id] = updated
            return updated

    def begin_reconciliation(
        self, worker_execution_id: UUID, *, reason: str
    ) -> WorkerDispatchState:
        if not reason.strip():
            raise ValueError("reconciliation reason is required")
        with self._lock:
            current = self.get_dispatch(worker_execution_id)
            if current.state.terminal:
                return current
            elif current.reconciliation_state in {
                ReconciliationState.REQUIRED,
                ReconciliationState.QUERYING,
            }:
                return current
            elif current.reconciliation_state in {
                ReconciliationState.ABSENT,
                ReconciliationState.CONFLICT,
            }:
                raise ValueError("resolved reconciliation state is immutable")
            else:
                now = self._now()
                updated = current.model_copy(update={
                    "reconciliation_state": ReconciliationState.REQUIRED,
                    "reconciliation_reason": reason,
                    "reconciliation_started_at": now,
                    "reconciliation_resolved_at": None,
                })
            self._dispatches[worker_execution_id] = updated
            return updated

    def resolve_reconciliation(
        self, worker_execution_id: UUID, outcome: ReconciliationState
    ) -> WorkerDispatchState:
        if outcome not in {
            ReconciliationState.RESUMED,
            ReconciliationState.TERMINAL,
            ReconciliationState.ABSENT,
            ReconciliationState.CONFLICT,
        }:
            raise ValueError("reconciliation outcome must be resolved")
        with self._lock:
            current = self.get_dispatch(worker_execution_id)
            if current.reconciliation_state == outcome:
                return current
            if current.reconciliation_state not in {
                ReconciliationState.REQUIRED,
                ReconciliationState.QUERYING,
            }:
                raise ValueError("reconciliation was not required")
            updated = current.model_copy(update={
                "reconciliation_state": outcome,
                "reconciliation_resolved_at": self._now(),
            })
            self._dispatches[worker_execution_id] = updated
            return updated

    def replacement_dispatch_allowed(
        self, worker_execution_id: UUID, *, plan_hash: str
    ) -> bool:
        with self._lock:
            current = self.get_dispatch(worker_execution_id)
            if current.plan_hash != plan_hash:
                raise ValueError("replacement plan hash differs from persisted dispatch")
            return current.replacement_dispatch_allowed

    def expired_dispatches(self, at: UtcInstant) -> tuple[WorkerDispatchState, ...]:
        with self._lock:
            return tuple(
                item
                for item in self._dispatches.values()
                if not item.state.terminal and item.lease_expires_at.root <= at.root
            )

    def enqueue_derivation(
        self,
        *,
        trigger: str,
        source_record_id: UUID,
        idempotency_key: str,
        correction_record_id: UUID | None = None,
        configuration_version: str | None = None,
        configuration_hash: str | None = None,
    ) -> DerivationJob:
        if not trigger.strip() or not idempotency_key.strip():
            raise ValueError("derivation trigger and idempotency key are required")
        with self._lock:
            existing_id = self._derivation_keys.get(idempotency_key)
            if existing_id is not None:
                existing = self._derivations[existing_id]
                if (
                    existing.source_record_id != source_record_id
                    or existing.correction_record_id != correction_record_id
                    or existing.trigger != trigger
                ):
                    raise ValueError("derivation idempotency key already identifies another job")
                return existing
            job = DerivationJob(
                job_id=uuid4(),
                idempotency_key=idempotency_key,
                trigger=trigger,
                source_record_id=source_record_id,
                correction_record_id=correction_record_id,
                configuration_version=configuration_version,
                configuration_hash=configuration_hash,
                created_at=self._now(),
            )
            self._derivations[job.job_id] = job
            self._derivation_keys[idempotency_key] = job.job_id
            return job

    def derivations(self, state: DerivationState | None = None) -> tuple[DerivationJob, ...]:
        with self._lock:
            jobs = tuple(self._derivations.values())
        if state is None:
            return jobs
        return tuple(job for job in jobs if job.state == state)

    def reserve_performance_series(
        self,
        *,
        task_id: str,
        task_version: str,
        hardware_id: str,
        cpuset: frozenset[int] | None,
    ) -> PerformanceHostReservation:
        if not task_id.strip() or not task_version.strip() or not hardware_id.strip():
            raise ValueError("Task, version, and Hardware_ID are required")
        key = (task_id, task_version)
        with self._lock:
            existing = self._performance_reservations.get(key)
            if existing is not None:
                if existing.hardware_id != hardware_id or existing.cpuset != cpuset:
                    raise ReservationConflict(
                        f"performance series is reserved for Hardware_ID {existing.hardware_id!r} "
                        f"and cpuset {sorted(existing.cpuset) if existing.cpuset is not None else None}"
                    )
                return existing
            reservation = PerformanceHostReservation(
                reservation_id=uuid4(),
                task_id=task_id,
                task_version=task_version,
                hardware_id=hardware_id,
                cpuset=cpuset,
                created_at=self._now(),
            )
            self._performance_reservations[key] = reservation
            return reservation

    def performance_reservation(
        self, task_id: str, task_version: str
    ) -> PerformanceHostReservation | None:
        with self._lock:
            return self._performance_reservations.get((task_id, task_version))


class PostgreSQLOperationsStore:
    """Small psycopg client for mutable operations rows."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    @staticmethod
    def _entry(row: tuple[Any, ...]) -> QueueEntry:
        return QueueEntry(
            execution_id=row[0], idempotency_key=row[1], request_payload=row[2],
            state=row[3], created_at=row[4], updated_at=row[5], terminal_record_id=row[6],
        )

    def enqueue(self, execution_id: UUID, request_payload: dict[str, Any], *, idempotency_key: str) -> QueueEntry:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO operations.run_queue(execution_id,idempotency_key,request_payload,state) "
                "VALUES (%s,%s,%s,'queued') ON CONFLICT (execution_id) DO NOTHING",
                (execution_id, idempotency_key, Jsonb(request_payload)),
            )
            cursor.execute(
                "INSERT INTO operations.execution_journal(execution_id,event_kind,event_payload) "
                "VALUES (%s,'queued','{}'::jsonb) ON CONFLICT DO NOTHING",
                (execution_id,),
            )
        return self.get(execution_id)

    def transition(self, execution_id: UUID, state: OperationState, event_kind: str, payload: dict[str, Any] | None = None) -> QueueEntry:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE operations.run_queue SET state=%s, updated_at=date_trunc('milliseconds',pg_catalog.clock_timestamp()) "
                "WHERE execution_id=%s AND state<>'terminal'",
                (state.value, execution_id),
            )
            cursor.execute(
                "INSERT INTO operations.execution_journal(execution_id,event_kind,event_payload) VALUES (%s,%s,%s)",
                (execution_id, event_kind, Jsonb(payload or {})),
            )
        return self.get(execution_id)

    def finalize(self, execution_id: UUID, terminal_record_id: UUID) -> QueueEntry:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE operations.run_queue SET state='terminal',terminal_record_id=%s,updated_at=date_trunc('milliseconds',pg_catalog.clock_timestamp()) "
                "WHERE execution_id=%s AND (terminal_record_id IS NULL OR terminal_record_id=%s)",
                (terminal_record_id, execution_id, terminal_record_id),
            )
            cursor.execute(
                "INSERT INTO operations.execution_journal(execution_id,event_kind,event_payload) VALUES (%s,'terminal-recorded',%s)",
                (execution_id, Jsonb({"record_id": str(terminal_record_id)})),
            )
        return self.get(execution_id)

    def get(self, execution_id: UUID) -> QueueEntry:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT execution_id,idempotency_key,request_payload,state,created_at,updated_at,terminal_record_id "
                "FROM operations.run_queue WHERE execution_id=%s",
                (execution_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise KeyError(f"unknown execution {execution_id}")
        return self._entry(row)

    def journal(self, execution_id: UUID) -> tuple[JournalEntry, ...]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT execution_id,event_kind,event_payload,occurred_at FROM operations.execution_journal "
                "WHERE execution_id=%s ORDER BY journal_id",
                (execution_id,),
            )
            return tuple(JournalEntry(execution_id=r[0], event_kind=r[1], event_payload=r[2], occurred_at=r[3]) for r in cursor.fetchall())

    def recoverable(self) -> tuple[QueueEntry, ...]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT execution_id,idempotency_key,request_payload,state,created_at,updated_at,terminal_record_id "
                "FROM operations.run_queue WHERE state IN ('leased','running','finalizing') ORDER BY created_at"
            )
            return tuple(self._entry(row) for row in cursor.fetchall())

    @staticmethod
    def _dispatch(row: tuple[Any, ...]) -> WorkerDispatchState:
        return WorkerDispatchState(
            worker_execution_id=row[0], execution_id=row[1], plan_hash=row[2],
            canonical_plan_bytes=bytes(row[3]), assigned_worker_identity=row[4],
            state=row[5], lease_expires_at=row[6], heartbeat_sequence=row[7],
            heartbeat_at=row[8], cancellation_requested=row[9],
            terminal_evidence_digest=row[10], reconciliation_state=row[11],
            reconciliation_reason=row[12], reconciliation_started_at=row[13],
            reconciliation_resolved_at=row[14],
        )

    def persist_dispatch(
        self,
        *,
        execution_id: UUID,
        worker_execution_id: UUID,
        plan_hash: str,
        canonical_plan_bytes: bytes,
        assigned_worker_identity: str,
        lease_expires_at: UtcInstant,
    ) -> WorkerDispatchState:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO operations.worker_dispatch("
                "worker_execution_id,execution_id,plan_hash,canonical_plan_bytes,"
                "assigned_worker_identity,state,lease_expires_at) "
                "VALUES (%s,%s,%s,%s,%s,'persisted',%s) "
                "ON CONFLICT (worker_execution_id) DO NOTHING",
                (worker_execution_id, execution_id, plan_hash, canonical_plan_bytes,
                 assigned_worker_identity, lease_expires_at.root),
            )
        existing = self.get_dispatch(worker_execution_id)
        if (
            existing.execution_id != execution_id
            or existing.plan_hash != plan_hash
            or existing.canonical_plan_bytes != canonical_plan_bytes
            or existing.assigned_worker_identity != assigned_worker_identity
        ):
            raise ValueError("WorkerExecutionId already identifies another immutable dispatch")
        return existing

    def get_dispatch(self, worker_execution_id: UUID) -> WorkerDispatchState:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT worker_execution_id,execution_id,plan_hash,canonical_plan_bytes,"
                "assigned_worker_identity,state,lease_expires_at,heartbeat_sequence,"
                "heartbeat_at,cancellation_requested,terminal_evidence_digest,"
                "reconciliation_state,reconciliation_reason,reconciliation_started_at,"
                "reconciliation_resolved_at "
                "FROM operations.worker_dispatch WHERE worker_execution_id=%s",
                (worker_execution_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise KeyError(f"unknown worker execution {worker_execution_id}")
        return self._dispatch(row)

    def advance_dispatch(
        self,
        worker_execution_id: UUID,
        state: DispatchState,
        *,
        heartbeat_sequence: int,
        heartbeat_at: UtcInstant,
        terminal_evidence_digest: str | None = None,
        lease_expires_at: UtcInstant | None = None,
    ) -> WorkerDispatchState:
        current = self.get_dispatch(worker_execution_id)
        if current.state.terminal:
            if state != current.state or terminal_evidence_digest != current.terminal_evidence_digest:
                raise ValueError("terminal worker dispatch state is immutable")
            return current
        if state.rank < current.state.rank:
            raise ValueError("worker dispatch state cannot move backwards")
        if heartbeat_sequence < current.heartbeat_sequence:
            raise ValueError("worker heartbeat sequence cannot move backwards")
        if heartbeat_sequence == current.heartbeat_sequence and state == current.state:
            return current
        if state.terminal and not terminal_evidence_digest:
            raise ValueError("terminal worker dispatch state requires evidence digest")
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE operations.worker_dispatch SET state=%s,heartbeat_sequence=%s,"
                "heartbeat_at=%s,terminal_evidence_digest=%s,lease_expires_at=COALESCE(%s,lease_expires_at) "
                "WHERE worker_execution_id=%s",
                (state.value, heartbeat_sequence, heartbeat_at.root,
                 terminal_evidence_digest,
                 lease_expires_at.root if lease_expires_at is not None else None,
                 worker_execution_id),
            )
        return self.get_dispatch(worker_execution_id)

    def request_dispatch_cancellation(self, worker_execution_id: UUID) -> WorkerDispatchState:
        current = self.get_dispatch(worker_execution_id)
        if current.state.terminal or current.cancellation_requested:
            return current
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE operations.worker_dispatch SET state='cancelling',"
                "cancellation_requested=true,heartbeat_at=date_trunc('milliseconds',pg_catalog.clock_timestamp()) "
                "WHERE worker_execution_id=%s",
                (worker_execution_id,),
            )
        return self.get_dispatch(worker_execution_id)

    def begin_reconciliation(
        self, worker_execution_id: UUID, *, reason: str
    ) -> WorkerDispatchState:
        if not reason.strip():
            raise ValueError("reconciliation reason is required")
        current = self.get_dispatch(worker_execution_id)
        if current.state.terminal:
            return current
        if current.reconciliation_state in {
            ReconciliationState.REQUIRED,
            ReconciliationState.QUERYING,
        }:
            return current
        if current.reconciliation_state in {
            ReconciliationState.ABSENT,
            ReconciliationState.CONFLICT,
        }:
            raise ValueError("resolved reconciliation state is immutable")
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE operations.worker_dispatch SET reconciliation_state='required',"
                "reconciliation_reason=%s,reconciliation_started_at=date_trunc('milliseconds',pg_catalog.clock_timestamp()),"
                "reconciliation_resolved_at=NULL WHERE worker_execution_id=%s",
                (reason, worker_execution_id),
            )
        return self.get_dispatch(worker_execution_id)

    def resolve_reconciliation(
        self, worker_execution_id: UUID, outcome: ReconciliationState
    ) -> WorkerDispatchState:
        if outcome not in {
            ReconciliationState.RESUMED,
            ReconciliationState.TERMINAL,
            ReconciliationState.ABSENT,
            ReconciliationState.CONFLICT,
        }:
            raise ValueError("reconciliation outcome must be resolved")
        current = self.get_dispatch(worker_execution_id)
        if current.reconciliation_state == outcome:
            return current
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE operations.worker_dispatch SET reconciliation_state=%s,"
                "reconciliation_resolved_at=date_trunc('milliseconds',pg_catalog.clock_timestamp()) "
                "WHERE worker_execution_id=%s AND reconciliation_state IN ('required','querying')",
                (outcome.value, worker_execution_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("reconciliation was not required")
        return self.get_dispatch(worker_execution_id)

    def replacement_dispatch_allowed(
        self, worker_execution_id: UUID, *, plan_hash: str
    ) -> bool:
        current = self.get_dispatch(worker_execution_id)
        if current.plan_hash != plan_hash:
            raise ValueError("replacement plan hash differs from persisted dispatch")
        return current.replacement_dispatch_allowed

    def expired_dispatches(self, at: UtcInstant) -> tuple[WorkerDispatchState, ...]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT worker_execution_id,execution_id,plan_hash,canonical_plan_bytes,"
                "assigned_worker_identity,state,lease_expires_at,heartbeat_sequence,"
                "heartbeat_at,cancellation_requested,terminal_evidence_digest,"
                "reconciliation_state,reconciliation_reason,reconciliation_started_at,"
                "reconciliation_resolved_at FROM operations.worker_dispatch "
                "WHERE lease_expires_at<=%s AND state NOT IN "
                "('succeeded','failed','cancelled','refused') ORDER BY worker_execution_id",
                (at.root,),
            )
            return tuple(self._dispatch(row) for row in cursor.fetchall())

    @staticmethod
    def _derivation(row: tuple[Any, ...]) -> DerivationJob:
        return DerivationJob(
            job_id=row[0], idempotency_key=row[1], trigger=row[2], source_record_id=row[3],
            correction_record_id=row[4], configuration_version=row[5], configuration_hash=row[6],
            state=row[7], created_at=row[8],
        )

    def enqueue_derivation(
        self,
        *,
        trigger: str,
        source_record_id: UUID,
        idempotency_key: str,
        correction_record_id: UUID | None = None,
        configuration_version: str | None = None,
        configuration_hash: str | None = None,
    ) -> DerivationJob:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO operations.metric_derivation_queue("
                "job_id,idempotency_key,trigger,source_record_id,correction_record_id,"
                "configuration_version,configuration_hash) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (idempotency_key) DO NOTHING",
                (uuid4(), idempotency_key, trigger, source_record_id, correction_record_id,
                 configuration_version, configuration_hash),
            )
            cursor.execute(
                "SELECT job_id,idempotency_key,trigger,source_record_id,correction_record_id,"
                "configuration_version,configuration_hash,state,created_at "
                "FROM operations.metric_derivation_queue WHERE idempotency_key=%s",
                (idempotency_key,),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("failed to enqueue metric derivation")
        return self._derivation(row)

    def derivations(self, state: DerivationState | None = None) -> tuple[DerivationJob, ...]:
        query = (
            "SELECT job_id,idempotency_key,trigger,source_record_id,correction_record_id,"
            "configuration_version,configuration_hash,state,created_at "
            "FROM operations.metric_derivation_queue"
        )
        parameters: tuple[Any, ...] = ()
        if state is not None:
            query += " WHERE state=%s"
            parameters = (state.value,)
        query += " ORDER BY created_at,job_id"
        with self.connection.cursor() as cursor:
            cursor.execute(query, parameters)
            return tuple(self._derivation(row) for row in cursor.fetchall())

    @staticmethod
    def _performance_reservation(row: tuple[Any, ...]) -> PerformanceHostReservation:
        return PerformanceHostReservation(
            reservation_id=row[0], task_id=row[1], task_version=row[2],
            hardware_id=row[3], cpuset=frozenset(row[4]) if row[4] is not None else None,
            created_at=row[5],
        )

    def reserve_performance_series(
        self,
        *,
        task_id: str,
        task_version: str,
        hardware_id: str,
        cpuset: frozenset[int] | None,
    ) -> PerformanceHostReservation:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO operations.performance_series_reservations("
                "reservation_id,task_id,task_version,hardware_id,cpuset) "
                "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (task_id,task_version) DO NOTHING",
                (uuid4(), task_id, task_version, hardware_id, sorted(cpuset) if cpuset is not None else None),
            )
        existing = self.performance_reservation(task_id, task_version)
        if existing is None:
            raise RuntimeError("failed to reserve performance series host")
        if existing.hardware_id != hardware_id or existing.cpuset != cpuset:
            raise ReservationConflict(
                f"performance series is reserved for Hardware_ID {existing.hardware_id!r} "
                f"and cpuset {sorted(existing.cpuset) if existing.cpuset is not None else None}"
            )
        return existing

    def performance_reservation(
        self, task_id: str, task_version: str
    ) -> PerformanceHostReservation | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT reservation_id,task_id,task_version,hardware_id,cpuset,created_at "
                "FROM operations.performance_series_reservations WHERE task_id=%s AND task_version=%s",
                (task_id, task_version),
            )
            row = cursor.fetchone()
        return None if row is None else self._performance_reservation(row)
