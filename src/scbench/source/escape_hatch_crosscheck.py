"""Cross-check source catalog detections against Tool-reported trusted items."""

from __future__ import annotations

from collections.abc import Sequence

from scbench.adapters.evidence import ToolReportedTrustedItem
from scbench.core import SourceLocation
from scbench.source.models import (
    DetectedEscapeHatch,
    EscapeHatchInventory,
    FrozenSpecificationSnapshot,
    SpecificationAnalysis,
)


def _location_overlap(left: SourceLocation, right: SourceLocation) -> bool:
    if left.repo_path != right.repo_path:
        return False
    left_end = left.end_line or left.line
    right_end = right.end_line or right.line
    return left.line <= right_end and right.line <= left_end


def _reported_origin(
    location: SourceLocation,
    specification: SpecificationAnalysis | None,
    frozen: FrozenSpecificationSnapshot | None,
) -> str:
    if specification is None or frozen is None:
        return "participant"
    lines = {
        (element.span.repo_path, line)
        for element in specification.elements
        if frozen.element_merkle_map.get(element.identity) == element.merkle_hash
        for line in range(element.span.line, (element.span.end_line or element.span.line) + 1)
    }
    statuses = {
        (location.repo_path, line) in lines
        for line in range(location.line, (location.end_line or location.line) + 1)
    }
    if statuses == {True}:
        return "frozen-specification"
    if statuses == {False, True}:
        return "both"
    return "participant"


def crosscheck_tool_reports(
    inventory: EscapeHatchInventory,
    reports: Sequence[ToolReportedTrustedItem] | None,
    *,
    uncataloged_kind: str = "uncataloged",
    specification: SpecificationAnalysis | None = None,
    frozen: FrozenSpecificationSnapshot | None = None,
) -> EscapeHatchInventory:
    """Add fail-closed uncataloged detections and incomplete-report failures."""

    if reports is None:
        reasons = (*inventory.failure_reasons, "Tool-reported justification evidence is unavailable")
        return inventory.model_copy(
            update={"collection_failed": True, "failure_reasons": tuple(dict.fromkeys(reasons))}
        )
    detections = list(inventory.detections)
    by_id = {detection.candidate_id: detection for detection in detections}
    failures = list(inventory.failure_reasons)
    affected = set(inventory.affected_files)
    for index, report in enumerate(reports):
        mapped = None
        if report.matched_candidate_id is not None:
            mapped = by_id.get(report.matched_candidate_id)
        if mapped is None and report.location is not None:
            mapped = next(
                (
                    detection
                    for detection in detections
                    if any(_location_overlap(report.location, location) for location in detection.locations)
                ),
                None,
            )
        if mapped is not None:
            continue
        if report.aggregate_only or report.location is None:
            failures.append(
                f"aggregate-only Tool report {report.raw_kind!r} cannot be mapped to a source detection"
            )
            if report.location is not None:
                affected.add(report.location.repo_path)
            continue
        candidate_id = f"uncataloged:{report.location.repo_path}:{report.location.line}:{index}"
        detection = DetectedEscapeHatch(
            candidate_id=candidate_id,
            kind=uncataloged_kind,
            locations=(report.location,),
            origin=_reported_origin(report.location, specification, frozen),
            declared=False,
            raw_evidence=(
                {
                    "reported_kind": report.reported_kind,
                    "raw_kind": report.raw_kind,
                    "artifact_refs": [
                        ref.model_dump(mode="json") for ref in report.artifact_refs
                    ],
                },
            ),
        )
        detections.append(detection)
        by_id[candidate_id] = detection
    counts = dict(inventory.counts_by_kind)
    counts.setdefault(uncataloged_kind, 0)
    counts[uncataloged_kind] += sum(
        1
        for detection in detections[len(inventory.detections) :]
        if detection.kind == uncataloged_kind
    )
    return inventory.model_copy(
        update={
            "detections": tuple(detections),
            "counts_by_kind": counts,
            "collection_failed": inventory.collection_failed or bool(failures),
            "failure_reasons": tuple(dict.fromkeys(failures)),
            "affected_files": tuple(sorted(affected)),
        }
    )
