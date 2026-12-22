from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.study import (
    DISABLED_DIMENSIONS,
    DISABLED_GATES,
    REPORT_FIELDS_REMOVED,
    SUBSTITUTED_GATES,
    TRACK6_METRICS,
    StudyProfileAdapter,
    default_study_profile,
)

SAFE_NAME = st.text(
    alphabet=st.characters(whitelist_categories=("Ll",)),
    min_size=1,
    max_size=12,
).filter(
    lambda value: value not in set(DISABLED_GATES) | set(DISABLED_DIMENSIONS) | set(REPORT_FIELDS_REMOVED) | set(SUBSTITUTED_GATES) | set(SUBSTITUTED_GATES.values())
)


# Feature: execute-spark-creusot-study, Property 2: Study_Profile disables only declared base behavior
# **Validates: Requirements 2.5, 2.6, 2.7, 2.8**
@settings(max_examples=100, deadline=None)
@given(
    extra_gates=st.sets(SAFE_NAME, max_size=12),
    extra_dimensions=st.lists(SAFE_NAME, unique=True, max_size=12),
    retained_fields=st.dictionaries(SAFE_NAME, st.integers(), max_size=12),
)
def test_profile_registry_and_report_difference_is_exact(
    extra_gates: set[str],
    extra_dimensions: list[str],
    retained_fields: dict[str, int],
) -> None:
    base_gates = tuple(sorted({
        "assignment", "training", "sign-off", "frozen-specification",
        "collection", "escape-hatch", "interactive-proof", *extra_gates,
    }))
    selected = default_study_profile(base_gates)
    adapter = StudyProfileAdapter(selected)
    projection = adapter.gate_projection(base_gates)

    expected_removed = set(DISABLED_GATES) | set(SUBSTITUTED_GATES)
    assert set(base_gates) - set(projection.enabled_base_gates) == expected_removed
    assert set(projection.effective_gates) == (
        set(base_gates) - expected_removed
    ) | set(SUBSTITUTED_GATES.values())

    dimensions = tuple((*DISABLED_DIMENSIONS, *extra_dimensions))
    assert adapter.required_dimensions(dimensions) == tuple(
        item for item in extra_dimensions if item not in DISABLED_DIMENSIONS
    )

    disabled_values = {name: index for index, name in enumerate(DISABLED_DIMENSIONS)}
    projected_report = adapter.project_report({**retained_fields, **disabled_values})
    assert projected_report == retained_fields

    maintenance = {
        "broken_goals": 1,
        "new_goals": 2,
        "removed_goals": 3,
        "line_class_additions": {"specification": 1},
        "line_class_deletions": {"executable code": 1},
        "specification_hash_changes": True,
        "repair_elapsed_time": 10,
        "repair_invocation_count": 4,
    }
    assert tuple(adapter.project_track6(maintenance)) == TRACK6_METRICS
