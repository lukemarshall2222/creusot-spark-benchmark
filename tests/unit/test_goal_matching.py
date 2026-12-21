from __future__ import annotations

from decimal import Decimal

import pytest

from scbench.core import GoalCategory, Hash, SourceLocation, VersionedRuleRef
from scbench.matching import (
    GoalDescriptor,
    GoalLineMap,
    GoalMatchingRules,
    GoalMatchingWeights,
    MatchMethod,
    match_goals,
)


def digest(char: str) -> Hash:
    return Hash.from_hex(char * 64)


def rule(*, threshold: str = "0.7", margin: str = "0.1", weights=None):
    return GoalMatchingRules(
        rule=VersionedRuleRef(id="goal-match", version="3", content_hash=digest("a")),
        threshold=Decimal(threshold),
        margin=Decimal(margin),
        weights=weights or GoalMatchingWeights(),
    )


def goal(
    identifier: str,
    *,
    stable: str | None = None,
    anchor: str | None = None,
    enclosing: str | None = "pkg.f",
    category: GoalCategory = GoalCategory.POSTCONDITION,
    fingerprint: str = "b",
    line: int = 10,
) -> GoalDescriptor:
    return GoalDescriptor(
        goal_id=identifier,
        stable_adapter_id=stable,
        specification_anchor=anchor,
        enclosing_item=enclosing,
        category=category,
        root_fingerprint=digest(fingerprint),
        source_location=SourceLocation(repo_path="src/main.adb", line=line),
    )


def test_exact_stable_id_precedes_other_methods() -> None:
    result = match_goals(
        (goal("base", stable="native:1", anchor="clause:1"),),
        (goal("mutant", stable="native:1", anchor="other", fingerprint="c"),),
        rule(),
    )
    assert [(item.base_goal_id, item.candidate_goal_id, item.method) for item in result.pairs] == [
        ("base", "mutant", MatchMethod.STABLE_ID)
    ]


def test_anchor_source_map_and_diff_map_matches() -> None:
    anchored = match_goals(
        (goal("b1", anchor="clause:1"),),
        (goal("m1", anchor="clause:1"),),
        rule(),
    )
    assert anchored.pairs[0].method == MatchMethod.SPECIFICATION_ANCHOR

    mapping = GoalLineMap(
        locations={
            "src/main.adb:10:0": SourceLocation(repo_path="src/main.adb", line=20)
        }
    )
    source_mapped = match_goals(
        (goal("b2"),),
        (goal("m2", line=20),),
        rule(),
        mutation_source_map=mapping,
    )
    assert source_mapped.pairs[0].method == MatchMethod.MUTATION_SOURCE_MAP

    diff_mapped = match_goals(
        (goal("b3"),),
        (goal("m3", line=20),),
        rule(),
        change_diff_map=mapping,
    )
    assert diff_mapped.pairs[0].method == MatchMethod.CHANGE_DIFF_MAP


def test_ambiguous_exact_candidates_stay_unmatched() -> None:
    result = match_goals(
        (goal("base", stable="same"),),
        (goal("one", stable="same"), goal("two", stable="same", line=11)),
        rule(threshold="1", margin="1"),
    )
    assert result.pairs == ()
    assert result.unmatched_base_goal_ids == ("base",)
    assert result.unmatched_candidate_goal_ids == ("one", "two")
    assert "multiple-candidates" in result.ambiguities[0].reason


def test_weighted_threshold_and_margin_boundaries_are_inclusive() -> None:
    weights = GoalMatchingWeights(
        stable_adapter_id=Decimal(0),
        specification_anchor=Decimal(0),
        enclosing_item=Decimal("0.4"),
        category=Decimal("0.3"),
        root_fingerprint=Decimal("0.2"),
        source_location=Decimal("0.1"),
    )
    base = goal("base", enclosing="same", fingerprint="b", line=10)
    best = goal("best", enclosing="same", fingerprint="b", line=99)
    second = goal("second", enclosing="same", fingerprint="c", line=99)
    # best=.9, second=.7, so threshold=.9 and margin=.2 are exact boundaries.
    result = match_goals(
        (base,), (best, second), rule(threshold="0.9", margin="0.2", weights=weights)
    )
    assert result.pairs[0].method == MatchMethod.WEIGHTED
    assert result.pairs[0].score == Decimal("0.9")


@pytest.mark.parametrize(
    ("threshold", "margin", "reason"),
    [("0.91", "0.1", "weighted-below-threshold"), ("0.8", "0.21", "weighted-margin-not-satisfied")],
)
def test_weighted_threshold_and_margin_failures(
    threshold: str, margin: str, reason: str
) -> None:
    weights = GoalMatchingWeights(
        stable_adapter_id=Decimal(0), specification_anchor=Decimal(0),
        enclosing_item=Decimal("0.4"), category=Decimal("0.3"),
        root_fingerprint=Decimal("0.2"), source_location=Decimal("0.1"),
    )
    result = match_goals(
        (goal("base"),),
        (goal("best", line=99), goal("second", fingerprint="c", line=99)),
        rule(threshold=threshold, margin=margin, weights=weights),
    )
    assert result.pairs == ()
    assert result.ambiguities[0].reason == reason
