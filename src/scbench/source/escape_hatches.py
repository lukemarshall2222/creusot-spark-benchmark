"""Catalog-driven Escape_Hatch detection, declarations, and origin attribution."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from scbench.adapters.protocol import ToolAdapter
from scbench.core import SourceLocation
from scbench.source.models import (
    DefectiveDeclaration,
    DetectedEscapeHatch,
    EscapeHatchCatalog,
    EscapeHatchDeclaration,
    EscapeHatchInventory,
    FrozenSpecificationSnapshot,
    SpecificationAnalysis,
)


def _lines(location: SourceLocation) -> set[int]:
    return set(range(location.line, (location.end_line or location.line) + 1))


def _overlap(left: SourceLocation, right: SourceLocation, *, exact: bool) -> bool:
    if left.repo_path != right.repo_path:
        return False
    if exact:
        return left.line == right.line and (left.end_line or left.line) == (
            right.end_line or right.line
        )
    return bool(_lines(left) & _lines(right))


def _parse_declarations(
    declarations: Sequence[EscapeHatchDeclaration | Mapping[str, Any]] | None,
    source_tree: Mapping[str, str],
) -> tuple[tuple[EscapeHatchDeclaration, ...], tuple[DefectiveDeclaration, ...]]:
    if declarations is None or not declarations:
        return (), (
            DefectiveDeclaration(
                reasons=("Solution has no Escape_Hatch_Declaration",), raw={}
            ),
        )
    valid: list[EscapeHatchDeclaration] = []
    defective: list[DefectiveDeclaration] = []
    for index, raw_value in enumerate(declarations):
        raw = (
            raw_value.model_dump(mode="json")
            if isinstance(raw_value, EscapeHatchDeclaration)
            else dict(raw_value)
        )
        declaration_id = raw.get("declaration_id") or f"declaration-{index + 1}"
        reasons: list[str] = []
        kind = raw.get("kind")
        justification = raw.get("justification")
        locations_raw = raw.get("locations") or ()
        if not isinstance(kind, str) or not kind.strip():
            reasons.append("kind is absent or empty")
        if not isinstance(justification, str) or not justification.strip():
            reasons.append("justification is absent or empty")
        if not locations_raw:
            reasons.append("location is absent or empty")
        locations: list[SourceLocation] = []
        for location_raw in locations_raw:
            try:
                location = (
                    location_raw
                    if isinstance(location_raw, SourceLocation)
                    else SourceLocation.model_validate(location_raw)
                )
            except (ValidationError, TypeError, ValueError) as error:
                reasons.append(f"location is invalid: {error}")
                continue
            text = source_tree.get(location.repo_path)
            line_count = len(text.splitlines()) if text is not None else 0
            if text is None or (location.end_line or location.line) > line_count:
                reasons.append(
                    f"location {location.repo_path}:{location.line}-"
                    f"{location.end_line or location.line} is not a line range within the Solution"
                )
            else:
                locations.append(location)
        if reasons:
            defective.append(
                DefectiveDeclaration(
                    declaration_id=str(declaration_id),
                    reasons=tuple(dict.fromkeys(reasons)),
                    raw=raw,
                )
            )
            continue
        valid.append(
            EscapeHatchDeclaration(
                declaration_id=str(declaration_id),
                kind=str(kind),
                locations=tuple(locations),
                justification=str(justification),
            )
        )
    return tuple(valid), tuple(defective)


def _copied_lines(
    specification: SpecificationAnalysis | None,
    frozen: FrozenSpecificationSnapshot | None,
) -> set[tuple[str, int]]:
    copied: set[tuple[str, int]] = set()
    if specification is None or frozen is None:
        return copied
    for element in specification.elements:
        if frozen.element_merkle_map.get(element.identity) != element.merkle_hash:
            continue
        copied.update(
            (element.span.repo_path, line)
            for line in range(element.span.line, (element.span.end_line or element.span.line) + 1)
        )
    return copied


def _origin(
    locations: tuple[SourceLocation, ...], copied: set[tuple[str, int]]
) -> str:
    statuses = {
        (location.repo_path, line) in copied
        for location in locations
        for line in range(location.line, (location.end_line or location.line) + 1)
    }
    if statuses == {True}:
        return "frozen-specification"
    if statuses == {False}:
        return "participant"
    if statuses == {False, True}:
        return "both"
    return "unknown"


def inventory_escape_hatches(
    adapter: ToolAdapter,
    source_tree: Mapping[str, str],
    catalog: EscapeHatchCatalog | None,
    *,
    declarations: Sequence[EscapeHatchDeclaration | Mapping[str, Any]] | None = None,
    specification: SpecificationAnalysis | None = None,
    frozen: FrozenSpecificationSnapshot | None = None,
) -> EscapeHatchInventory:
    if catalog is None:
        return EscapeHatchInventory(
            collection_failed=True,
            failure_reasons=("no Escape_Hatch_Catalog for pinned Tool version",),
            affected_files=tuple(sorted(source_tree)),
        )
    valid_declarations, defective = _parse_declarations(declarations, source_tree)
    try:
        candidates = tuple(adapter.detect_escape_hatches(source_tree, catalog))
    except Exception as error:
        return EscapeHatchInventory(
            catalog=catalog.rule,
            counts_by_kind={kind: 0 for kind in catalog.kinds},
            defective_declarations=defective,
            collection_failed=True,
            failure_reasons=(
                f"Escape_Hatch detection failed: {type(error).__name__}: {error}",
            ),
            affected_files=tuple(sorted(source_tree)),
        )

    failures: list[str] = []
    copied = _copied_lines(specification, frozen)
    detections: list[DetectedEscapeHatch] = []
    matched_declarations: set[str] = set()
    exact = catalog.declaration_matching == "same-kind-file-exact"
    for candidate in candidates:
        if candidate.kind not in catalog.kinds:
            failures.append(
                f"adapter reported kind {candidate.kind!r} absent from applied catalog"
            )
            continue
        matching = tuple(
            declaration.declaration_id
            for declaration in valid_declarations
            if declaration.kind == candidate.kind
            and any(
                _overlap(declared, detected, exact=exact)
                for declared in declaration.locations
                for detected in candidate.locations
            )
        )
        matched_declarations.update(matching)
        detections.append(
            DetectedEscapeHatch(
                candidate_id=candidate.candidate_id,
                kind=candidate.kind,
                locations=candidate.locations,
                origin=_origin(candidate.locations, copied),
                declared=bool(matching),
                declaration_ids=matching,
                raw_evidence=tuple(
                    ref.model_dump(mode="json") for ref in candidate.artifact_refs
                ),
            )
        )
    counts = {kind: 0 for kind in catalog.kinds}
    for detection in detections:
        counts[detection.kind] += 1
    unmatched = tuple(
        declaration.declaration_id
        for declaration in valid_declarations
        if declaration.declaration_id not in matched_declarations
    )
    return EscapeHatchInventory(
        catalog=catalog.rule,
        detections=tuple(detections),
        counts_by_kind=counts,
        defective_declarations=defective,
        unmatched_declaration_ids=unmatched,
        collection_failed=bool(failures),
        failure_reasons=tuple(failures),
        affected_files=tuple(sorted(source_tree)) if failures else (),
    )
