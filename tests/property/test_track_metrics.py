from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.core import (
    ExperimentalCondition,
    GoalCategory,
    GoalOutcome,
    Hash,
    IntegerSemantics,
    LineClass,
    PropertyLevel,
    TaskOutcome,
    Tool,
    UtcInstant,
    VersionedRuleRef,
    content_hash,
)
from scbench.metrics import (
    BorrowAttribution,
    BorrowAttributionRules,
    Track3RunInput,
    derive_track2_metrics,
    derive_track3_results,
    derive_track4_metrics,
)
from scbench.source.models import LineRecord

# Feature: spark-creusot-controlled-benchmark, Property 35: Track-specific formulas preserve partitions and bounds
# **Validates: Requirements 26.1, 26.2, 26.4, 26.5, 26.6, 27.1, 27.4, 27.5, 28.1, 28.2, 28.4, 28.5**


def digest(label: str) -> Hash:
    return Hash.from_hex(content_hash("property-35-v1", label.encode()))


NOW = UtcInstant(datetime(2025, 1, 1, tzinfo=timezone.utc))
GOAL_CATEGORIES = tuple(
    category for category in GoalCategory
    if category not in {GoalCategory.FLOW, GoalCategory.INITIALIZATION}
)
ANNOTATION_CLASSES = (
    LineClass.SPECIFICATION,
    LineClass.FLOW_CONTRACT,
    LineClass.PROOF_ANNOTATION,
)


@given(
    st.lists(
        st.tuples(
            st.sampled_from(GOAL_CATEGORIES),
            st.sampled_from(tuple(GoalOutcome)),
            st.sampled_from(("borrow", "plain", "unknown", "both")),
        ),
        max_size=40,
    ),
    st.lists(
        st.tuples(
            st.sampled_from(tuple(LineClass)),
            st.sampled_from(("borrow", "plain", "unknown", "both")),
            st.sampled_from(("copied", "participant")),
        ),
        max_size=60,
    ),
    st.sampled_from(tuple(PropertyLevel)),
    st.sampled_from(tuple(IntegerSemantics)),
)
def test_track_specific_formulas_preserve_partitions_and_bounds(
    goals_data: list[tuple[GoalCategory, GoalOutcome, str]],
    lines_data: list[tuple[LineClass, str, str]],
    property_level: PropertyLevel,
    semantics: IntegerSemantics,
) -> None:
    goals = tuple(
        {
            "goal_id": f"g{index}",
            "label": label,
            "category": category.value,
            "outcome": outcome.value,
        }
        for index, (category, outcome, label) in enumerate(goals_data)
    )
    lines = tuple(
        LineRecord(
            file=f"src/{label}-{index}.rs",
            line=index + 1,
            final_class=line_class,
            matches=(line_class,),
            ambiguous=False,
            defaulted=False,
            origin=origin,
        )
        for index, (line_class, label, origin) in enumerate(lines_data)
    )
    rules = BorrowAttributionRules(
        rule=VersionedRuleRef(id="borrow", version="1", content_hash=digest("borrow")),
        goal_borrow_patterns=(r"\bborrow\b", r"\bboth\b"),
        goal_non_borrow_patterns=(r"\bplain\b", r"\bboth\b"),
        line_borrow_path_patterns=("*borrow*", "*both*"),
        line_non_borrow_path_patterns=("*plain*", "*both*"),
    )
    track2 = derive_track2_metrics(
        goals, lines, rules=rules, source_record_id=uuid4(), correction_ids=(),
        dimensions={"track": 2}, configuration_version="1",
        configuration_hash=digest("config"), generated_at_utc=NOW,
    ).value
    goal_attributions = [item for item in track2.attributions if item.item_kind == "Proof_Goal"]
    line_attributions = [item for item in track2.attributions if item.item_kind == "Annotation_Line"]
    assert len(goal_attributions) == len(goals)
    assert len(line_attributions) == sum(line.final_class in ANNOTATION_CLASSES for line in lines)
    assert sum(item.result == BorrowAttribution.BORROW_REASONING for item in goal_attributions) == track2.borrow_goal_count.value
    assert sum(item.result == BorrowAttribution.UNATTRIBUTED for item in goal_attributions) == track2.unattributed_goal_count.value
    assert sum(item.result == BorrowAttribution.BORROW_REASONING for item in line_attributions) == track2.borrow_annotation_count.value
    assert sum(item.result == BorrowAttribution.UNATTRIBUTED for item in line_attributions) == track2.unattributed_annotation_count.value

    run = Track3RunInput(
        source_record_id=uuid4(), write_sequence=1, task_id="task", task_version="1",
        tool=Tool.CREUSOT, experimental_condition=ExperimentalCondition.CONTROLLED,
        property_level=property_level, integer_semantics=semantics,
        headline_eligible=True, task_outcome=TaskOutcome.FULLY_VERIFIED,
        root_goals=goals,
    )
    track3 = derive_track3_results(
        (run,), configuration_version="1", configuration_hash=digest("config"),
        generated_at_utc=NOW,
    )
    assert len(track3) == 1
    assert track3[0].dimensions["property_level"] == property_level.value
    assert track3[0].dimensions["integer_semantics"] == semantics.value
    assert sum(track3[0].value.counts_by_category.values()) == len(goals)
    assert sum(track3[0].value.counts_by_outcome.values()) == len(goals)

    track4 = derive_track4_metrics(
        goals, lines,
        aorte_goal_set=frozenset({GoalCategory.RUNTIME_CHECK, GoalCategory.ASSERTION}),
        source_record_id=uuid4(), correction_ids=(), dimensions={"track": 4},
        configuration_version="1", configuration_hash=digest("config"), generated_at_utc=NOW,
    ).value
    for entry in track4.annotation_densities:
        ratio = entry.density_per_1000_executable_lines
        if ratio.denominator == 0:
            assert ratio.value.state == "unavailable"
        else:
            assert ratio.value.value == Decimal(ratio.numerator * 1000) / Decimal(ratio.denominator)
            assert ratio.value.value >= 0
    for entry in (*track4.proved_by_category, track4.proved_for_aorte_set):
        ratio = entry.proved_fraction
        assert sum(entry.outcomes.values()) == entry.total
        if ratio.denominator == 0:
            assert ratio.value.state == "unavailable"
        else:
            assert ratio.value.value == Decimal(ratio.numerator) / Decimal(ratio.denominator)
            assert Decimal(0) <= ratio.value.value <= Decimal(1)
