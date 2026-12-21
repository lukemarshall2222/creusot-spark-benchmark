"""Tool-neutral source analysis for specifications, lines, trust, and proof effort."""

from scbench.source.escape_hatch_crosscheck import crosscheck_tool_reports
from scbench.source.escape_hatches import inventory_escape_hatches
from scbench.source.interactive import analyze_interactive_proof
from scbench.source.lines import classify_source_lines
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
from scbench.source.pipeline import analyze_run_sources
from scbench.source.rules import resolve_source_rule_set
from scbench.source.spec import analyze_specification, canonical_resolved_tokens, frozen_snapshot
from scbench.source.tree import SourceTreeSnapshot, load_git_source_tree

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
