"""GNATprove manifest contract.

The repository does not contain a proprietary GNATprove distribution or a captured
pinned-image fixture.  Consequently this module describes the pinned-version
contract but deliberately enables no concrete capability.  ``with_capabilities``
may be supplied only from a captured fixture bundle for the exact release-manifest
version.
"""

from __future__ import annotations

from scbench.adapters.gnatprove.common import contract_hash, rule
from scbench.adapters.protocol import (
    AdapterManifest,
    CapabilityReport,
    CommandTemplate,
    ManifestArtifactDefinition,
    ManifestStateLocation,
    ProbeTemplate,
    ProofAffectingSwitchSource,
    SourceFileScope,
    StageDefinition,
)
from scbench.core import Tool

GNATPROVE_ADAPTER_VERSION = "1.0"
GNATPROVE_VERSION_FROM_RELEASE_MANIFEST = "configured-by-release-manifest"
PARSER_CONTRACT_FIXTURE_HASH = contract_hash("gnatprove-parser-contract-fixtures-v1")


def unproven_capabilities() -> CapabilityReport:
    """Return the fail-closed capability state used before real fixture capture."""

    return CapabilityReport(
        controlled_strategy_modes=frozenset(),
        effective_limits=False,
        stage_separation=False,
        tool_native_sweep=False,
        direct_execution_equivalence=False,
        runtime_closure=False,
        name_resolved_specification_extraction=False,
        tool_reported_justifications=False,
        spark_parseability=False,
        tracer_support=False,
        tracer_overhead=False,
        limitations=(
            "parser contract fixtures are representative and are not pinned-binary capability evidence",
            "Controlled alias resolution must be proven against the exact pinned image",
            "child-phase output separation must be proven against the exact pinned image",
            "saved prover inputs must be proven identical to files sent to each Solver",
            ".spark parseability must be proven against the exact pinned image",
            "the pinned Libadalang build must prove name-resolved extraction",
        ),
    )


