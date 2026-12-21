from __future__ import annotations

from types import SimpleNamespace

from hypothesis import given, strategies as st

from scbench.core import ProofCacheState, Unavailable
from scbench.execution.cache import LocationInspection, ProofStateClass, assess_proof_cache


@st.composite
def cache_evidence(draw: st.DrawFn):
    location_count = draw(st.integers(min_value=0, max_value=6))
    inspections = []
    for index in range(location_count):
        inspected = draw(st.booleans())
        has_content = draw(st.booleans()) if inspected else None
        inspections.append(LocationInspection(
            location_id=f"cache-{index}", path=f"/cache/{index}", proof_state_class=ProofStateClass.CACHE,
            inspected=inspected,
            had_content=(Unavailable.with_value(has_content) if inspected else Unavailable.unavailable("inspection-failed")),
            shadowable=True, belongs_to_solution=False,
        ))
    origins = draw(st.lists(st.sampled_from(["cache", "computed", "undetermined"]), max_size=8))
    goals = [SimpleNamespace(goal_id=f"goal-{index}", cache_origin=origin) for index, origin in enumerate(origins)]
    return tuple(inspections), goals


# Feature: spark-creusot-controlled-benchmark, Property 15: Proof Cache state follows evidence precedence
# **Validates: Requirements 11.1, 11.3, 11.4, 11.6**
@given(cache_evidence())
def test_proof_cache_state_follows_evidence_precedence(evidence: tuple[tuple[LocationInspection, ...], list[SimpleNamespace]]) -> None:
    inspections, goals = evidence
    assessment = assess_proof_cache(inspections, goals)
    available = any(item.had_content.state == "value" and item.had_content.value for item in inspections) or any(goal.cache_origin == "cache" for goal in goals)
    unknown = not inspections or any(not item.inspected for item in inspections)
    expected = ProofCacheState.AVAILABLE if available else ProofCacheState.UNKNOWN if unknown else ProofCacheState.NOT_AVAILABLE
    assert assessment.state == expected
    assert {item.root_goal_id for item in assessment.goals} == {goal.goal_id for goal in goals}
