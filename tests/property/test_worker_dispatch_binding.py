from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.core import Hash
from scbench.run import ExecutionPlan
from scbench.worker import (
    OutputObject,
    WorkerPreflight,
    WorkerStatus,
    create_rooted_manifest,
    verify_evidence_manifest,
)
from tests.worker_helpers import (
    CONFIGURATION_LOCK,
    IMAGE_DIGEST,
    INPUT_BYTES,
    WORKER_IDENTITY,
    plan,
    raw_hash,
    trust_policy,
)


# Feature: spark-creusot-controlled-benchmark, Property 50: Worker dispatch and evidence are cryptographically bound
# **Validates: Requirements 50.3, 50.4, 50.5, 50.6, 50.7, 50.8, 50.9, 50.10**
@given(
    identity_mismatch=st.booleans(),
    plan_mismatch=st.booleans(),
    configuration_mismatch=st.booleans(),
    image_mismatch=st.booleans(),
    input_mismatch=st.booleans(),
    unknown_execution=st.booleans(),
    evidence_plan_mismatch=st.booleans(),
    root_mismatch=st.booleans(),
    output_mismatch=st.booleans(),
)
def test_property_50_worker_dispatch_and_evidence_are_cryptographically_bound(
    identity_mismatch: bool,
    plan_mismatch: bool,
    configuration_mismatch: bool,
    image_mismatch: bool,
    input_mismatch: bool,
    unknown_execution: bool,
    evidence_plan_mismatch: bool,
    root_mismatch: bool,
    output_mismatch: bool,
) -> None:
    execution_plan = plan()
    preflight = WorkerPreflight(
        object_loader=lambda _object_id: b"changed" if input_mismatch else INPUT_BYTES
    )
    preflight_result = preflight.verify(
        plan=execution_plan,
        received_plan_bytes=(
            execution_plan.canonical_bytes() + b" "
            if plan_mismatch
            else execution_plan.canonical_bytes()
        ),
        authenticated_worker_identity=(
            "spiffe://scbench/worker/other" if identity_mismatch else WORKER_IDENTITY
        ),
        configuration_lock_bytes=(
            b"changed configuration" if configuration_mismatch else CONFIGURATION_LOCK
        ),
        observed_image_manifest_digest=(
            raw_hash(b"changed image") if image_mismatch else IMAGE_DIGEST
        ),
    )
    preflight_expected = not any((
        identity_mismatch,
        plan_mismatch,
        configuration_mismatch,
        image_mismatch,
        input_mismatch,
    ))
    assert preflight_result.accepted is preflight_expected

    output = b"worker output"
    output_reference = OutputObject(
        object_id="output",
        role="evidence",
        content_hash=raw_hash(output),
        byte_size=len(output),
    )
    manifest = create_rooted_manifest(
        plan=execution_plan,
        terminal_status=WorkerStatus.SUCCEEDED,
        output_objects=(output_reference,),
    )
    if evidence_plan_mismatch:
        manifest = manifest.model_copy(update={"plan_hash": raw_hash(b"another plan")})
    if root_mismatch:
        manifest = manifest.model_copy(update={"rooted_hash": raw_hash(b"another root")})
    known = {} if unknown_execution else {
        str(execution_plan.worker_execution_id): execution_plan
    }
    evidence_result = verify_evidence_manifest(
        manifest,
        authenticated_worker_identity=(
            "spiffe://scbench/worker/other" if identity_mismatch else WORKER_IDENTITY
        ),
        known_plans=known,
        policy=trust_policy(),
        object_loader={"output": b"changed" if output_mismatch else output}.get,
    )
    evidence_expected = not any((
        identity_mismatch,
        unknown_execution,
        evidence_plan_mismatch,
        root_mismatch,
        output_mismatch,
    ))
    assert evidence_result.accepted is evidence_expected
