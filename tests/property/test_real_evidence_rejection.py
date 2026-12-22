from __future__ import annotations

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError

from scbench.study.releases import CAPABILITIES, CapabilityResult, FixtureProvenance


@given(
    terminal_status=st.sampled_from(["failed", "timeout", "unsupported"]),
    pinned_binary_capture=st.booleans(),
    capability_evidence=st.booleans(),
)
def test_property_3_synthetic_or_unsuccessful_evidence_cannot_claim_real_capability(
    terminal_status: str,
    pinned_binary_capture: bool,
    capability_evidence: bool,
) -> None:
    """Property 3: Real fixture provenance.

    **Validates: Requirements 4.6, 4.9**
    """

    assume(pinned_binary_capture or capability_evidence)
    with pytest.raises(ValidationError, match="successful Real_Evidence"):
        FixtureProvenance(
            fixture_id="synthetic",
            tool="gnatprove",
            scenario="parser-only",
            command=("fixture-parser",),
            input_hashes={},
            output_hashes={},
            image_manifest_digest="sha256:" + "a" * 64,
            tool_hash="b" * 64,
            solver_closure_hashes={},
            worker_identity="synthetic-fixture",
            worker_execution_id="none",
            execution_plan_hash="c" * 64,
            terminal_status=terminal_status,
            real_evidence=False,
            pinned_binary_capture=pinned_binary_capture,
            capability_evidence=capability_evidence,
            evidence_manifest_hash="d" * 64,
        )


@given(
    tool=st.sampled_from(["gnatprove", "creusot"]),
    capability=st.sampled_from(CAPABILITIES),
    status=st.sampled_from(["pass", "fail", "unsupported"]),
)
def test_property_3_capability_matrix_entry_rejects_synthetic_evidence(
    tool: str, capability: str, status: str
) -> None:
    """**Validates: Requirements 4.8, 4.9**"""

    with pytest.raises(ValidationError, match="Synthetic_Evidence"):
        CapabilityResult(
            tool=tool,
            capability=capability,
            status=status,
            real_evidence=False,
            evidence_refs=("tests/golden/parser-contract",),
            detail="representative parser fixture",
        )
