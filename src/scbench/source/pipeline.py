"""Coordinate pre-start and terminal source-analysis passes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from scbench.adapters.evidence import NormalizedRun
from scbench.adapters.protocol import DiscoveredArtifact, ToolAdapter
from scbench.core import Track
from scbench.source.escape_hatch_crosscheck import crosscheck_tool_reports
from scbench.source.escape_hatches import inventory_escape_hatches
from scbench.source.interactive import analyze_interactive_proof
from scbench.source.lines import classify_source_lines
from scbench.source.models import (
    EscapeHatchDeclaration,
    FrozenSpecificationSnapshot,
    SourceAnalysisRecord,
    SourceRuleSet,
    SpecificationAnalysis,
)
from scbench.source.spec import analyze_specification


def analyze_run_sources(
    adapter: ToolAdapter,
    source_tree: Mapping[str, str],
    rules: SourceRuleSet,
    *,
    normalized_run: NormalizedRun | None,
    track: Track | int,
    raw_artifacts: Sequence[DiscoveredArtifact] = (),
    pilot_capability_run: bool = False,
    frozen: FrozenSpecificationSnapshot | None = None,
    declarations: Sequence[EscapeHatchDeclaration | Mapping[str, Any]] | None = None,
    unreadable_files: Sequence[str] = (),
    pre_start_specification: SpecificationAnalysis | None = None,
) -> SourceAnalysisRecord:
    specification = pre_start_specification or analyze_specification(
        adapter,
        source_tree,
        rules.specification,
        pilot_capability_run=pilot_capability_run,
        frozen=frozen,
    )
    inventory = inventory_escape_hatches(
        adapter,
        source_tree,
        rules.escape_hatches,
        declarations=declarations,
        specification=specification,
        frozen=frozen,
    )
    if unreadable_files:
        inventory = inventory.model_copy(
            update={
                "collection_failed": True,
                "failure_reasons": tuple(
                    dict.fromkeys(
                        (*inventory.failure_reasons, "Escape_Hatch detection could not inspect non-UTF-8 files")
                    )
                ),
                "affected_files": tuple(sorted(set(inventory.affected_files) | set(unreadable_files))),
            }
        )
    reports = (
        normalized_run.tool_reported_trusted_items if normalized_run is not None else None
    )
    inventory = crosscheck_tool_reports(
        inventory,
        reports,
        uncataloged_kind=(
            rules.escape_hatches.uncataloged_kind
            if rules.escape_hatches is not None
            else "uncataloged"
        ),
        specification=specification,
        frozen=frozen,
    )
    lines = classify_source_lines(
        adapter,
        source_tree,
        rules.classification,
        specification=specification,
        frozen=frozen,
        escape_hatches=inventory.detections,
        track=track,
    )
    adapter_evidence_complete = True
    try:
        adapter_interactive = adapter.detect_interactive_proof(
            source_tree, raw_artifacts, rules.interactive
        )
    except Exception:
        adapter_evidence_complete = False
        adapter_transformations = ()
        adapter_scripts = ()
    else:
        adapter_transformations = adapter_interactive.transformations
        adapter_scripts = adapter_interactive.scripts

    if normalized_run is None:
        interactive = analyze_interactive_proof(
            rules.interactive,
            adapter_transformations if adapter_evidence_complete else None,
            adapter_scripts if adapter_evidence_complete else None,
            root_goal_ids=(),
            evidence_complete=False,
        )
    else:
        transformation_values = {
            (item.root_goal_id, item.name, item.applications): item
            for item in (
                *normalized_run.interactive_proof.transformations,
                *adapter_transformations,
            )
        }
        script_values = {
            (item.path, item.language, item.root_goal_ids): item
            for item in (*normalized_run.interactive_proof.scripts, *adapter_scripts)
        }
        interactive = analyze_interactive_proof(
            rules.interactive,
            tuple(transformation_values.values()),
            tuple(script_values.values()),
            root_goal_ids=tuple(goal.goal_id for goal in normalized_run.root_goals),
            evidence_complete=adapter_evidence_complete,
        )
    return SourceAnalysisRecord(
        specification=specification,
        lines=lines,
        escape_hatches=inventory,
        interactive_proof=interactive,
    )
