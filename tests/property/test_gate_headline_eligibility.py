from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.core import ExclusionFlag, ExclusionFlagReason
from scbench.gates import headline_eligible
from scbench.run.models import EligibilitySnapshot
from tests.gate_helpers import NOW, gate_run


# Feature: spark-creusot-controlled-benchmark, Property 31: Exclusion reason codes and Headline Eligibility form a closed policy
# **Validates: Requirements 35.1, 35.2, 35.3, 35.4, 35.6, 35.7, 35.8**
@settings(max_examples=100)
@given(
    reasons=st.lists(
        st.sampled_from(tuple(ExclusionFlagReason)),
        unique=True,
        min_size=0,
        max_size=len(ExclusionFlagReason),
    )
)
def test_exclusion_reasons_and_headline_eligibility_form_closed_policy(
    reasons: list[ExclusionFlagReason],
) -> None:
    flags = tuple(
        ExclusionFlag(
            reason_code=reason,
            gate=f"gate:{reason.value}",
            criterion="Requirement 35.2",
            evidence={"reason": reason.value},
        )
        for reason in reasons
    )
    run = gate_run(exclusion_flags=flags)
    # Deliberately contradict the informational snapshot.
    run = run.model_copy(
        update={
            "eligibility_snapshot_at_finalization": EligibilitySnapshot(
                determined_at=NOW,
                headline_eligible=bool(flags),
                exclusion_reason_codes=(),
            )
        }
    )
    assert headline_eligible(run, NOW) == (not flags)
    assert {flag.reason_code for flag in run.exclusion_flags} == set(reasons)
    assert len(ExclusionFlagReason) == 16