def build_manifest(
    *,
    tool_version: str = GNATPROVE_VERSION_FROM_RELEASE_MANIFEST,
    capabilities: CapabilityReport | None = None,
    package_hash=None,
    fixture_suite_hash=None,
) -> AdapterManifest:
    """Build a manifest for one release-manifest version.

    Callers that load real capability evidence must pass both the captured
    ``CapabilityReport`` and its fixture-suite hash.  Merely changing the version
    string never turns a capability on.
    """

    report = capabilities or unproven_capabilities()
    return AdapterManifest(
        adapter_id="scbench.gnatprove",
        adapter_version=GNATPROVE_ADAPTER_VERSION,
        tool=Tool.GNATPROVE,
        tool_version=tool_version,
        package_hash=package_hash or contract_hash("scbench.gnatprove:1.0"),
        command_templates=(
            CommandTemplate(
                template_id="controlled-verify",
                argv=(
                    "gnatprove",
                    "-P", "{project_file}",
                    "--mode=prove",
                    "--proof=per_check",
                    "--prover={prover}",
                    "--timeout={timeout_seconds}",
                    "--steps={steps}",
                    "--memlimit={memlimit_mb}",
                    "-j", "{jobs}",
                    "--why3-conf={why3_conf}",
                    "--memcached-server=file:{cache_dir}",
                    "--debug-save-vcs",
                    "--report=statistics",
                ),
                environment={"HOME": "/scbench/empty-home", "XDG_CONFIG_HOME": "/scbench/empty-xdg"},
                working_directory="/scbench/source",
            ),
            CommandTemplate(
                template_id="out-of-box-verify",
                argv=("gnatprove", "-P", "{project_file}"),
                environment={"HOME": "/scbench/empty-home", "XDG_CONFIG_HOME": "/scbench/empty-xdg"},
                working_directory="/scbench/source",
            ),
            CommandTemplate(
                template_id="test-build",
                argv=("gprbuild", "-P", "{test_project}"),
                working_directory="/scbench/source",
            ),
            CommandTemplate(
                template_id="performance-build",
                argv=("gprbuild", "-P", "{project_file}", "-XBUILD={variant}"),
                working_directory="/scbench/source",
            ),
        ),
        probe_templates=(
            ProbeTemplate(
                probe_id="gnatprove-version",
                argv=("gnatprove", "--version"),
                timeout_ms=5_000,
                result_parser=rule("version-output"),
            ),
            ProbeTemplate(
                probe_id="gnat-version",
                argv=("gnat", "--version"),
                timeout_ms=5_000,
                result_parser=rule("version-output"),
            ),
        ),
        artifact_definitions=(
            ManifestArtifactDefinition(logical_kind="tool-log", path_pattern="logs/**/*", media_type="text/plain", producer_stage="gnatprove"),
            ManifestArtifactDefinition(logical_kind="gnatprove.out", path_pattern="**/gnatprove/gnatprove.out", media_type="text/plain", producer_stage="proof"),
            ManifestArtifactDefinition(logical_kind="SARIF", path_pattern="**/gnatprove/*.sarif", media_type="application/sarif+json", producer_stage="proof", required=False),
            ManifestArtifactDefinition(logical_kind="Why3-session", path_pattern="**/gnatprove/**/why3session.xml", media_type="application/xml", producer_stage="proof"),
            ManifestArtifactDefinition(logical_kind="Solver_Input", path_pattern="**/gnatprove/**/*.{smt2,ae,why}", media_type="application/octet-stream", producer_stage="proof"),
            ManifestArtifactDefinition(logical_kind="why3-config", path_pattern="config/why3.conf", media_type="text/plain", producer_stage="harness"),
            ManifestArtifactDefinition(logical_kind="spark", path_pattern="**/*.spark", media_type="application/json", producer_stage="translation", required=False),
        ),
        normal_exit_statuses=frozenset({0}),
        proof_affecting_switch_sources=tuple(
            ProofAffectingSwitchSource(
                switch_name=name,
                source_kind=source_kind,
                location=location,
                precedence=precedence,
            )
            for name in (
                "--level", "--prover", "--proof", "--timeout", "--steps",
                "--memlimit", "-j", "--why3-conf", "--replay", "--force",
                "--mode", "--memcached-server",
            )
            for source_kind, location, precedence in (
                ("project-file", "package Prove Proof_Switches/Switches", 50),
                ("command-line", "argv", 100),
            )
        ),
        state_locations=(
            ManifestStateLocation(location_id="file-memcached-cache", path_template="{cache_dir}", kind="proof-cache", writable_during_run=True),
            ManifestStateLocation(location_id="committed-why3-sessions", path_template="**/why3session.xml", kind="solution-session", writable_during_run=False),
            ManifestStateLocation(location_id="committed-proof-manifests", path_template="**/*.spark", kind="manifest", writable_during_run=False),
            ManifestStateLocation(location_id="explicit-why3-config", path_template="config/why3.conf", kind="source", writable_during_run=False),
        ),
        parser_rule_refs={
            "gnatprove.out": rule("gnatprove-out"),
            "sarif": rule("sarif"),
            "why3-session": rule("why3-session"),
            "solver-input": rule("saved-solver-input"),
            "spark": rule("spark-json"),
            "goal-outcomes": rule("goal-outcome-map"),
            "goal-categories": rule("goal-category-map"),
        },
        source_analysis_rule_definitions={
            "specification": {
                "gnatprove-libadalang-extraction": {
                    "mode": "name-resolved",
                    "selectors": ["Pre", "Post", "Type_Invariant", "Predicate", "Ghost", "Global", "Depends"],
                    "fail_closed_dependencies": True,
                }
            },
            "classification": {
                "gnatprove-libadalang-classification": {
                    "precedence": ["trusted escape hatch", "flow contract", "specification", "proof annotation", "executable code"],
                    "default_class": "executable code",
                }
            },
            "escape_hatches": {
                "gnatprove-escape-hatch-catalog": {
                    "kinds": ["pragma Assume", "pragma Annotate False_Positive", "pragma Annotate Intentional", "SPARK_Mode Off", "uncataloged"],
                }
            },
            "interactive": {
                "gnatprove-interactive-rules": {
                    "unknown_transformations_are_participant_applied": True,
                    "proof_script_extensions": {".v": "Coq", ".why": "Why3"},
                }
            },
            "project_switch_precedence": {
                "gnatprove-project-switch-precedence": {
                    "project_file": 50,
                    "command_line": 100,
                    "home_why3_configuration_allowed": False,
                }
            },
        },
        source_file_scope=SourceFileScope(
            include_patterns=("*.adb", "*.ads", "**/*.adb", "**/*.ads", "*.gpr", "**/*.gpr"),
            exclude_patterns=("obj/**", "gnatprove/**"),
            include_project_and_build_files_for_escape_hatches=True,
        ),
        stage_layout=(
            StageDefinition(
                stage_id="gnatprove",
                command_template_id="controlled-verify",
                reads=("source", "why3-config", "solution-proof-state", "empty-file-cache"),
                writes=("translation-output", "proof-output"),
            ),
        ),
        capabilities=report,
        fixture_suite_hash=fixture_suite_hash or PARSER_CONTRACT_FIXTURE_HASH,
    )


DEFAULT_MANIFEST = build_manifest()
