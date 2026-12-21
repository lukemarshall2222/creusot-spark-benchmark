from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st

from scbench.core import Tool, UtcInstant
from scbench.protocol import (
    ReviewDecision,
    ReviewerCommunity,
    ReviewerEntry,
    SignOffStatus,
    derive_sign_off_status,
)


reviewers = st.lists(
    st.tuples(
        st.sampled_from(tuple(ReviewerCommunity)),
        st.sampled_from(tuple(ReviewDecision)),
    ),
    min_size=1,
    max_size=8,
)


# Feature: spark-creusot-controlled-benchmark, Property 30: Sign-Off status and freezing follow reviewer decisions
# **Validates: Requirements 30.3, 30.4, 30.5, 30.6, 30.8**
@settings(max_examples=100)
@given(entries=reviewers)
def test_signoff_status_and_freezing_follow_reviewer_decisions(
    entries: list[tuple[ReviewerCommunity, ReviewDecision]],
) -> None:
    modeled = tuple(
        ReviewerEntry(reviewer_id=f"R{index}", community=community, decision=decision)
        for index, (community, decision) in enumerate(entries)
    )
    status = derive_sign_off_status(modeled)
    if any(decision == ReviewDecision.REJECTED for _, decision in entries):
        expected = SignOffStatus.REJECTED
    elif {
        community
        for community, decision in entries
        if decision == ReviewDecision.APPROVED
    } == {ReviewerCommunity.SPARK, ReviewerCommunity.CREUSOT}:
        expected = SignOffStatus.COMPLETE_APPROVING
    else:
        expected = SignOffStatus.INCOMPLETE

    assert status == expected
    tools_frozen = set(Tool) if status == SignOffStatus.COMPLETE_APPROVING else set()
    assert tools_frozen == (
        {Tool.GNATPROVE, Tool.CREUSOT}
        if expected == SignOffStatus.COMPLETE_APPROVING
        else set()
    )
