"""Complete fake ToolAdapter used by unit and integration tests."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scbench.adapters.evidence import (
    EscapeHatchCandidate,
    NormalizedRun,
    ProofAssistantScript,
    ResolvedSolver,
    RuntimeClosure,
    TransformationEvidence,
)
from scbench.adapters.fake.common import fake_hash, fake_rule, provenance
from scbench.adapters.fake.probes import (
    FakeProbeConfiguration,
    probe_environment,
    probe_solver,
    resolve_runtime_closure,
)
from scbench.adapters.fake.scenarios import discover_artifacts, normalize_artifacts
from scbench.adapters.fake.strategies import (
    ConstrainedWhy3findFakeMode,
    HarnessDrivenWhy3FakeMode,
)
from scbench.adapters.fake.toy import (
    classify_lines,
    detect_escape_hatches,
    extract_specification,
    load_source_tree,
    mutate_source,
)
from scbench.adapters.protocol import (
    AdapterManifest,
    Capability,
    CapabilityReport,
    CommandTemplate,
    ControlledStrategyModeKind,
    ControlledStrategyPlan,
    DiscoveredArtifact,
    EnvironmentProbe,
    InteractiveProofInventory,
    LineClassificationResult,
    ManifestArtifactDefinition,
    ManifestStateLocation,
    MutatedSource,
    ProbeTemplate,
    ProcessPlan,
    ProcessStagePlan,
    ProofAffectingSwitchSource,
    ProofCachePlan,
    SolutionInspection,
    SourceFileScope,
    StageDefinition,
)
from scbench.core import ExperimentalCondition, MutationKind, Tool

FAKE_TOOL_VERSION = "1.0"
FAKE_ADAPTER_VERSION = "1.0"
FAKE_FIXTURE_SUITE_HASH = fake_hash("fake-adapter-fixture-suite-v1")


def fake_capability_report() -> CapabilityReport:
    fixture_evidence = {
        capability: fake_hash(f"fake-capability:{capability.value}:v1") for capability in Capability
    }
    return CapabilityReport(
        controlled_strategy_modes=frozenset(
            {
                ControlledStrategyModeKind.CONSTRAINED_WHY3FIND,
                ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3,
            }
        ),
        effective_limits=True,
        stage_separation=True,
        tool_native_sweep=True,
        direct_execution_equivalence=True,
        runtime_closure=True,
        name_resolved_specification_extraction=True,
        tool_reported_justifications=True,
        spark_parseability=True,
        tracer_support=True,
        tracer_overhead=True,
        solver_launch_forms={"fake-solver": "native"},
        solver_runtime_identities={
            "fake-solver": {
                "executable_hash": fake_hash("fake-solver-executable:4.2-fake"),
                "closure_hash": fake_hash("fake-solver-closure:4.2-fake"),
                "launch_form": "native",
            }
        },
        tracer_overhead_ns=1,
        tracer_overhead_resolution_ns=1,
        tracer_overhead_source="system-measured",
        tracer_overhead_clock_type="wall-clock",
        fixture_evidence=fixture_evidence,
    )


def build_fake_manifest(
    tool: Tool = Tool.CREUSOT,
    adapter_id: str = "scbench.fake",
) -> AdapterManifest:
    parser_rules = {
        name: fake_rule(name)
        for name in (
            "fake-results-parser",
            "fake-goal-status-map",
            "fake-goal-category-map",
            "fake-toy-source-parser",
            "fake-specification-extractor",
            "fake-toy-classification",
            "fake-toy-escape-hatch-catalog",
            "fake-interactive-proof-rules",
        )
    }
    return AdapterManifest(
        adapter_id=adapter_id,
        adapter_version=FAKE_ADAPTER_VERSION,
        tool=tool,
        tool_version=FAKE_TOOL_VERSION,
        package_hash=fake_hash("scbench.fake:1.0"),
        command_templates=(
            CommandTemplate(template_id="translate", argv=("fake-tool", "--only=coma")),
            CommandTemplate(template_id="prove", argv=("fake-tool", "--only=prove")),
            CommandTemplate(template_id="test", argv=("fake-tool", "--test")),
            CommandTemplate(template_id="performance", argv=("fake-tool", "--performance")),
        ),
        probe_templates=(
            ProbeTemplate(
                probe_id="tool-version",
                argv=("fake-tool", "--version"),
                timeout_ms=1000,
                result_parser=fake_rule("fake-version-parser"),
            ),
            ProbeTemplate(
                probe_id="solver-version",
                argv=("fake-solver", "--version"),
                timeout_ms=1000,
                result_parser=fake_rule("fake-solver-version-parser"),
            ),
        ),
        artifact_definitions=(
            ManifestArtifactDefinition(
                logical_kind="fake-results",
                path_pattern="results.json",
                media_type="application/json",
                producer_stage="prove",
            ),
            ManifestArtifactDefinition(
                logical_kind="Solver_Input",
                path_pattern="*.smt2",
                media_type="application/smtlib2",
                producer_stage="prove",
            ),
            ManifestArtifactDefinition(
                logical_kind="tool-log",
                path_pattern="*.log",
                media_type="text/plain",
                producer_stage="prove",
            ),
        ),
        normal_exit_statuses=frozenset({0}),
        proof_affecting_switch_sources=(
            ProofAffectingSwitchSource(
                switch_name="strategy",
                source_kind="command-line",
                location="argv",
                precedence=100,
            ),
            ProofAffectingSwitchSource(
                switch_name="strategy",
                source_kind="proof-configuration",
                location=".fake-proof.toml",
                precedence=10,
            ),
        ),
        state_locations=(
            ManifestStateLocation(
                location_id="fake-cache",
                path_template=".fake-cache",
                kind="proof-cache",
                writable_during_run=True,
            ),
            ManifestStateLocation(
                location_id="fake-proof-state",
                path_template="proof.fake.json",
                kind="solution-certificate",
                writable_during_run=False,
            ),
        ),
        parser_rule_refs=parser_rules,
        source_analysis_rule_definitions={
            "specification": {
                "fake-specification-extractor": {
                    "declared_dependencies": [],
                    "extraction_mode": "name-resolved",
                }
            },
            "classification": {
                "fake-toy-classification": {
                    "precedence": [
                        "trusted escape hatch",
                        "flow contract",
                        "specification",
                        "proof annotation",
                        "executable code",
                    ],
                    "default_class": "executable code",
                    "include_patterns": ["*.toy", "**/*.toy"],
                    "exclude_patterns": ["vendor/**"],
                    "line_comment_markers": ["#", "//", "--"],
                    "block_comment_markers": [["/*", "*/"]],
                }
            },
            "escape_hatches": {
                "fake-toy-escape-hatch-catalog": {
                    "kinds": ["trusted-region", "external-specification", "uncataloged"],
                    "declaration_matching": "same-kind-file-overlap",
                    "uncataloged_kind": "uncataloged",
                }
            },
            "interactive": {
                "fake-interactive-proof-rules": {
                    "automatic_transformations": ["simplify"],
                    "participant_transformations": ["split"],
                    "script_languages": {".v": "Coq", ".why": "Why3"},
                }
            },
        },
        source_file_scope=SourceFileScope(
            include_patterns=("**/*.toy", "*.toy"),
            exclude_patterns=("vendor/**",),
        ),
        stage_layout=(
            StageDefinition(
                stage_id="translate",
                command_template_id="translate",
                reads=("source",),
                writes=("translation",),
            ),
            StageDefinition(
                stage_id="prove",
                command_template_id="prove",
                reads=("translation",),
                writes=("proof",),
            ),
        ),
        capabilities=fake_capability_report(),
        fixture_suite_hash=FAKE_FIXTURE_SUITE_HASH,
    )


class FakeToolAdapter:
    manifest = build_fake_manifest()

    def __init__(
        self,
        probes: FakeProbeConfiguration = FakeProbeConfiguration(),
        *,
        tool: Tool = Tool.CREUSOT,
        adapter_id: str = "scbench.fake",
    ) -> None:
        self.probes = probes
        self.manifest = build_fake_manifest(tool=tool, adapter_id=adapter_id)
        self.controlled_strategy_modes = (
            ConstrainedWhy3findFakeMode().registration(
                adapter_id=adapter_id, adapter_version=FAKE_ADAPTER_VERSION
            ),
            HarnessDrivenWhy3FakeMode().registration(
                adapter_id=adapter_id, adapter_version=FAKE_ADAPTER_VERSION
            ),
        )

    def capabilities(self, environment: Mapping[str, object]) -> CapabilityReport:
        del environment
        return self.manifest.capabilities

    def resolve_settings(
        self, task: object, condition: ExperimentalCondition, config: object
    ) -> object:
        del task, config
        return {"condition": condition.value, "solver": "fake-solver", "limit_ms": 1000}

    def inspect_solution(self, commit: str | Path) -> SolutionInspection:
        path = Path(commit)
        if path.exists():
            files = tuple(load_source_tree(path))
            commit_name = str(path)
        else:
            files = ()
            commit_name = str(commit)
        return SolutionInspection(
            commit=commit_name,
            source_files=files,
        )

    def probe_environment(self, image: str) -> EnvironmentProbe:
        return probe_environment(image, self.probes)

    def probe_solvers(self, image: str, settings: object) -> Sequence[ResolvedSolver]:
        del settings
        return (probe_solver(image, self.probes),)

    def resolve_runtime_closure(self, image: str, executable: str) -> RuntimeClosure:
        return resolve_runtime_closure(image, executable)

    def plan_controlled_strategy(self, task: object, settings: object) -> ControlledStrategyPlan:
        del task
        mode_value = _setting(settings, "mode", ControlledStrategyModeKind.CONSTRAINED_WHY3FIND)
        mode = ControlledStrategyModeKind(mode_value)
        limit = int(_setting(settings, "limit_ms", 1000))
        if mode == ControlledStrategyModeKind.CONSTRAINED_WHY3FIND:
            return ConstrainedWhy3findFakeMode().plan(limit)
        return HarnessDrivenWhy3FakeMode().plan(limit)

    def plan_verification(self, run_request: object, assigned_settings: object) -> ProcessPlan:
        del run_request
        return self.plan_controlled_strategy(None, assigned_settings)

    def plan_solver_sweep(
        self, run_request: object, assigned_settings: object
    ) -> Sequence[ProcessPlan]:
        del run_request
        prover_settings = getattr(assigned_settings, "prover_settings", assigned_settings)
        solvers = _setting(prover_settings, "solvers", ("fake-solver",))
        time_setting = _setting(prover_settings, "per_goal_time_limit", None)
        if time_setting is not None and getattr(time_setting, "state", None) == "value":
            limit = int(time_setting.value.duration.root)
        else:
            limit = int(_setting(assigned_settings, "limit_ms", 1000))
        return tuple(
            ProcessPlan(
                plan_id=f"fake-sweep-{solver}",
                stages=(
                    ProcessStagePlan(
                        stage_id="prove",
                        argv=("fake-tool", "--only=prove", f"--solver={solver}", f"--limit-ms={limit}"),
                        read_only_inputs=("translation",),
                        writable_outputs=(f"proof-{solver}",),
                    ),
                ),
                expected_artifact_kinds=("fake-results", "Solver_Input"),
            )
            for solver in solvers
        )

    def plan_tests(self, task: object, solution: object) -> ProcessPlan:
        del task, solution
        return _single_stage_plan("fake-tests", "test", ("fake-tool", "--test"))

    def plan_performance(self, task: object, variant: object) -> ProcessPlan:
        del task
        return _single_stage_plan(
            "fake-performance", "performance", ("fake-tool", "--performance", str(variant))
        )

    def discover_artifacts(self, staging_root: str | Path) -> Sequence[DiscoveredArtifact]:
        return discover_artifacts(staging_root)

    def normalize(self, raw_artifacts: Sequence[DiscoveredArtifact], mappings: object) -> NormalizedRun:
        del mappings
        return normalize_artifacts(tuple(raw_artifacts))

    def extract_specification(self, source_tree: str | Path | Mapping[str, str], extraction_rules: object):
        declared = getattr(extraction_rules, "declared_dependencies", frozenset())
        mode = getattr(extraction_rules, "extraction_mode", "name-resolved")
        return extract_specification(
            source_tree,
            declared_dependencies=frozenset(declared),
            extraction_mode=str(mode),
        )

    def classify_lines(
        self, source_tree: str | Path | Mapping[str, str], classification_rules: object
    ) -> LineClassificationResult:
        del classification_rules
        return classify_lines(source_tree)

    def detect_escape_hatches(
        self, source_tree: str | Path | Mapping[str, str], catalog: object
    ) -> Sequence[EscapeHatchCandidate]:
        del catalog
        return detect_escape_hatches(source_tree)

    def detect_interactive_proof(
        self,
        source_tree: str | Path | Mapping[str, str],
        raw_artifacts: Sequence[DiscoveredArtifact],
        rules: object,
    ) -> InteractiveProofInventory:
        del raw_artifacts, rules
        transformations: list[TransformationEvidence] = []
        scripts: list[ProofAssistantScript] = []
        files = load_source_tree(source_tree)
        for path, text in files.items():
            for line in text.splitlines():
                if line.startswith("transformation "):
                    parts = line.split()
                    if len(parts) >= 3:
                        transformations.append(
                            TransformationEvidence(
                                root_goal_id=parts[1],
                                name=parts[2],
                                origin="unclassified",
                                applications=1,
                                **provenance(path, "fake-interactive-proof-rules"),
                            )
                        )
            if path.endswith(".v"):
                goal_ids: tuple[str, ...] = ()
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("(* goals:") and stripped.endswith("*)"):
                        payload = stripped[len("(* goals:") : -2]
                        goal_ids = tuple(
                            goal.strip() for goal in payload.split(",") if goal.strip()
                        )
                        break
                count = sum(
                    1
                    for line in text.splitlines()
                    if line.strip() and not line.strip().startswith("(*")
                )
                scripts.append(
                    ProofAssistantScript(
                        path=path,
                        language="Coq",
                        nonblank_noncomment_lines=count,
                        root_goal_ids=goal_ids,
                        **provenance(path, "fake-interactive-proof-rules"),
                    )
                )
        return InteractiveProofInventory(
            transformation_names=tuple(item.name for item in transformations),
            proof_script_paths=tuple(item.path for item in scripts),
            transformations=tuple(transformations),
            scripts=tuple(scripts),
        )

    def proof_cache_plan(self, source_tree: str | Path, run_kind: object) -> ProofCachePlan:
        del source_tree
        cold_kinds = {"cold", "solver-sweep", "mutation", "reproduction", "post-change"}
        run_kind_value = getattr(run_kind, "value", run_kind)
        return ProofCachePlan(
            clear_locations=(".fake-cache",) if run_kind_value in cold_kinds else (),
            preserve_solution_state=True,
        )

    def generate_source_mutation(
        self, source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int
    ) -> MutatedSource:
        return mutate_source(source_tree, kind, seed)


def _setting(settings: object, name: str, default: Any) -> Any:
    if isinstance(settings, Mapping):
        return settings.get(name, default)
    return getattr(settings, name, default)


def _single_stage_plan(plan_id: str, stage_id: str, argv: tuple[str, ...]) -> ProcessPlan:
    return ProcessPlan(
        plan_id=plan_id,
        stages=(ProcessStagePlan(stage_id=stage_id, argv=argv),),
        expected_artifact_kinds=("tool-log",),
    )
