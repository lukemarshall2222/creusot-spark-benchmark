"""Control-first orchestration for query Mutation_Runs."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from pydantic import Field

from scbench.adapters.protocol import CapabilityReport
from scbench.core import MutationKind, StrictModel
from scbench.metrics.stability import MutationGoalObservation, MutationRunObservation
from scbench.mutation.control import (
    BaseSolverPair,
    ControlPairOutcome,
    ControlReplayService,
    StoredControlReplay,
)
from scbench.mutation.planner import MutationPlan, MutationPlanEntry, QUERY_MUTATION_KINDS
from scbench.ops import OperationsStore
from scbench.store import RecordEnvelope, RecordType, ResultsStore

MUTATION_RUN_SCHEMA_VERSION = "mutation-run-v1"


class QueryMutationExecution(StrictModel):
    observation: MutationRunObservation
    full_evidence: dict[str, Any] = Field(default_factory=dict)


class QueryMutationRunRecord(StrictModel):
    base_run_id: str
    mutation: MutationPlanEntry
    observation: MutationRunObservation
    control_outcomes: tuple[ControlPairOutcome, ...]
    full_evidence: dict[str, Any]


class QueryMutationSeriesResult(StrictModel):
    control: StoredControlReplay
    mutation_records: tuple[QueryMutationRunRecord, ...]
    envelopes: tuple[RecordEnvelope[object], ...]


MutationExecutor = Callable[
    [MutationPlanEntry, tuple[ControlPairOutcome, ...]], QueryMutationExecution
]


def apply_control_comparability(
    observation: MutationRunObservation,
    outcomes: tuple[ControlPairOutcome, ...],
) -> MutationRunObservation:
    """Mark exactly the root/Solver pairs whose proved Base control reproduced."""

    comparability = {
        (item.root_goal_id, item.solver): item.comparable for item in outcomes
    }
    goals: list[MutationGoalObservation] = []
    for goal in observation.goals:
        comparable = goal.comparable
        if observation.query_level and goal.solver is None:
            comparable = False
        elif goal.solver is not None:
            comparable = comparable and comparability.get(
                (goal.base_goal_id, goal.solver), False
            )
        goals.append(goal.model_copy(update={"comparable": comparable}))
    return observation.model_copy(update={"goals": tuple(goals)})


class MutationWorkflow:
    """Execute the mandatory control before invoking any query mutant."""

    def __init__(
        self,
        *,
        control_service: ControlReplayService,
        results: ResultsStore,
        operations: OperationsStore,
    ) -> None:
        self.control_service = control_service
        self.results = results
        self.operations = operations

    def execute_query_series(
        self,
        *,
        plan: MutationPlan,
        control_pairs: Iterable[BaseSolverPair],
        capabilities: CapabilityReport,
        execute_mutation: MutationExecutor,
    ) -> QueryMutationSeriesResult:
        query_entries = tuple(entry for entry in plan.entries if entry.kind in QUERY_MUTATION_KINDS)
        if len(query_entries) != len(plan.entries):
            raise ValueError("query workflow accepts only query-level Mutation plan entries")
        control = self.control_service.replay(
            base_run_id=plan.base_run_id,
            pairs=control_pairs,
            capabilities=capabilities,
        )
        records: list[QueryMutationRunRecord] = []
        envelopes: list[RecordEnvelope[object]] = []
        for entry in query_entries:
            execution = execute_mutation(entry, control.record.outcomes)
            if execution.observation.kind != entry.kind:
                raise ValueError("Mutation executor returned the wrong Mutation kind")
            observation = apply_control_comparability(
                execution.observation, control.record.outcomes
            )
            record = QueryMutationRunRecord(
                base_run_id=plan.base_run_id,
                mutation=entry,
                observation=observation,
                control_outcomes=control.record.outcomes,
                full_evidence=execution.full_evidence,
            )
            envelope = self.results.append(
                RecordType.MUTATION_RUN,
                MUTATION_RUN_SCHEMA_VERSION,
                record,
                idempotency_key=f"mutation:{entry.mutation_id}",
            )
            self.operations.enqueue_derivation(
                trigger="mutation-run-appended:stability",
                source_record_id=envelope.record_id,
                idempotency_key=f"metric-derivation:stability:{envelope.record_id}",
            )
            records.append(record)
            envelopes.append(envelope)
        return QueryMutationSeriesResult(
            control=control,
            mutation_records=tuple(records),
            envelopes=tuple(envelopes),
        )
