"""Name-resolved specification extraction, canonicalization, and hashing."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from scbench.adapters.protocol import ToolAdapter
from scbench.core import Hash, Unavailable, canonical_payload_bytes, content_hash
from scbench.source.models import (
    FrozenSpecificationSnapshot,
    SpecificationAnalysis,
    SpecificationDiff,
    SpecificationElementRecord,
    SpecificationExtractionRules,
)

_TOKEN = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|'
    r"[A-Za-z_][A-Za-z0-9_.-]*|0[xX][0-9A-Fa-f_]+|[0-9][0-9A-Za-z_.]*|"
    r"=>|:=|==|!=|<=|>=|&&|\|\||::|->|[^\s]"
)


def canonical_resolved_tokens(value: str) -> tuple[str, ...]:
    """Drop comments/layout while preserving resolved token and clause order."""

    without_comments: list[str] = []
    index = 0
    quote: str | None = None
    escaped = False
    block_comment = False
    while index < len(value):
        char = value[index]
        pair = value[index : index + 2]
        if block_comment:
            if pair == "*/":
                block_comment = False
                index += 2
            else:
                index += 1
            continue
        if quote is not None:
            without_comments.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {'"', "'"}:
            quote = char
            without_comments.append(char)
            index += 1
            continue
        if pair == "/*":
            block_comment = True
            index += 2
            continue
        if pair in {"//", "--"} or char == "#":
            newline = value.find("\n", index)
            if newline < 0:
                break
            without_comments.append("\n")
            index = newline + 1
            continue
        without_comments.append(char)
        index += 1
    return tuple(_TOKEN.findall("".join(without_comments)))


def _missing(*reasons: str, rules: SpecificationExtractionRules | None = None) -> SpecificationAnalysis:
    return SpecificationAnalysis(
        specification_hash=Unavailable[Hash].unavailable(
            "invalid-specification-extraction", "; ".join(reasons)
        ),
        extraction_rule=rules.rule if rules is not None else None,
        extraction_mode=rules.extraction_mode if rules is not None else None,
        missing_reasons=tuple(reasons),
    )


def _diff(
    current: dict[str, Hash], frozen: FrozenSpecificationSnapshot | None
) -> SpecificationDiff | None:
    if frozen is None:
        return None
    old = frozen.element_merkle_map
    return SpecificationDiff(
        added=tuple(sorted(current.keys() - old.keys())),
        removed=tuple(sorted(old.keys() - current.keys())),
        modified=tuple(sorted(key for key in current.keys() & old.keys() if current[key] != old[key])),
    )


def analyze_specification(
    adapter: ToolAdapter,
    source_tree: str | Path | Mapping[str, str],
    rules: SpecificationExtractionRules | None,
    *,
    pilot_capability_run: bool = False,
    frozen: FrozenSpecificationSnapshot | None = None,
) -> SpecificationAnalysis:
    """Call adapter extraction and independently build the trusted Specification_Hash."""

    if rules is None:
        return _missing("no specification extraction rules for pinned Tool version")
    try:
        extracted = adapter.extract_specification(source_tree, rules)
    except Exception as error:
        return _missing(f"adapter specification extraction failed: {type(error).__name__}: {error}", rules=rules)

    mode = getattr(extracted, "extraction_mode", rules.extraction_mode)
    if mode == "syntax-only" and not pilot_capability_run:
        result = _missing("syntax-only specification extraction is forbidden for scored Runs", rules=rules)
        return result.model_copy(update={"extraction_mode": mode, "refused": True})

    reasons: list[str] = []
    identities = [element.qualified_identity for element in extracted.elements]
    selected = set(identities)
    duplicates = sorted(identity for identity in selected if identities.count(identity) > 1)
    if duplicates:
        reasons.append(f"duplicate resolved element identities: {', '.join(duplicates)}")
    if not identities:
        reasons.append("specification extraction selected no elements")
    if extracted.unresolved_dependencies:
        reasons.append(
            "unresolved specification dependencies: "
            + ", ".join(sorted(extracted.unresolved_dependencies))
        )
    for element in extracted.elements:
        for dependency in element.dependencies:
            if not dependency.resolved:
                reasons.append(
                    f"{element.qualified_identity} has unresolved dependency {dependency.target_identity}"
                )
            elif dependency.target_identity not in selected:
                if dependency.target_identity in rules.declared_dependencies:
                    reasons.append(
                        f"{element.qualified_identity} references declared dependency "
                        f"{dependency.target_identity} that the adapter did not extract"
                    )
                else:
                    reasons.append(
                        f"{element.qualified_identity} references undeclared dependency "
                        f"{dependency.target_identity}"
                    )
    if reasons:
        unique = tuple(dict.fromkeys(reasons))
        result = _missing(*unique, rules=rules)
        return result.model_copy(update={"extraction_mode": mode})

    records: list[SpecificationElementRecord] = []
    for element in sorted(extracted.elements, key=lambda item: item.qualified_identity):
        tokens = canonical_resolved_tokens(element.canonical_resolved_token_tree)
        dependencies = tuple(sorted(dependency.target_identity for dependency in element.dependencies))
        merkle_payload = canonical_payload_bytes(
            {
                "identity": element.qualified_identity,
                "kind": element.element_kind,
                "tokens": tokens,
                "dependencies": dependencies,
            }
        )
        records.append(
            SpecificationElementRecord(
                identity=element.qualified_identity,
                kind=element.element_kind,
                span=element.span,
                canonical_tokens=tokens,
                dependencies=dependencies,
                merkle_hash=Hash.from_hex(content_hash("specification-element-v1", merkle_payload)),
            )
        )
    merkle = {record.identity: record.merkle_hash for record in records}
    canonical_elements = [
        {
            "identity": record.identity,
            "kind": record.kind,
            "tokens": record.canonical_tokens,
            "dependencies": record.dependencies,
        }
        for record in records
    ]
    payload = canonical_payload_bytes(
        {
            "extraction_rule_id": rules.rule.id,
            "extraction_rule_version": rules.rule.version,
            "elements": canonical_elements,
        }
    )
    digest = Hash.from_hex(content_hash("specification-v1", payload))
    return SpecificationAnalysis(
        specification_hash=Unavailable.with_value(digest),
        extraction_rule=rules.rule,
        extraction_mode=mode,
        elements=tuple(records),
        element_merkle_map=merkle,
        diff=_diff(merkle, frozen),
    )


def frozen_snapshot(analysis: SpecificationAnalysis) -> FrozenSpecificationSnapshot:
    if analysis.specification_hash.state != "value" or analysis.specification_hash.value is None:
        raise ValueError("cannot freeze a missing Specification_Hash")
    if analysis.extraction_rule is None:
        raise ValueError("cannot freeze a specification without extraction rules")
    return FrozenSpecificationSnapshot(
        specification_hash=analysis.specification_hash.value,
        extraction_rule=analysis.extraction_rule,
        element_merkle_map=analysis.element_merkle_map,
    )
