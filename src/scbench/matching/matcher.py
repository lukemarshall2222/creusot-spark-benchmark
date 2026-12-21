"""Conservative, versioned matching of root proof goals."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from enum import StrEnum

from pydantic import Field, model_validator

from scbench.core import GoalCategory, Hash, SourceLocation, StrictModel, VersionedRuleRef


class MatchMethod(StrEnum):
    STABLE_ID = "stable-adapter-id"
    SPECIFICATION_ANCHOR = "specification-clause-anchor"
    MUTATION_SOURCE_MAP = "mutation-source-map"
    CHANGE_DIFF_MAP = "change-request-diff-map"
    WEIGHTED = "weighted"


class GoalDescriptor(StrictModel):
    """Only stable pre-transformation facts may participate in matching."""

    goal_id: str = Field(min_length=1)
    stable_adapter_id: str | None = None
    specification_anchor: str | None = None
    enclosing_item: str | None = None
    category: GoalCategory
    root_fingerprint: Hash
    source_location: SourceLocation | None = None


class GoalLineMap(StrictModel):
    """A deterministic old-to-new source location map emitted by a mutation/diff."""

    locations: dict[str, SourceLocation] = Field(default_factory=dict)

    @staticmethod
    def key(location: SourceLocation) -> str:
        return f"{location.repo_path}:{location.line}:{location.column or 0}"

    def mapped(self, location: SourceLocation | None) -> SourceLocation | None:
        if location is None:
            return None
        return self.locations.get(self.key(location))


class GoalMatchingWeights(StrictModel):
    stable_adapter_id: Decimal = Field(default=Decimal("1"), ge=0)
    specification_anchor: Decimal = Field(default=Decimal("0.35"), ge=0)
    enclosing_item: Decimal = Field(default=Decimal("0.2"), ge=0)
    category: Decimal = Field(default=Decimal("0.15"), ge=0)
    root_fingerprint: Decimal = Field(default=Decimal("0.3"), ge=0)
    source_location: Decimal = Field(default=Decimal("0.1"), ge=0)

    @property
    def total(self) -> Decimal:
        return sum(
            (
                self.stable_adapter_id,
                self.specification_anchor,
                self.enclosing_item,
                self.category,
                self.root_fingerprint,
                self.source_location,
            ),
            Decimal(0),
        )


class GoalMatchingRules(StrictModel):
    rule: VersionedRuleRef
    threshold: Decimal = Field(ge=0, le=1)
    margin: Decimal = Field(ge=0, le=1)
    weights: GoalMatchingWeights = Field(default_factory=GoalMatchingWeights)

    @model_validator(mode="after")
    def positive_weight(self) -> "GoalMatchingRules":
        if self.weights.total <= 0:
            raise ValueError("goal-matching weights must have a positive total")
        return self


class GoalMatch(StrictModel):
    base_goal_id: str
    candidate_goal_id: str
    method: MatchMethod
    score: Decimal = Field(ge=0, le=1)


class GoalAmbiguity(StrictModel):
    base_goal_id: str
    reason: str
    candidate_goal_ids: tuple[str, ...] = ()


class GoalMatchSet(StrictModel):
    rule: VersionedRuleRef
    pairs: tuple[GoalMatch, ...]
    unmatched_base_goal_ids: tuple[str, ...]
    unmatched_candidate_goal_ids: tuple[str, ...]
    ambiguities: tuple[GoalAmbiguity, ...]

    def candidate_for(self, base_goal_id: str) -> str | None:
        match = next((item for item in self.pairs if item.base_goal_id == base_goal_id), None)
        return match.candidate_goal_id if match is not None else None


def _same_location(left: SourceLocation | None, right: SourceLocation | None) -> bool:
    return left is not None and right is not None and left == right


def _anchored(left: GoalDescriptor, right: GoalDescriptor) -> bool:
    return (
        left.specification_anchor is not None
        and left.specification_anchor == right.specification_anchor
        and left.enclosing_item is not None
        and left.enclosing_item == right.enclosing_item
        and left.category == right.category
        and left.root_fingerprint == right.root_fingerprint
    )


def _mapped(
    left: GoalDescriptor,
    right: GoalDescriptor,
    line_map: GoalLineMap | None,
    *,
    require_enclosing: bool,
) -> bool:
    mapped = None if line_map is None else line_map.mapped(left.source_location)
    return (
        mapped is not None
        and mapped == right.source_location
        and left.category == right.category
        and left.root_fingerprint == right.root_fingerprint
        and (not require_enclosing or left.enclosing_item == right.enclosing_item)
    )


def _weighted_score(
    left: GoalDescriptor,
    right: GoalDescriptor,
    rules: GoalMatchingRules,
) -> Decimal:
    weights = rules.weights
    score = Decimal(0)
    if left.stable_adapter_id is not None and left.stable_adapter_id == right.stable_adapter_id:
        score += weights.stable_adapter_id
    if left.specification_anchor is not None and left.specification_anchor == right.specification_anchor:
        score += weights.specification_anchor
    if left.enclosing_item is not None and left.enclosing_item == right.enclosing_item:
        score += weights.enclosing_item
    if left.category == right.category:
        score += weights.category
    if left.root_fingerprint == right.root_fingerprint:
        score += weights.root_fingerprint
    if _same_location(left.source_location, right.source_location):
        score += weights.source_location
    return score / weights.total


def match_goals(
    base_goals: Iterable[GoalDescriptor],
    candidate_goals: Iterable[GoalDescriptor],
    rules: GoalMatchingRules,
    *,
    mutation_source_map: GoalLineMap | None = None,
    change_diff_map: GoalLineMap | None = None,
) -> GoalMatchSet:
    """Match one-to-one, leaving every duplicate or weak candidate unmatched."""

    base_values = tuple(base_goals)
    candidate_values = tuple(candidate_goals)
    base = {goal.goal_id: goal for goal in base_values}
    candidates = {goal.goal_id: goal for goal in candidate_values}
    if len(base) != len(base_values) or len(candidates) != len(candidate_values):
        raise ValueError("goal IDs must be unique on each side")
    remaining_base = set(base)
    remaining_candidates = set(candidates)
    matches: list[GoalMatch] = []
    ambiguities: dict[str, GoalAmbiguity] = {}

    def exact_stage(method: MatchMethod, predicate: object) -> None:
        proposals: dict[str, tuple[str, ...]] = {}
        for base_id in sorted(remaining_base):
            if base_id in ambiguities:
                continue
            selected = tuple(
                candidate_id
                for candidate_id in sorted(remaining_candidates)
                if predicate(base[base_id], candidates[candidate_id])  # type: ignore[operator]
            )
            if selected:
                proposals[base_id] = selected
        reverse: dict[str, list[str]] = {}
        for base_id, selected in proposals.items():
            for candidate_id in selected:
                reverse.setdefault(candidate_id, []).append(base_id)
        for base_id, selected in proposals.items():
            if len(selected) == 1 and len(reverse[selected[0]]) == 1:
                candidate_id = selected[0]
                matches.append(
                    GoalMatch(
                        base_goal_id=base_id,
                        candidate_goal_id=candidate_id,
                        method=method,
                        score=Decimal(1),
                    )
                )
                remaining_base.remove(base_id)
                remaining_candidates.remove(candidate_id)
                ambiguities.pop(base_id, None)
            else:
                reason = "multiple-candidates" if len(selected) > 1 else "candidate-claimed-by-multiple-base-goals"
                ambiguities[base_id] = GoalAmbiguity(
                    base_goal_id=base_id,
                    reason=f"{method.value}:{reason}",
                    candidate_goal_ids=selected,
                )

    exact_stage(
        MatchMethod.STABLE_ID,
        lambda left, right: left.stable_adapter_id is not None
        and left.stable_adapter_id == right.stable_adapter_id,
    )
    exact_stage(MatchMethod.SPECIFICATION_ANCHOR, _anchored)
    if mutation_source_map is not None:
        exact_stage(
            MatchMethod.MUTATION_SOURCE_MAP,
            lambda left, right: _mapped(
                left, right, mutation_source_map, require_enclosing=False
            ),
        )
    if change_diff_map is not None:
        exact_stage(
            MatchMethod.CHANGE_DIFF_MAP,
            lambda left, right: _mapped(
                left, right, change_diff_map, require_enclosing=True
            ),
        )

    weighted: dict[str, list[tuple[Decimal, str]]] = {}
    for base_id in sorted(remaining_base):
        if base_id in ambiguities:
            continue
        values = sorted(
            (
                (_weighted_score(base[base_id], candidates[candidate_id], rules), candidate_id)
                for candidate_id in remaining_candidates
            ),
            key=lambda item: (-item[0], item[1]),
        )
        weighted[base_id] = values
    proposals: dict[str, tuple[Decimal, str]] = {}
    for base_id, values in weighted.items():
        if not values:
            ambiguities.setdefault(base_id, GoalAmbiguity(base_goal_id=base_id, reason="no-candidate"))
            continue
        best_score, best_id = values[0]
        second_score = values[1][0] if len(values) > 1 else Decimal(0)
        if best_score < rules.threshold:
            ambiguities[base_id] = GoalAmbiguity(
                base_goal_id=base_id,
                reason="weighted-below-threshold",
                candidate_goal_ids=(best_id,),
            )
        elif len(values) > 1 and best_score == second_score:
            tied = tuple(candidate_id for score, candidate_id in values if score == best_score)
            ambiguities[base_id] = GoalAmbiguity(
                base_goal_id=base_id, reason="weighted-best-not-unique", candidate_goal_ids=tied
            )
        elif best_score - second_score < rules.margin:
            ambiguities[base_id] = GoalAmbiguity(
                base_goal_id=base_id,
                reason="weighted-margin-not-satisfied",
                candidate_goal_ids=tuple(item[1] for item in values[:2]),
            )
        else:
            proposals[base_id] = (best_score, best_id)
    claimed: dict[str, list[str]] = {}
    for base_id, (_score, candidate_id) in proposals.items():
        claimed.setdefault(candidate_id, []).append(base_id)
    for base_id, (score, candidate_id) in proposals.items():
        if len(claimed[candidate_id]) != 1:
            ambiguities[base_id] = GoalAmbiguity(
                base_goal_id=base_id,
                reason="weighted-candidate-claimed-by-multiple-base-goals",
                candidate_goal_ids=(candidate_id,),
            )
            continue
        matches.append(
            GoalMatch(
                base_goal_id=base_id,
                candidate_goal_id=candidate_id,
                method=MatchMethod.WEIGHTED,
                score=score,
            )
        )
        remaining_base.remove(base_id)
        remaining_candidates.remove(candidate_id)
        ambiguities.pop(base_id, None)

    return GoalMatchSet(
        rule=rules.rule,
        pairs=tuple(sorted(matches, key=lambda item: item.base_goal_id)),
        unmatched_base_goal_ids=tuple(sorted(remaining_base)),
        unmatched_candidate_goal_ids=tuple(sorted(remaining_candidates)),
        ambiguities=tuple(ambiguities[key] for key in sorted(remaining_base) if key in ambiguities),
    )
