"""Evidence Manifest construction and fail-closed Controller verification."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable, Mapping
from typing import Protocol

from pydantic import Field

from scbench.config import EvidenceTrustMode, WorkerTrustPolicy
from scbench.core import Hash, StrictModel, content_hash
from scbench.run.models import ExecutionPlan
from scbench.worker.models import (
    EVIDENCE_MANIFEST_HASH_DOMAIN,
    EVIDENCE_SIGNATURE_DOMAIN,
    EvidenceManifest,
    OutputObject,
    SignatureMetadata,
    WorkerObservationEvidence,
    WorkerStatus,
)


class EvidenceSigner(Protocol):
    algorithm: str
    signing_key_reference: str

    def sign(self, payload: bytes) -> bytes: ...


class EvidenceSignatureVerifier(Protocol):
    def __call__(
        self,
        payload: bytes,
        signature: bytes,
        *,
        algorithm: str,
        signing_key_reference: str,
    ) -> bool: ...


class EvidenceVerificationFailure(StrictModel):
    code: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    expected: str = Field(min_length=1)
    observed: str = Field(min_length=1)
    source_endpoint_id: str | None = None


class EvidenceVerificationResult(StrictModel):
    accepted: bool
    failures: tuple[EvidenceVerificationFailure, ...] = ()
    accepted_object_ids: tuple[str, ...] = ()
    absent_object_ids: tuple[str, ...] = ()


def _manifest_values(
    *,
    plan: ExecutionPlan,
    terminal_status: WorkerStatus,
    output_objects: tuple[OutputObject, ...],
    observations: WorkerObservationEvidence,
) -> dict[str, object]:
    return {
        "worker_identity": plan.assigned_worker_identity,
        "worker_execution_id": plan.worker_execution_id,
        "plan_hash": plan.plan_hash,
        "terminal_status": terminal_status,
        "output_objects": output_objects,
        "observations": observations,
    }


def create_rooted_manifest(
    *,
    plan: ExecutionPlan,
    terminal_status: WorkerStatus,
    output_objects: tuple[OutputObject, ...] = (),
    observations: WorkerObservationEvidence | None = None,
) -> EvidenceManifest:
    values = _manifest_values(
        plan=plan,
        terminal_status=terminal_status,
        output_objects=output_objects,
        observations=observations or WorkerObservationEvidence(),
    )
    provisional = EvidenceManifest.model_construct(**values, signature=None, rooted_hash=None)
    root = Hash.from_hex(
        content_hash(EVIDENCE_MANIFEST_HASH_DOMAIN, provisional.unsigned_bytes())
    )
    return EvidenceManifest(**values, rooted_hash=root)


def create_signed_manifest(
    *,
    plan: ExecutionPlan,
    terminal_status: WorkerStatus,
    signer: EvidenceSigner,
    output_objects: tuple[OutputObject, ...] = (),
    observations: WorkerObservationEvidence | None = None,
) -> EvidenceManifest:
    values = _manifest_values(
        plan=plan,
        terminal_status=terminal_status,
        output_objects=output_objects,
        observations=observations or WorkerObservationEvidence(),
    )
    provisional = EvidenceManifest.model_construct(**values, signature=None, rooted_hash=None)
    signature = signer.sign(EVIDENCE_SIGNATURE_DOMAIN + provisional.unsigned_bytes())
    return EvidenceManifest(
        **values,
        signature=SignatureMetadata(
            algorithm=signer.algorithm,
            signing_key_reference=signer.signing_key_reference,
            signature_base64=base64.b64encode(signature).decode("ascii"),
        ),
    )


def _failure(
    code: str,
    subject: str,
    expected: object,
    observed: object,
    *,
    source_endpoint_id: str | None = None,
) -> EvidenceVerificationFailure:
    return EvidenceVerificationFailure(
        code=code,
        subject=subject,
        expected=str(expected),
        observed=str(observed),
        source_endpoint_id=source_endpoint_id,
    )


def verify_evidence_manifest(
    manifest: EvidenceManifest,
    *,
    authenticated_worker_identity: str,
    known_plans: Mapping[str, ExecutionPlan],
    policy: WorkerTrustPolicy,
    object_loader: Callable[[str], bytes | None],
    signature_verifier: EvidenceSignatureVerifier | None = None,
    source_endpoint_id: str | None = None,
) -> EvidenceVerificationResult:
    """Verify every binding and hash, collecting all independent failures."""

    failures: list[EvidenceVerificationFailure] = []
    execution_id = str(manifest.worker_execution_id)
    plan = known_plans.get(execution_id)
    if plan is None:
        failures.append(_failure("unknown-worker-execution-id", execution_id, "known", "unknown"))
    if authenticated_worker_identity not in policy.authorized_worker_identities:
        failures.append(_failure(
            "unauthorized-worker-identity",
            execution_id,
            sorted(policy.authorized_worker_identities),
            authenticated_worker_identity,
        ))
    if manifest.worker_identity != authenticated_worker_identity:
        failures.append(_failure(
            "manifest-authenticated-identity-mismatch",
            execution_id,
            authenticated_worker_identity,
            manifest.worker_identity,
        ))
    if plan is not None:
        if manifest.worker_identity != plan.assigned_worker_identity:
            failures.append(_failure(
                "unassigned-worker-identity",
                execution_id,
                plan.assigned_worker_identity,
                manifest.worker_identity,
            ))
        if manifest.plan_hash != plan.plan_hash:
            failures.append(_failure(
                "evidence-plan-hash-mismatch",
                execution_id,
                plan.plan_hash,
                manifest.plan_hash,
            ))
    if policy.evidence_trust_mode == EvidenceTrustMode.CONTENT_HASH_ROOT:
        expected_root = Hash.from_hex(
            content_hash(EVIDENCE_MANIFEST_HASH_DOMAIN, manifest.unsigned_bytes())
        )
        if manifest.rooted_hash is None or manifest.rooted_hash != expected_root:
            failures.append(_failure(
                "invalid-evidence-manifest-root",
                execution_id,
                expected_root,
                manifest.rooted_hash or "absent",
            ))
    else:
        if manifest.signature is None or signature_verifier is None:
            failures.append(_failure(
                "missing-evidence-signature-verifier",
                execution_id,
                "valid signature and verifier",
                "absent",
            ))
        else:
            try:
                signature_bytes = base64.b64decode(
                    manifest.signature.signature_base64, validate=True
                )
                verified = signature_verifier(
                    EVIDENCE_SIGNATURE_DOMAIN + manifest.unsigned_bytes(),
                    signature_bytes,
                    algorithm=manifest.signature.algorithm,
                    signing_key_reference=manifest.signature.signing_key_reference,
                )
            except (ValueError, TypeError):
                verified = False
            if not verified:
                failures.append(_failure(
                    "invalid-evidence-signature",
                    execution_id,
                    "verified",
                    "unverified",
                ))
    accepted_objects: list[str] = []
    absent_objects: list[str] = []
    for reference in manifest.output_objects:
        value = object_loader(reference.object_id)
        if value is None:
            absent_objects.append(reference.object_id)
            failures.append(_failure(
                "output-object-missing",
                reference.object_id,
                reference.content_hash,
                "absent",
                source_endpoint_id=source_endpoint_id,
            ))
            continue
        observed = Hash.from_hex(hashlib.sha256(value).hexdigest())
        if observed != reference.content_hash or len(value) != reference.byte_size:
            absent_objects.append(reference.object_id)
            failures.append(_failure(
                "output-object-transport-mismatch",
                reference.object_id,
                f"{reference.content_hash}/{reference.byte_size}",
                f"{observed}/{len(value)}",
                source_endpoint_id=source_endpoint_id,
            ))
            continue
        accepted_objects.append(reference.object_id)
    return EvidenceVerificationResult(
        accepted=not failures,
        failures=tuple(failures),
        accepted_object_ids=tuple(accepted_objects),
        absent_object_ids=tuple(absent_objects),
    )
