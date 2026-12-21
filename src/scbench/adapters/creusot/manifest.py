"""Fail-closed manifest for the release-manifest-selected Creusot version."""

from __future__ import annotations

from scbench.adapters.creusot.common import contract_hash, rule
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

CREUSOT_ADAPTER_VERSION = "1.0"
CREUSOT_VERSION_FROM_RELEASE_MANIFEST = "configured-by-release-manifest"
PARSER_CONTRACT_FIXTURE_HASH = contract_hash("creusot-representative-parser-contract-v1")


def unproven_capabilities() -> CapabilityReport:
    """Representative fixtures never establish concrete pinned-binary support."""

    return CapabilityReport(
        controlled_strategy_modes=frozenset(),
        effective_limits=False,
        stage_separation=False,
        tool_native_sweep=False,
        direct_execution_equivalence=False,
        runtime_closure=False,
        name_resolved_specification_extraction=False,
        tool_reported_justifications=False,
        tracer_support=False,
        limitations=(
            "representative parser-contract fixtures are not pinned-binary capability evidence",
            "both Controlled strategy modes require exact-image capability fixtures",
            "effective limits and complete root-goal correspondence remain unproven",
            "front-end/proving mount separation remains unproven",
            "compiler-resolved source extraction remains unproven",
            "saved Solver Inputs require launch telemetry or a pinned capture fixture",
        ),
    )


