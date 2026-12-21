"""Application service coordinating plan, execute, compare, and append."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol
from uuid import UUID

from scbench.archive.fs import ArtifactArchive
from scbench.reproduce.compare import (
    append_reproduction_record,
    compare_archived_run_records,
    comparison_matches,
    finalize_reproduction_record,
)
from scbench.reproduce.planner import ReproductionPlan, ReproductionPlanner
from scbench.config import ApprovalStatus
from scbench.core import UtcInstant
from scbench.corpus.models import ConfigurationVersionReference
from scbench.reproduce.workers import (
    ReproductionLocalProvisioner,
    ReproductionWorkerCandidate,
    ReproductionWorkerSelection,
    ReproductionWorkerSelector,
)
from scbench.run.models import (
    CheckFailure,
    CheckResult,
    CheckStatus,
    RefusedRunRecord,
    RunRecord,
    RunRequester,
)
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore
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
    worker_selection: ReproductionWorkerSelection | None = None


class ReproductionService:
    def __init__(
        self,
        *,
        planner: ReproductionPlanner,
        executor: ReproductionExecutor,
        results: ResultsStore,
        archive: ArtifactArchive,
        worker_selector: ReproductionWorkerSelector | None = None,
        available_workers: Callable[[], tuple[ReproductionWorkerCandidate, ...]] | None = None,
        local_provisioner: ReproductionLocalProvisioner | None = None,
    ) -> None:
        self.planner = planner
        self.executor = executor
        self.results = results
        self.archive = archive
        self.worker_selector = worker_selector
        self.available_workers = available_workers
        self.local_provisioner = local_provisioner

    @staticmethod
    def _now() -> UtcInstant:
        value = datetime.now(timezone.utc)
        return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))

    def _append_worker_refusal(
        self, plan: ReproductionPlan, selection: ReproductionWorkerSelection
    ) -> RecordEnvelope[object]:
        now = self._now()
        failures = tuple(
            CheckFailure(
                code="reproduction-worker-incompatible",
                message=f"worker {item.worker_identity!r} cannot execute the recorded Run",
                details={
                    "worker_identity": item.worker_identity,
                    "endpoint_id": item.endpoint_id,
                    "missing_capabilities": list(item.missing_capabilities),
                },
            )
            for item in selection.evaluations
        )
        check = CheckResult(
            check_name="reproduction-worker-selection",
            status=CheckStatus.FAILED,
            reasons=failures or (
                CheckFailure(
                    code="no-worker-evaluated",
                    message="no authorized Execution Worker was available for evaluation",
                ),
            ),
            started_at=now,
            ended_at=now,
        )
        refused = RefusedRunRecord(
            request=plan.request,
            refused_at=now,
            configuration=ConfigurationVersionReference(
                version=plan.configuration.configuration_version,
                content_hash=plan.configuration_lock_hash,
            ),
            failed_checks=(check,),
            blocked_checks=(),
            valid_experimental_condition=plan.request.valid_condition(),
        )
        return self.results.append(
            RecordType.REFUSED_RUN,
            "refused-run-record-v1",
            refused,
            idempotency_key=f"reproduction-worker-selection:{plan.request.request_id}",
        )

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
        selection: ReproductionWorkerSelection | None = None
        if self.worker_selector is not None:
            if self.available_workers is None:
                raise RuntimeError("worker selector requires an available-worker inventory")
            approvals = plan.configuration.controller.virtualized_timing_hardware_classes
            equivalent_groups = (
                tuple(
                    item.equivalent_worker_identities
                    for item in approvals.value
                    if item.equivalent_worker_identities
                )
                if approvals.status == ApprovalStatus.APPROVED
                else ()
            )
            selection = self.worker_selector.select(
                plan,
                original,
                self.available_workers(),
                provisioner=self.local_provisioner,
                operation_id=str(plan.request.request_id),
                equivalent_worker_groups=equivalent_groups,
            )
            if selection.refused:
                refused = self._append_worker_refusal(plan, selection)
                return ReproductionServiceResult(
                    state="refused",
                    message=(
                        "reproduction refused; no compatible authorized worker; "
                        f"Refused_Run_Record {refused.record_id} was stored"
                    ),
                    record_id=refused.record_id,
                    envelope=refused,
                    worker_selection=selection,
                )
            execute_on_worker = getattr(self.executor, "execute_on_worker", None)
            if execute_on_worker is None:
                raise RuntimeError(
                    "macOS reproduction executor must dispatch through execute_on_worker"
                )
            reproduced = execute_on_worker(plan, selection.selected_worker, selection)
        else:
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
            worker_selection=selection,
        )
