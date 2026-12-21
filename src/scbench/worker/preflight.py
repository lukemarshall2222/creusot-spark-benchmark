"""Worker-side immutable plan and input verification before process launch."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime, timezone

from pydantic import Field

from scbench.config import CONFIGURATION_HASH_DOMAIN
from scbench.core import Hash, StrictModel, UtcInstant, content_hash
from scbench.run import CheckFailure, CheckResult, CheckStatus, RefusedRunRecord
from scbench.run.models import ExecutionPlan
from scbench.store import RecordEnvelope, RecordType, ResultsStore
from scbench.worker.models import PreflightMismatch

ObjectLoader = Callable[[str], bytes | None]


def _now() -> UtcInstant:
    value = datetime.now(timezone.utc)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1_000) * 1_000))


def _raw_sha256(value: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(value).hexdigest())


class WorkerPreflightResult(StrictModel):
    accepted: bool
    mismatches: tuple[PreflightMismatch, ...] = ()
    refused_record: RefusedRunRecord | None = None


class WorkerPreflight:
    """Verify all independently checkable bindings and report every mismatch."""

    def __init__(
        self,
        *,
        object_loader: ObjectLoader,
        results_store: ResultsStore | None = None,
    ) -> None:
        self.object_loader = object_loader
        self.results_store = results_store

    def verify(
        self,
        *,
        plan: ExecutionPlan,
        received_plan_bytes: bytes,
        authenticated_worker_identity: str,
        configuration_lock_bytes: bytes | None,
        observed_image_manifest_digest: Hash,
    ) -> WorkerPreflightResult:
        started = _now()
        mismatches: list[PreflightMismatch] = []
        if authenticated_worker_identity != plan.assigned_worker_identity:
            mismatches.append(PreflightMismatch(
                kind="worker-identity",
                subject="assigned-worker",
                expected=plan.assigned_worker_identity,
                observed=authenticated_worker_identity,
            ))
        observed_plan_hash = Hash.from_hex(
            content_hash("execution-plan-v1", received_plan_bytes)
        )
        if observed_plan_hash != plan.plan_hash or received_plan_bytes != plan.canonical_bytes():
            mismatches.append(PreflightMismatch(
                kind="plan-hash",
                subject="execution-plan",
                expected=str(plan.plan_hash),
                observed=str(observed_plan_hash),
            ))
        if configuration_lock_bytes is None:
            observed_configuration = "absent"
        else:
            observed_configuration = content_hash(
                CONFIGURATION_HASH_DOMAIN, configuration_lock_bytes
            )
        if observed_configuration != str(plan.configuration.content_hash):
            mismatches.append(PreflightMismatch(
                kind="configuration-lock-hash",
                subject=plan.configuration.version,
                expected=str(plan.configuration.content_hash),
                observed=observed_configuration,
            ))
        if observed_image_manifest_digest != plan.image_manifest_digest:
            mismatches.append(PreflightMismatch(
                kind="image-manifest-digest",
                subject=plan.platform,
                expected=str(plan.image_manifest_digest),
                observed=str(observed_image_manifest_digest),
            ))
        for reference in plan.input_objects:
            value = self.object_loader(reference.object_id)
            if value is None:
                mismatches.append(PreflightMismatch(
                    kind="input-object-missing",
                    subject=reference.object_id,
                    expected=str(reference.content_hash),
                    observed="absent",
                ))
                continue
            observed = _raw_sha256(value)
            if observed != reference.content_hash:
                mismatches.append(PreflightMismatch(
                    kind="input-object-hash",
                    subject=reference.object_id,
                    expected=str(reference.content_hash),
                    observed=str(observed),
                ))
        if not mismatches:
            return WorkerPreflightResult(accepted=True)
        refused = self._record_refusal(plan, tuple(mismatches), started)
        return WorkerPreflightResult(
            accepted=False,
            mismatches=tuple(mismatches),
            refused_record=refused,
        )

    def _record_refusal(
        self,
        plan: ExecutionPlan,
        mismatches: tuple[PreflightMismatch, ...],
        started: UtcInstant,
    ) -> RefusedRunRecord | None:
        if plan.request is None or self.results_store is None:
            return None
        ended = _now()
        check = CheckResult(
            check_name="worker-immutable-input-preflight",
            status=CheckStatus.FAILED,
            reasons=tuple(
                CheckFailure(
                    code=f"worker-{item.kind}",
                    message=(
                        f"worker preflight mismatch for {item.subject}: "
                        f"expected {item.expected}, observed {item.observed}"
                    ),
                    details=item.model_dump(mode="json"),
                )
                for item in mismatches
            ),
            started_at=started,
            ended_at=ended,
        )
        record = RefusedRunRecord(
            request=plan.request,
            refused_at=ended,
            configuration=plan.configuration,
            failed_checks=(check,),
            blocked_checks=(),
            valid_experimental_condition=plan.request.valid_condition(),
        )
        request_id = str(plan.request.request_id)
        for envelope in self.results_store.records(RecordType.REFUSED_RUN):
            if str(envelope.decoded_payload().get("request", {}).get("request_id")) == request_id:
                return RefusedRunRecord.model_validate(envelope.decoded_payload())
        self.results_store.append(
            RecordType.REFUSED_RUN,
            "refused-run-record-v1",
            record,
            idempotency_key=f"worker-preflight:{plan.worker_execution_id}",
        )
        return record