def build_manifest(
    *,
    tool_version: str = CREUSOT_VERSION_FROM_RELEASE_MANIFEST,
    capabilities: CapabilityReport | None = None,
    package_hash=None,
    fixture_suite_hash=None,
) -> AdapterManifest:
    report = capabilities or unproven_capabilities()
    if report.available():
        missing_evidence = report.available() - set(report.fixture_evidence)
        if missing_evidence:
            raise ValueError(f"Creusot capabilities lack fixture evidence: {sorted(item.value for item in missing_evidence)}")
        if fixture_suite_hash is None or fixture_suite_hash == PARSER_CONTRACT_FIXTURE_HASH:
            raise ValueError("passed Creusot capabilities require a real pinned-binary fixture-suite hash")
        if tool_version == CREUSOT_VERSION_FROM_RELEASE_MANIFEST:
            raise ValueError("passed Creusot capabilities require the concrete pinned Tool version")
    return AdapterManifest(
        adapter_id="scbench.creusot",
        adapter_version=CREUSOT_ADAPTER_VERSION,
        tool=Tool.CREUSOT,
        tool_version=tool_version,
        package_hash=package_hash or contract_hash("scbench.creusot:1.0"),
        command_templates=(
            CommandTemplate(
                template_id="cargo-creusot",
                argv=("cargo", "creusot"),
                environment={"CARGO_NET_OFFLINE": "true"},
                working_directory="/scbench/source",
            ),
            CommandTemplate(
                template_id="only-coma",
                argv=("cargo", "creusot", "--only=coma"),
                environment={"CARGO_NET_OFFLINE": "true"},
                working_directory="/scbench/source",
            ),
            CommandTemplate(
                template_id="only-prove",
                argv=("cargo", "creusot", "--only=prove", "--", "-f", "--no-cache", "-j", "{jobs}", "-t", "{time_seconds}"),
                working_directory="/scbench/proof",
            ),
            CommandTemplate(
                template_id="replay",
                argv=("cargo", "creusot", "--replay", "--", "-r", "-j", "{jobs}", "-t", "{time_seconds}"),
                working_directory="/scbench/proof",
            ),
            CommandTemplate(
                template_id="harness-why3",
                argv=("scbench-creusot-why3-driver", "--coma", "/scbench/coma", "--solver", "{solver}", "--limit", "{time_seconds}", "--no-transform"),
                working_directory="/scbench/proof",
            ),
            CommandTemplate(template_id="test-build", argv=("cargo", "test", "--offline", "--no-run"), working_directory="/scbench/source"),
            CommandTemplate(template_id="performance-build", argv=("cargo", "build", "--offline", "--release"), working_directory="/scbench/source"),
        ),
        probe_templates=(
            ProbeTemplate(probe_id="creusot-version", argv=("cargo", "creusot", "--version"), timeout_ms=5_000, result_parser=rule("version-output")),
            ProbeTemplate(probe_id="rustc-version", argv=("rustc", "--version", "--verbose"), timeout_ms=5_000, result_parser=rule("version-output")),
            ProbeTemplate(probe_id="why3find-version", argv=("why3find", "--version"), timeout_ms=5_000, result_parser=rule("version-output")),
        ),
        artifact_definitions=(
            ManifestArtifactDefinition(logical_kind="Coma", path_pattern="**/*.coma", media_type="text/plain", producer_stage="frontend"),
            ManifestArtifactDefinition(logical_kind="proof.json", path_pattern="**/proof.json", media_type="application/json", producer_stage="proof"),
            ManifestArtifactDefinition(logical_kind="Why3-session", path_pattern="**/why3session.xml", media_type="application/xml", producer_stage="proof", required=False),
            ManifestArtifactDefinition(logical_kind="Solver_Input", path_pattern="solver-inputs/**/*", media_type="application/octet-stream", producer_stage="proof"),
            ManifestArtifactDefinition(logical_kind="calibration", path_pattern="config/calibration.json", media_type="application/json", producer_stage="harness"),
            ManifestArtifactDefinition(logical_kind="tool-log", path_pattern="logs/**/*", media_type="text/plain", producer_stage="proof"),
        ),
        normal_exit_statuses=frozenset({0}),
        proof_affecting_switch_sources=tuple(
            ProofAffectingSwitchSource(switch_name=name, source_kind=kind, location=location, precedence=precedence)
            for name in ("--only=coma", "--only=prove", "--replay", "-u", "-f", "-r", "--no-cache", "-j", "-t")
            for kind, location, precedence in (
                ("proof-configuration", "proof.json/Why3find configuration", 50),
                ("command-line", "argv", 100),
            )
        ),
        state_locations=(
            ManifestStateLocation(location_id="why3find-cache", path_template="**/.why3find", kind="proof-cache", writable_during_run=True),
            ManifestStateLocation(location_id="proof-json", path_template="**/proof.json", kind="solution-certificate", writable_during_run=True),
            ManifestStateLocation(location_id="calibration", path_template="config/calibration.json", kind="source", writable_during_run=False),
        ),
        parser_rule_refs={
            "coma": rule("coma-v1"),
            "proof.json": rule("why3find-proof-json-v1"),
            "why3-session": rule("why3-session-v1"),
            "solver-input": rule("solver-input-v1"),
            "goal-outcomes": rule("goal-outcome-map-v1"),
            "goal-categories": rule("goal-category-map-v1"),
        },
        source_analysis_rule_definitions={
            "names": {
                "creusot-release-manifest-names": {
                    "contract_attributes": ["requires", "ensures", "invariant", "variant", "predicate", "logic"],
                    "trusted_attributes": ["trusted"],
                    "external_spec_attributes": ["extern_spec"],
                    "borrow_constructs": ["snapshot", "prophecy", "resolve", "end_borrow"],
                    "configuration_exclusion_attributes": ["cfg", "cfg_attr"],
                    "unsafe_tokens": ["unsafe"],
                }
            },
            "specification": {"creusot-compiler-resolved-v1": {"mode": "name-resolved", "fail_closed_dependencies": True}},
            "classification": {"creusot-line-classification-v1": {"precedence": ["trusted escape hatch", "specification", "proof annotation", "executable code"]}},
            "escape_hatches": {"creusot-escape-hatch-v1": {"kinds": ["trusted-item", "external-specification", "configuration-excluded", "unsafe-code", "uncataloged"]}},
            "interactive": {"creusot-interactive-v1": {"automatic_transformations": [], "proof_script_extensions": {".v": "Coq", ".why": "Why3"}}},
            "borrow_attribution": {"creusot-borrow-v1": {"constructs": ["prophecy", "end-borrow"]}},
        },
        source_file_scope=SourceFileScope(
            include_patterns=("Cargo.toml", "Cargo.lock", "*.rs", "**/*.rs"),
            exclude_patterns=("target/**", ".why3find/**"),
            include_project_and_build_files_for_escape_hatches=True,
        ),
        stage_layout=(
            StageDefinition(stage_id="frontend", command_template_id="only-coma", reads=("source", "vendor", "lockfile"), writes=("coma-output", "frontend-log")),
            StageDefinition(stage_id="proof", command_template_id="only-prove", reads=("coma-output-read-only", "why3-config", "calibration", "solution-proof-state"), writes=("proof-output", "solver-inputs", "why3find-cache")),
        ),
        capabilities=report,
        fixture_suite_hash=fixture_suite_hash or PARSER_CONTRACT_FIXTURE_HASH,
    )


DEFAULT_MANIFEST = build_manifest()
