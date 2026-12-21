"""GNATprove adapter.

The default manifest is intentionally capability-unproven.  Representative
fixtures validate parser contracts only; real capability flags come exclusively
from fixture capture against the exact pinned OCI image.
"""

from scbench.adapters.gnatprove.adapter import GnatproveAdapter, GnatproveAdapterError
from scbench.adapters.gnatprove.manifest import (
    DEFAULT_MANIFEST,
    GNATPROVE_ADAPTER_VERSION,
    GNATPROVE_VERSION_FROM_RELEASE_MANIFEST,
    PARSER_CONTRACT_FIXTURE_HASH,
    build_manifest,
    unproven_capabilities,
)
from scbench.adapters.gnatprove.normalize import GnatproveNormalizationContext, normalize_parsed
from scbench.adapters.gnatprove.parsers import (
    DEFAULT_ATTEMPT_MAP,
    DEFAULT_CATEGORY_MAP,
    DEFAULT_OUTCOME_MAP,
    ParsedGnatproveArtifacts,
    ParserMappings,
    attach_session_and_inputs,
    discover_solver_inputs,
    merge_parsed_artifacts,
    parse_gnatprove_out,
    parse_sarif,
    parse_spark,
    parse_why3_session,
)
from scbench.adapters.gnatprove.solvers import (
    ProverAliasError,
    ProverDefinition,
    configured_aliases_from_why3_conf,
    resolve_prover_definition,
    validate_controlled_alias_target,
)
from scbench.adapters.gnatprove.source import (
    LibadalangUnavailableError,
    SourceAnalysisError,
    detect_escape_hatches,
    inspect_project_switches,
    resolve_switch_precedence,
    scan_construct_spans,
)
from scbench.adapters.gnatprove.stages import StageCapabilityError, plan_stage_layout
from scbench.adapters.gnatprove.sweep import (
    GnatproveExplicitLimits,
    controlled_argv,
    plan_solver_sweep,
    verify_archived_inputs_were_sent,
)

__all__ = [
    "DEFAULT_ATTEMPT_MAP",
    "DEFAULT_CATEGORY_MAP",
    "DEFAULT_MANIFEST",
    "DEFAULT_OUTCOME_MAP",
    "GNATPROVE_ADAPTER_VERSION",
    "GNATPROVE_VERSION_FROM_RELEASE_MANIFEST",
    "GnatproveAdapter",
    "GnatproveAdapterError",
    "GnatproveExplicitLimits",
    "GnatproveNormalizationContext",
    "LibadalangUnavailableError",
    "PARSER_CONTRACT_FIXTURE_HASH",
    "ParsedGnatproveArtifacts",
    "ParserMappings",
    "ProverAliasError",
    "ProverDefinition",
    "SourceAnalysisError",
    "StageCapabilityError",
    "attach_session_and_inputs",
    "build_manifest",
    "configured_aliases_from_why3_conf",
    "controlled_argv",
    "detect_escape_hatches",
    "discover_solver_inputs",
    "inspect_project_switches",
    "merge_parsed_artifacts",
    "normalize_parsed",
    "parse_gnatprove_out",
    "parse_sarif",
    "parse_spark",
    "parse_why3_session",
    "plan_solver_sweep",
    "plan_stage_layout",
    "resolve_prover_definition",
    "resolve_switch_precedence",
    "scan_construct_spans",
    "unproven_capabilities",
    "validate_controlled_alias_target",
    "verify_archived_inputs_were_sent",
]
