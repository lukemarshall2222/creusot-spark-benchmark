"""Track 2 Borrow_Reasoning attribution and partition metrics."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field

from scbench.core import Hash, LineClass, StrictModel, Unavailable, UtcInstant, VersionedRuleRef
from scbench.metrics.framework import DerivedMetricRecord
from scbench.source.models import LineRecord

TRACK2_FUNCTION_VERSION = "track2-borrow-attribution-v1"
ANNOTATION_CLASSES = frozenset(
    {LineClass.SPECIFICATION, LineClass.FLOW_CONTRACT, LineClass.PROOF_ANNOTATION}
)


class BorrowAttribution(StrEnum):
    BORROW_REASONING = "Borrow_Reasoning"
    NOT_BORROW_REASONING = "not Borrow_Reasoning"
    UNATTRIBUTED = "unattributed"


class BorrowAttributionRules(StrictModel):
    """Resolved versioned rules from the configuration lock/rule registry."""

    rule: VersionedRuleRef
    goal_borrow_patterns: tuple[str, ...] = ()
    goal_non_borrow_patterns: tuple[str, ...] = ()
    goal_borrow_categories: frozenset[str] = Field(default_factory=frozenset)
    goal_non_borrow_categories: frozenset[str] = Field(default_factory=frozenset)
    line_borrow_path_patterns: tuple[str, ...] = ()
    line_non_borrow_path_patterns: tuple[str, ...] = ()
    line_borrow_classes: frozenset[LineClass] = Field(default_factory=frozenset)
    line_non_borrow_classes: frozenset[LineClass] = Field(default_factory=frozenset)


class BorrowItemAttribution(StrictModel):
    item_kind: str
    item_id: str
    line_class: LineClass | None = None
    result: BorrowAttribution
    matched_borrow_rule: bool
    matched_non_borrow_rule: bool
    reason: str | None = None


class BorrowReasoningCounts(StrictModel):
    rules: VersionedRuleRef | None
    borrow_goal_count: Unavailable[int]
    borrow_annotation_count: Unavailable[int]
    borrow_annotation_by_line_class: dict[LineClass, Unavailable[int]]
    unattributed_goal_count: Unavailable[int]
    unattributed_annotation_count: Unavailable[int]
    attributions: tuple[BorrowItemAttribution, ...]


def _matches(patterns: tuple[str, ...], value: str) -> bool:
    return any(re.search(pattern, value) is not None for pattern in patterns)


def _result(borrow: bool, non_borrow: bool) -> BorrowAttribution:
    if borrow == non_borrow:
        return BorrowAttribution.UNATTRIBUTED
    return (
        BorrowAttribution.BORROW_REASONING
        if borrow
        else BorrowAttribution.NOT_BORROW_REASONING
    )


def _goal_attribution(
    row: Mapping[str, Any], rules: BorrowAttributionRules | None
) -> BorrowItemAttribution:
    identifier = str(row.get("goal_id", ""))
    if rules is None:
        return BorrowItemAttribution(
            item_kind="Proof_Goal",
            item_id=identifier,
            result=BorrowAttribution.UNATTRIBUTED,
            matched_borrow_rule=False,
            matched_non_borrow_rule=False,
            reason="missing-borrow-attribution-rules",
        )
    searchable = " ".join(
        str(row.get(name) or "") for name in ("native_id", "label", "enclosing_item", "source_path")
    )
    category = str(row.get("category") or "")
    borrow = _matches(rules.goal_borrow_patterns, searchable) or category in rules.goal_borrow_categories
    non_borrow = _matches(rules.goal_non_borrow_patterns, searchable) or category in rules.goal_non_borrow_categories
    return BorrowItemAttribution(
        item_kind="Proof_Goal",
        item_id=identifier,
        result=_result(borrow, non_borrow),
        matched_borrow_rule=borrow,
        matched_non_borrow_rule=non_borrow,
        reason="ambiguous-or-unmatched" if borrow == non_borrow else None,
    )


def _line_attribution(
    line: LineRecord, rules: BorrowAttributionRules | None
) -> BorrowItemAttribution:
    identifier = f"{line.file}:{line.line}"
    if rules is None:
        return BorrowItemAttribution(
            item_kind="Annotation_Line",
            item_id=identifier,
            line_class=line.final_class,
            result=BorrowAttribution.UNATTRIBUTED,
            matched_borrow_rule=False,
            matched_non_borrow_rule=False,
            reason="missing-borrow-attribution-rules",
        )
    borrow = line.final_class in rules.line_borrow_classes or any(
        fnmatch.fnmatchcase(line.file, pattern) for pattern in rules.line_borrow_path_patterns
    )
    non_borrow = line.final_class in rules.line_non_borrow_classes or any(
        fnmatch.fnmatchcase(line.file, pattern) for pattern in rules.line_non_borrow_path_patterns
    )
    return BorrowItemAttribution(
        item_kind="Annotation_Line",
        item_id=identifier,
        line_class=line.final_class,
        result=_result(borrow, non_borrow),
        matched_borrow_rule=borrow,
        matched_non_borrow_rule=non_borrow,
        reason="ambiguous-or-unmatched" if borrow == non_borrow else None,
    )


def derive_track2_metrics(
    root_goals: Iterable[Mapping[str, Any]],
    lines: Iterable[LineRecord],
    *,
    rules: BorrowAttributionRules | None,
    source_record_id: UUID,
    correction_ids: tuple[UUID, ...],
    dimensions: dict[str, str | int | bool | None],
    configuration_version: str,
    configuration_hash: Hash,
    generated_at_utc: UtcInstant,
) -> DerivedMetricRecord:
    """Apply exactly one three-way attribution to every goal/annotation line."""

    goals = tuple(_goal_attribution(row, rules) for row in root_goals)
    annotations = tuple(
        _line_attribution(line, rules)
        for line in lines
        if line.final_class in ANNOTATION_CLASSES
    )
    attributions = goals + annotations
    if rules is None:
        missing = Unavailable[int].unavailable("missing-borrow-attribution-rules")
        counts = BorrowReasoningCounts(
            rules=None,
            borrow_goal_count=missing,
            borrow_annotation_count=missing,
            borrow_annotation_by_line_class={line_class: missing for line_class in ANNOTATION_CLASSES},
            unattributed_goal_count=missing,
            unattributed_annotation_count=missing,
            attributions=attributions,
        )
        unavailable_counts = {
            "proof_goals": len(goals),
            "annotation_lines": len(annotations),
        }
    else:
        counts = BorrowReasoningCounts(
            rules=rules.rule,
            borrow_goal_count=Unavailable.with_value(sum(item.result == BorrowAttribution.BORROW_REASONING for item in goals)),
            borrow_annotation_count=Unavailable.with_value(sum(item.result == BorrowAttribution.BORROW_REASONING for item in annotations)),
            borrow_annotation_by_line_class={
                line_class: Unavailable.with_value(
                    sum(
                        item.result == BorrowAttribution.BORROW_REASONING
                        and item.line_class == line_class
                        for item in annotations
                    )
                )
                for line_class in ANNOTATION_CLASSES
            },
            unattributed_goal_count=Unavailable.with_value(sum(item.result == BorrowAttribution.UNATTRIBUTED for item in goals)),
            unattributed_annotation_count=Unavailable.with_value(sum(item.result == BorrowAttribution.UNATTRIBUTED for item in annotations)),
            attributions=attributions,
        )
        unavailable_counts = {
            "proof_goals": sum(item.result == BorrowAttribution.UNATTRIBUTED for item in goals),
            "annotation_lines": sum(item.result == BorrowAttribution.UNATTRIBUTED for item in annotations),
        }
    return DerivedMetricRecord(
        metric_name="track2_borrow_reasoning",
        function_name="derive_track2_metrics",
        function_version=TRACK2_FUNCTION_VERSION,
        dimensions=dimensions,
        value=counts,
        unit="items",
        denominator=len(goals) + len(annotations),
        unavailable_counts=unavailable_counts,
        source_record_ids=(source_record_id,),
        applied_correction_ids=tuple(dict.fromkeys(correction_ids)),
        configuration_version=configuration_version,
        configuration_hash=configuration_hash,
        selection_predicate="Track 2 Run; every root Proof_Goal and Annotation_Line",
        unit_of_observation="Run_Record",
        generated_at_utc=generated_at_utc,
    )
