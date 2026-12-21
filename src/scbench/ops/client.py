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
from uuid import UUID

import psycopg
from pydantic import Field
from psycopg.types.json import Jsonb

from scbench.core import StrictModel, UtcInstant


def _utc_now_ms() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=(now.microsecond // 1_000) * 1_000)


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


class JournalEntry(StrictModel):
    execution_id: UUID
    event_kind: str = Field(min_length=1)
    event_payload: dict[str, Any]
    occurred_at: UtcInstant


class OperationsStore(Protocol):
    def enqueue(self, execution_id: UUID, request_payload: dict[str, Any], *, idempotency_key: str) -> QueueEntry: ...
    def transition(self, execution_id: UUID, state: OperationState, event_kind: str, payload: dict[str, Any] | None = None) -> QueueEntry: ...
    def finalize(self, execution_id: UUID, terminal_record_id: UUID) -> QueueEntry: ...
    def get(self, execution_id: UUID) -> QueueEntry: ...
    def journal(self, execution_id: UUID) -> tuple[JournalEntry, ...]: ...
    def recoverable(self) -> tuple[QueueEntry, ...]: ...


class InMemoryOperationsStore:
    """Thread-safe operations state with idempotent enqueue/finalize behavior."""

    def __init__(self, *, clock: Callable[[], datetime] = _utc_now_ms) -> None:
        self._clock = clock
        self._lock = threading.RLock()
        self._queue: dict[UUID, QueueEntry] = {}
        self._keys: dict[str, UUID] = {}
        self._journal: list[JournalEntry] = []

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
                "UPDATE operations.run_queue SET state=%s, updated_at=pg_catalog.clock_timestamp() "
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
                "UPDATE operations.run_queue SET state='terminal',terminal_record_id=%s,updated_at=pg_catalog.clock_timestamp() "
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
