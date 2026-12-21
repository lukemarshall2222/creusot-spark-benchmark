from __future__ import annotations

from uuid import UUID, uuid4

from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from scbench.ops import InMemoryOperationsStore, OperationState
from scbench.store import InMemoryResultsStore, RecordType


# Feature: spark-creusot-controlled-benchmark, Property 14: One execution produces one terminal record
# **Validates: Requirements 10.4, 10.7**
class TerminalRecordMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.results = InMemoryResultsStore()
        self.operations = InMemoryOperationsStore()
        self.execution_id = uuid4()
        self.operations.enqueue(self.execution_id, {"request_id": str(self.execution_id)}, idempotency_key=f"execution:{self.execution_id}")
        self.terminal: tuple[RecordType, UUID] | None = None

    def _finish(self, kind: RecordType, status: str) -> None:
        if self.terminal is not None:
            return
        envelope = self.results.append(
            kind,
            "terminal-v1",
            {"execution_id": str(self.execution_id), "status": status},
            idempotency_key=f"execution:{self.execution_id}",
        )
        if self.operations.get(self.execution_id).state != OperationState.FINALIZING:
            self.operations.transition(self.execution_id, OperationState.FINALIZING, "finalizing")
        self.operations.finalize(self.execution_id, envelope.record_id)
        self.terminal = kind, envelope.record_id

    @rule()
    def retry_queue(self) -> None:
        self.operations.enqueue(self.execution_id, {"request_id": str(self.execution_id)}, idempotency_key=f"execution:{self.execution_id}")

    @rule()
    def start(self) -> None:
        if self.terminal is None and self.operations.get(self.execution_id).state == OperationState.QUEUED:
            self.operations.transition(self.execution_id, OperationState.RUNNING, "running")

    @rule()
    def refuse(self) -> None:
        self._finish(RecordType.REFUSED_RUN, "refused")

    @rule()
    def complete(self) -> None:
        self._finish(RecordType.RUN, "completed")

    @rule()
    def timeout(self) -> None:
        self._finish(RecordType.RUN, "run-timeout")

    @rule()
    def error(self) -> None:
        self._finish(RecordType.RUN, "tool-error")

    @rule()
    def restart(self) -> None:
        if self.operations.get(self.execution_id).state in {OperationState.RUNNING, OperationState.FINALIZING}:
            self._finish(RecordType.RUN, "tool-error")

    @rule()
    def retry_terminal_write(self) -> None:
        if self.terminal is None:
            return
        kind, record_id = self.terminal
        envelope = self.results.get(record_id)
        retried = self.results.append(
            kind,
            envelope.schema_version,
            envelope.decoded_payload(),
            idempotency_key=f"execution:{self.execution_id}",
        )
        assert retried.record_id == record_id

    @invariant()
    def at_most_one_terminal_record_exists(self) -> None:
        records = [
            envelope for kind in (RecordType.RUN, RecordType.REFUSED_RUN)
            for envelope in self.results.records(kind)
            if envelope.decoded_payload().get("execution_id") == str(self.execution_id)
        ]
        assert len(records) <= 1
        if self.terminal is not None:
            assert len(records) == 1
            assert self.operations.get(self.execution_id).terminal_record_id == records[0].record_id


TestTerminalRecordMachine = TerminalRecordMachine.TestCase
