"""Tool-neutral source analysis for specifications, lines, trust, and proof effort."""

from __future__ import annotations

from importlib import import_module
from typing import Any

from scbench.source.models import (
    ClassificationRules,
    DefectiveDeclaration,
    DetectedEscapeHatch,
    EscapeHatchCatalog,
    EscapeHatchDeclaration,
    EscapeHatchInventory,
    FrozenSpecificationSnapshot,
    InteractiveProofReport,
    InteractiveProofRules,
    LineClassificationReport,
    SourceAnalysisRecord,
    SourceRuleSet,
    SpecificationAnalysis,
    SpecificationDiff,
    SpecificationExtractionRules,
)

_LAZY_EXPORTS = {
    "crosscheck_tool_reports": ("scbench.source.escape_hatch_crosscheck", "crosscheck_tool_reports"),
    "inventory_escape_hatches": ("scbench.source.escape_hatches", "inventory_escape_hatches"),
    "analyze_interactive_proof": ("scbench.source.interactive", "analyze_interactive_proof"),
    "classify_source_lines": ("scbench.source.lines", "classify_source_lines"),
    "analyze_run_sources": ("scbench.source.pipeline", "analyze_run_sources"),
    "resolve_source_rule_set": ("scbench.source.rules", "resolve_source_rule_set"),
    "analyze_specification": ("scbench.source.spec", "analyze_specification"),
    "canonical_resolved_tokens": ("scbench.source.spec", "canonical_resolved_tokens"),
    "frozen_snapshot": ("scbench.source.spec", "frozen_snapshot"),
    "SourceTreeSnapshot": ("scbench.source.tree", "SourceTreeSnapshot"),
    "load_git_source_tree": ("scbench.source.tree", "load_git_source_tree"),
}


def __getattr__(name: str) -> Any:
    """Load analysis implementations lazily to keep model imports acyclic."""

    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attribute = target
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


__all__ = [
    "ClassificationRules",
    "DefectiveDeclaration",
    "DetectedEscapeHatch",
    "EscapeHatchCatalog",
    "EscapeHatchDeclaration",
    "EscapeHatchInventory",
    "FrozenSpecificationSnapshot",
    "InteractiveProofReport",
    "InteractiveProofRules",
    "LineClassificationReport",
    "SourceAnalysisRecord",
    "SourceRuleSet",
    "SourceTreeSnapshot",
    "SpecificationAnalysis",
    "SpecificationDiff",
    "SpecificationExtractionRules",
    "analyze_interactive_proof",
    "analyze_run_sources",
    "analyze_specification",
    "canonical_resolved_tokens",
    "classify_source_lines",
    "crosscheck_tool_reports",
    "frozen_snapshot",
    "inventory_escape_hatches",
    "load_git_source_tree",
    "resolve_source_rule_set",
]
