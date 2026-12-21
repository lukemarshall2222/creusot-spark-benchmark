"""Creusot adapter public surface."""

from scbench.adapters.creusot.adapter import CreusotAdapter, CreusotAdapterError
from scbench.adapters.creusot.manifest import (
    CREUSOT_ADAPTER_VERSION,
    CREUSOT_VERSION_FROM_RELEASE_MANIFEST,
    DEFAULT_MANIFEST,
    PARSER_CONTRACT_FIXTURE_HASH,
    build_manifest,
    unproven_capabilities,
)
from scbench.adapters.creusot.normalize import CreusotNormalizationContext, normalize_parsed
from scbench.adapters.creusot.parsers import (
    ParsedCalibration,
    ParsedCreusotArtifacts,
    ParserIssue,
    ParserMappings,
    discover_solver_inputs,
    merge_artifacts,
    parse_coma,
    parse_proof_json,
    parse_why3_session,
)
from scbench.adapters.creusot.solvers import (
    SolverConfigurationError,
    Why3SolverDefinition,
    parse_why3_configuration,
    plan_solver_sweep,
    probe_configured_solvers,
    probe_solver,
)
from scbench.adapters.creusot.source import (
    CompilerResolvedAnalysisError,
    RESOLVED_OUTPUT_PATH,
    borrow_attribution,
    classify_lines,
    cross_check_trusted_items,
    detect_escape_hatches,
    detect_interactive_proof,
    extract_specification,
    generate_source_mutation,
    scan_construct_spans,
)
from scbench.adapters.creusot.stages import (
    StageCapabilityError,
    inspect_cargo_build_policy,
    plan_stage_layout,
)
from scbench.adapters.creusot.strategy import (
    ControlledCreusotSettings,
    StrategyCapabilityError,
    Why3findCalibration,
    constrained_why3find_argv,
    harness_driven_why3_argv,
    plan_controlled_strategy,
)

__all__ = [
    "CREUSOT_ADAPTER_VERSION", "CREUSOT_VERSION_FROM_RELEASE_MANIFEST",
    "CompilerResolvedAnalysisError", "ControlledCreusotSettings",
    "CreusotAdapter", "CreusotAdapterError", "CreusotNormalizationContext",
    "DEFAULT_MANIFEST", "PARSER_CONTRACT_FIXTURE_HASH", "ParsedCalibration",
    "ParsedCreusotArtifacts", "ParserIssue", "ParserMappings", "RESOLVED_OUTPUT_PATH",
    "SolverConfigurationError", "StageCapabilityError", "StrategyCapabilityError",
    "Why3SolverDefinition", "Why3findCalibration", "borrow_attribution", "build_manifest",
    "classify_lines", "constrained_why3find_argv", "cross_check_trusted_items",
    "detect_escape_hatches", "detect_interactive_proof", "discover_solver_inputs",
    "extract_specification", "generate_source_mutation", "harness_driven_why3_argv",
    "inspect_cargo_build_policy", "merge_artifacts", "normalize_parsed", "parse_coma",
    "parse_proof_json", "parse_why3_configuration", "parse_why3_session",
    "plan_controlled_strategy", "plan_solver_sweep", "plan_stage_layout",
    "probe_configured_solvers", "probe_solver", "scan_construct_spans",
    "unproven_capabilities",
]
