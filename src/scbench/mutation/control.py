"""Unmodified control replay for query-level mutation comparability."""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterable, Mapping
from typing import Any
from uuid import UUID, uuid4

from pydantic import Field

from scbench.adapters.protocol import CapabilityReport
from scbench.core import AttemptResult, MutationKind, StrictModel
from scbench.store import RecordEnvelope, RecordType, ResultsStore
from scbench.sweep.direct import (
    DirectExecutionPurpose,
    DirectSolverExecutor,
    DirectSolverRequest,
    DirectSolverResult,
)

CONTROL_REPLAY_SCHEMA_VERSION = "mutation-control-run-v1"


class BaseSolverPair(StrictModel):
    root_goal_id: str = Field(min_length=1)
    solver: str = Field(min_length=1)
    base_attempt_result: AttemptResult
    request: DirectSolverRequest


class ControlPairOutcome(StrictModel):
    root_goal_id: str
    solver: str
    base_attempt_result: AttemptResult
    control_attempt_result: AttemptResult
    comparable: bool
    reason: str | None = None
    direct_result: dict[str, Any] | None = None
    failure: str | None = None


class ControlReplayRecord(StrictModel):
    mutation_run_id: UUID
    base_run_id: str = Field(min_length=1)
    kind: MutationKind = MutationKind.CONTROL
    configured_mutation_count: bool = False
    stability_denominator: bool = False
    outcomes: tuple[ControlPairOutcome, ...]

    def comparability(self) -> dict[tuple[str, str], bool]:
        return {(item.root_goal_id, item.solver): item.comparable for item in self.outcomes}


class StoredControlReplay(StrictModel):
    record: ControlReplayRecord
    envelope: RecordEnvelope[object] | None = None


def _default_classifier(result: DirectSolverResult) -> AttemptResult:
    process = result.process
    if process.signal is not None or process.exit_status != 0:
        return AttemptResult.ERROR
    # Solver-specific stdout parsing belongs to the adapter.  A successful fake
    # process is proved by default; production callers pass the pinned parser.
    return AttemptResult.PROVED


def _json_evidence(value: Any) -> Any:
    """Encode binary process evidence losslessly for canonical JSON storage."""

    if isinstance(value, bytes):
        return {"encoding": "base64", "data": base64.b64encode(value).decode("ascii")}
    if isinstance(value, Mapping):
        return {str(key): _json_evidence(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_evidence(item) for item in value]
    return value


class ControlReplayService:
    def __init__(
        self,
        executor: DirectSolverExecutor,
        *,
        store: ResultsStore | None = None,
        classifier: Callable[[DirectSolverResult], AttemptResult] = _default_classifier,
    ) -> None:
        self.executor = executor
        self.store = store
        self.classifier = classifier

    def replay(
        self,
        *,
        base_run_id: str,
        pairs: Iterable[BaseSolverPair],
        capabilities: CapabilityReport,
        mutation_run_id: UUID | None = None,
    ) -> StoredControlReplay:
        """Replay every Base input before a query mutant can be generated."""

        identifier = mutation_run_id or uuid4()
        outcomes: list[ControlPairOutcome] = []
        seen: set[tuple[str, str]] = set()
        for ordinal, pair in enumerate(pairs):
            key = (pair.root_goal_id, pair.solver)
            if key in seen:
                raise ValueError(f"duplicate control pair {key!r}")
            seen.add(key)
            request = pair.request.model_copy(
                update={"purpose": DirectExecutionPurpose.CONTROL_REPLAY}
            )
            try:
                direct = self.executor.execute(
                    request,
                    capabilities,
                    execution_id=f"control-{identifier}-{ordinal:05d}",
                )
                control_result = self.classifier(direct)
                failure = None
            except Exception as error:
                direct = None
                control_result = AttemptResult.ERROR
                failure = str(error)
            comparable = (
                pair.base_attempt_result == AttemptResult.PROVED
                and control_result == AttemptResult.PROVED
            )
            if pair.base_attempt_result != AttemptResult.PROVED:
                reason = "base-attempt-not-proved"
            elif control_result != AttemptResult.PROVED:
                reason = "control-did-not-reproduce-proved-base-attempt"
            else:
                reason = None
            outcomes.append(
                ControlPairOutcome(
                    root_goal_id=pair.root_goal_id,
                    solver=pair.solver,
                    base_attempt_result=pair.base_attempt_result,
                    control_attempt_result=control_result,
                    comparable=comparable,
                    reason=reason,
                    direct_result=(
                        None
                        if direct is None
                        else _json_evidence(direct.model_dump(mode="python"))
                    ),
                    failure=failure,
                )
            )
        record = ControlReplayRecord(
            mutation_run_id=identifier,
            base_run_id=base_run_id,
            outcomes=tuple(outcomes),
        )
        envelope = None
        if self.store is not None:
            envelope = self.store.append(
                RecordType.MUTATION_RUN,
                CONTROL_REPLAY_SCHEMA_VERSION,
                record,
                idempotency_key=f"mutation-control:{base_run_id}:{identifier}",
            )
        return StoredControlReplay(record=record, envelope=envelope)
