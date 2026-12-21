"""Application service coordinating plan, execute, compare, and append."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from scbench.archive.fs import ArtifactArchive
from scbench.reproduce.compare import (
    append_reproduction_record,
    compare_archived_run_records,
    comparison_matches,
    finalize_reproduction_record,
)
from scbench.reproduce.planner import ReproductionPlan, ReproductionPlanner
from scbench.run.models import RunRecord, RunRequester
from scbench.store.client import RecordEnvelope, ResultsStore
from scbench.store.corrections import effective_record


class ReproductionExecutor(Protocol):
    """Execute a plan without appending its terminal Run_Record."""

    def execute(self, plan: ReproductionPlan) -> RunRecord: ...


@dataclass(frozen=True, slots=True)
class ReproductionServiceResult:
    state: str
    message: str
    record_id: UUID | None = None
    envelope: RecordEnvelope[object] | None = None


class ReproductionService:
    def __init__(
        self,
        *,
        planner: ReproductionPlanner,
        executor: ReproductionExecutor,
        results: ResultsStore,
        archive: ArtifactArchive,
    ) -> None:
        self.planner = planner
        self.executor = executor
        self.results = results
        self.archive = archive

    def reproduce(
        self,
        run_record_id: UUID | str,
        requester: RunRequester,
        *,
        request_id: UUID | None = None,
    ) -> ReproductionServiceResult:
        planning = self.planner.plan(
            run_record_id, requester, request_id=request_id
        )
        if planning.refused:
            assert planning.refused_envelope is not None
            return ReproductionServiceResult(
                state="refused",
                message=(
                    "reproduction refused; Refused_Run_Record "
                    f"{planning.refused_envelope.record_id} was stored"
                ),
                record_id=planning.refused_envelope.record_id,
                envelope=planning.refused_envelope,
            )
        assert planning.plan is not None
        plan = planning.plan
        original = RunRecord.model_validate(
            effective_record(self.results, plan.original_run_record_id).effective_payload
        )
        reproduced = self.executor.execute(plan)
        comparison = compare_archived_run_records(
            original,
            reproduced,
            archive=self.archive,
            configuration=plan.configuration,
        )
        final = finalize_reproduction_record(
            reproduced,
            original_run_record_id=plan.original_run_record_id,
            requester=requester,
            applied_correction_ids=plan.applied_correction_ids,
            comparison=comparison,
        )
        envelope = append_reproduction_record(self.results, final)
        matched = comparison_matches(comparison)
        return ReproductionServiceResult(
            state="matched" if matched else "mismatched",
            message=(
                f"reproduction {'matched' if matched else 'mismatched'}; "
                f"Run_Record {envelope.record_id} was stored"
            ),
            record_id=envelope.record_id,
            envelope=envelope,
        )
