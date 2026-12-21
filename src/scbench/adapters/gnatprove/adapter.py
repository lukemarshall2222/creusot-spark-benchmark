"""Concrete fail-closed GNATprove ToolAdapter implementation."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from scbench.adapters.evidence import EscapeHatchCandidate, NormalizedRun, ResolvedSolver, RuntimeClosure
from scbench.adapters.gnatprove.common import contract_hash
from scbench.adapters.gnatprove.manifest import DEFAULT_MANIFEST, GNATPROVE_ADAPTER_VERSION, build_manifest
from scbench.adapters.gnatprove.normalize import GnatproveNormalizationContext, normalize_parsed
from scbench.adapters.gnatprove.parsers import (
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
    ProverDefinition,
    configured_aliases_from_why3_conf,
    probe_solver_alias,
    reject_home_why3_configuration,
    resolve_prover_definition,
    resolve_runtime_closure as resolve_solver_runtime_closure,
)
from scbench.adapters.gnatprove.source import (
    classify_lines,
    detect_escape_hatches,
    detect_interactive_proof,
    extract_specification,
    generate_source_mutation,
    inspect_project_switches,
    load_source_tree,
)
from scbench.adapters.gnatprove.stages import plan_stage_layout
from scbench.adapters.gnatprove.sweep import GnatproveExplicitLimits, controlled_argv, plan_solver_sweep
from scbench.adapters.protocol import (
    AdapterManifest,
    Capability,
    CapabilityReport,
    ControlledStrategyModeKind,
    ControlledStrategyPlan,
    DiscoveredArtifact,
    EnvironmentProbe,
    InspectedAdaImport,
    InteractiveProofInventory,
    LineClassificationResult,
    MutatedSource,
    ProcessPlan,
    ProcessStagePlan,
    ProofCachePlan,
    SolutionInspection,
)
from scbench.core import ExperimentalCondition, Hash, MutationKind
from scbench.strategy.modes import EffectiveLimitEvidenceKind, RegisteredControlledStrategyMode


class GnatproveAdapterError(RuntimeError):
    pass


def _value(settings: object, name: str, default: Any = None) -> Any:
    if isinstance(settings, Mapping):
        return settings.get(name, default)
    return getattr(settings, name, default)


def _setting_value(setting: object, default: Any) -> Any:
    if setting is None:
        return default
    if getattr(setting, "state", None) == "value":
        return getattr(setting, "value")
    return default


def _hash_file(path: Path) -> Hash:
    return Hash.from_hex(hashlib.sha256(path.read_bytes()).hexdigest())


class GnatproveAdapter:
    """Adapter for the exact GNATprove version named by its manifest.

    The default instance is intentionally Pilot-only because this repository has
    no proprietary pinned-binary fixture bundle.
    """

    def __init__(
        self,
        manifest: AdapterManifest = DEFAULT_MANIFEST,
        *,
        builtin_provers: Mapping[str, ProverDefinition] | None = None,
    ) -> None:
        if manifest.tool.value != "GNATprove":
            raise ValueError("GNATproveAdapter requires a GNATprove manifest")
        self.manifest = manifest
        self.builtin_provers = dict(builtin_provers or {})
        evidence = manifest.capabilities.fixture_evidence.get(Capability.CONTROLLED_STRATEGY)
        self.controlled_strategy_modes = (
            RegisteredControlledStrategyMode(
                adapter_id=manifest.adapter_id,
                adapter_version=manifest.adapter_version,
                name=ControlledStrategyModeKind.GNATPROVE_EXPLICIT.value,
                command_template=("gnatprove", "--prover={solver}", "--timeout={limit_ms}"),
                effective_limit_evidence=EffectiveLimitEvidenceKind.TOOL_OUTPUT,
                fixture_hash=evidence or manifest.fixture_suite_hash,
                fixture_passed=(
                    ControlledStrategyModeKind.GNATPROVE_EXPLICIT in manifest.capabilities.controlled_strategy_modes
                    and evidence is not None
                ),
            ),
        )
        self._last_probe: tuple[ProverDefinition, object, str | Path] | None = None

    def capabilities(self, environment: Mapping[str, object]) -> CapabilityReport:
        del environment
        return self.manifest.capabilities

    def resolve_settings(self, task: object, condition: ExperimentalCondition, config: object) -> object:
        del task
        entries = _value(config, "entries", ())
        for entry in entries:
            if _value(entry, "tool") == self.manifest.tool and _value(entry, "condition") == condition:
                return _value(entry, "settings")
        raise GnatproveAdapterError(f"no GNATprove settings for {condition.value}")

    def inspect_solution(self, commit: str | Path) -> SolutionInspection:
        path = Path(commit)
        if not path.exists():
            return SolutionInspection(commit=str(commit), source_files=())
        files = load_source_tree(path)
        imports: list[InspectedAdaImport] = []
        external_commands = []
        for relative, text in files.items():
            if not relative.endswith(".gpr"):
                continue
            for line_number, line in enumerate(text.splitlines(), 1):
                match = re.match(r'\s*with\s+"([^"]+)"\s*;', line, re.I)
                if match:
                    project = match.group(1)
                    imports.append(InspectedAdaImport(
                        project=project,
                        location={"repo_path": relative, "line": line_number},
                        pinned=not (project.startswith("/") or ".." in Path(project).parts),
                    ))
                if re.search(r"\b(?:Builder|Linker|Exec_Dir|External)\b", line, re.I):
                    from scbench.core import SourceLocation
                    external_commands.append(SourceLocation(repo_path=relative, line=line_number))
        return SolutionInspection(
            commit=str(path), source_files=tuple(files),
            proof_affecting_settings=inspect_project_switches(files),
            ada_external_commands=tuple(external_commands), ada_imports=tuple(imports),
        )

    def probe_environment(self, image: str) -> EnvironmentProbe:
        # Process execution belongs to the container fixture runner.  This method
        # emits only manifest identity until that evidence is supplied.
        digest_text = image.rsplit("@sha256:", 1)[-1] if "@sha256:" in image else None
        digest = Hash.from_hex(digest_text) if digest_text and re.fullmatch(r"[0-9a-f]{64}", digest_text) else contract_hash(f"unresolved-image:{image}")
        return EnvironmentProbe(
            image_manifest_digest=digest,
            component_versions={"gnatprove": self.manifest.tool_version},
            host_attributes={}, evidence=("manifest-only; pinned image probe required",),
        )

    def probe_solvers(self, image: str, settings: object) -> Sequence[ResolvedSolver]:
        del image
        namespace_root = _value(settings, "namespace_root")
        image_digest = _value(settings, "image_manifest_digest")
        why3_conf_path = str(_value(settings, "why3_conf_path", ""))
        why3_conf_payload = _value(settings, "why3_conf_payload", "")
        aliases = tuple(_value(settings, "solvers", ()))
        if namespace_root is None or image_digest is None or not why3_conf_path:
            raise GnatproveAdapterError("Solver probing requires namespace_root, image_manifest_digest, and explicit why3_conf_path")
        reject_home_why3_configuration(why3_conf_path)
        configured = configured_aliases_from_why3_conf(str(why3_conf_payload))
        resolved: list[ResolvedSolver] = []
        for alias in aliases:
            definition = resolve_prover_definition(str(alias), builtins=self.builtin_provers, configured=configured)
            solver = probe_solver_alias(
                definition,
                namespace_root=namespace_root,
                image_manifest_digest=image_digest if isinstance(image_digest, Hash) else Hash.from_hex(str(image_digest)),
            )
            self._last_probe = (definition, solver, namespace_root)
            resolved.append(solver)
        return tuple(resolved)

    def resolve_runtime_closure(self, image: str, executable: str) -> RuntimeClosure:
        del image
        if self._last_probe is None:
            raise GnatproveAdapterError("resolve_runtime_closure requires a successful alias probe")
        definition, solver, namespace_root = self._last_probe
        if solver.executable_path != executable:
            raise GnatproveAdapterError("requested executable differs from the last resolved GNATprove alias")
        # The probe already created the closure from the resolved binary.
        return solver.runtime_closure

    def _explicit_parameters(self, settings: object) -> tuple[str, GnatproveExplicitLimits, str, str, str]:
        prover_settings = _value(settings, "prover_settings", settings)
        solvers = tuple(_value(prover_settings, "solvers", ()))
        if len(solvers) != 1:
            raise GnatproveAdapterError("Controlled GNATprove requires exactly one prover")
        time_setting = _setting_value(_value(prover_settings, "per_goal_time_limit"), None)
        duration_ms = int(_value(_value(time_setting, "duration", 0), "root", _value(time_setting, "duration", 0))) if time_setting is not None else 0
        timeout = (duration_ms + 999) // 1000
        resource_limits = _value(prover_settings, "resource_limits", ())
        matching_limit = next((_value(item, "value") for item in resource_limits if _value(item, "solver") == solvers[0]), 0)
        switches = dict(_value(prover_settings, "proof_affecting_switch_values", {}))
        steps = int(switches.get("--steps", matching_limit))
        memlimit = int(switches.get("--memlimit", 0))
        parallel = _setting_value(_value(prover_settings, "parallelism"), switches.get("-j", 1))
        project = str(switches.get("-P", _value(settings, "project_file", "project.gpr")))
        why3_conf = str(switches.get("--why3-conf", _value(settings, "why3_conf", "/scbench/config/why3.conf")))
        cache = str(switches.get("--memcached-server", _value(settings, "cache_dir", "/scbench/cache")))
        if cache.startswith("file:"):
            cache = cache[5:]
        return str(solvers[0]), GnatproveExplicitLimits(timeout, steps, memlimit, int(parallel)), project, why3_conf, cache

    def plan_controlled_strategy(self, task: object, settings: object) -> ControlledStrategyPlan:
        del task
        prover, limits, project, why3_conf, cache = self._explicit_parameters(settings)
        argv = controlled_argv(project_file=project, prover=prover, limits=limits, why3_conf=why3_conf, cache_dir=cache)
        evidence = self.manifest.capabilities.fixture_evidence.get(Capability.CONTROLLED_STRATEGY)
        stage = plan_stage_layout(
            argv,
            self.manifest.capabilities,
            pilot_run=bool(_value(settings, "pilot_run", False)),
        )
        return ControlledStrategyPlan(
            plan_id=stage.plan.plan_id,
            stages=stage.plan.stages,
            expected_artifact_kinds=stage.plan.expected_artifact_kinds,
            mode=ControlledStrategyModeKind.GNATPROVE_EXPLICIT,
            transformations_enabled=True,
            splitting_enabled=False,
            capability_fixture_hash=evidence or Hash.from_hex("0" * 64),
        )

    def plan_verification(self, run_request: object, assigned_settings: object) -> ProcessPlan:
        condition = _value(run_request, "experimental_condition")
        if condition in {ExperimentalCondition.OUT_OF_THE_BOX, ExperimentalCondition.OUT_OF_THE_BOX.value}:
            project = str(_value(assigned_settings, "project_file", "project.gpr"))
            return ProcessPlan(
                plan_id="gnatprove-out-of-box",
                stages=(ProcessStagePlan(stage_id="gnatprove", argv=("gnatprove", "-P", project), read_only_inputs=("source",), writable_outputs=("proof-output",)),),
                expected_artifact_kinds=("tool-log", "gnatprove.out", "Why3-session"),
            )
        return self.plan_controlled_strategy(None, assigned_settings)

    def plan_solver_sweep(self, run_request: object, assigned_settings: object) -> Sequence[ProcessPlan]:
        del run_request
        prover_settings = _value(assigned_settings, "prover_settings", assigned_settings)
        solvers = tuple(_value(prover_settings, "solvers", ()))
        _, limits, project, why3_conf, _ = self._explicit_parameters(
            {"prover_settings": _copy_with_solvers(prover_settings, solvers[:1]),
             "project_file": _value(assigned_settings, "project_file", "project.gpr"),
             "why3_conf": _value(assigned_settings, "why3_conf", "/scbench/config/why3.conf")}
        )
        return plan_solver_sweep(solvers, project_file=project, limits=limits, why3_conf=why3_conf)

    def plan_tests(self, task: object, solution: object) -> ProcessPlan:
        project = str(_value(solution, "test_project", _value(task, "test_project", "tests.gpr")))
        return ProcessPlan(
            plan_id="gnatprove-test-vectors",
            stages=(ProcessStagePlan(stage_id="test-build", argv=("gprbuild", "-P", project), read_only_inputs=("source",), writable_outputs=("test-build",)),),
            expected_artifact_kinds=("compiler-log", "test-results"),
        )

    def plan_performance(self, task: object, variant: object) -> ProcessPlan:
        project = str(_value(task, "project_file", "project.gpr"))
        return ProcessPlan(
            plan_id="gnatprove-performance",
            stages=(ProcessStagePlan(stage_id="performance-build", argv=("gprbuild", "-P", project, f"-XBUILD={variant}"), read_only_inputs=("source",), writable_outputs=("performance-build",)),),
            expected_artifact_kinds=("compiler-log", "performance-executable"),
        )

    def discover_artifacts(self, staging_root: str | Path) -> Sequence[DiscoveredArtifact]:
        root = Path(staging_root)
        discovered: list[DiscoveredArtifact] = []
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            relative = path.relative_to(root).as_posix()
            lowered = path.name.casefold()
            if lowered == "gnatprove.out":
                kind = "gnatprove.out"
            elif path.suffix.casefold() == ".sarif":
                kind = "SARIF"
            elif lowered == "why3session.xml":
                kind = "Why3-session"
            elif path.suffix.casefold() in {".smt2", ".ae", ".why"}:
                kind = "Solver_Input"
            elif path.suffix.casefold() == ".spark":
                kind = "spark"
            elif lowered == "why3.conf":
                kind = "why3-config"
            else:
                kind = "tool-log" if path.suffix.casefold() in {".log", ".out", ".err"} else "other"
            discovered.append(DiscoveredArtifact(logical_kind=kind, path=str(path), content_hash=_hash_file(path), byte_size=path.stat().st_size))
        return tuple(discovered)

    def _parse(self, raw_artifacts: Sequence[DiscoveredArtifact], mappings: ParserMappings) -> ParsedGnatproveArtifacts:
        parts: list[ParsedGnatproveArtifacts] = []
        session_attempts = []
        transformations = []
        input_roots: set[Path] = set()
        for artifact in raw_artifacts:
            path = Path(artifact.path)
            if artifact.logical_kind == "gnatprove.out":
                parts.append(parse_gnatprove_out(path.read_bytes(), artifact=path.name, mappings=mappings))
            elif artifact.logical_kind == "SARIF":
                parts.append(parse_sarif(path.read_bytes(), artifact=path.name, mappings=mappings))
            elif artifact.logical_kind == "Why3-session":
                attempts, parsed_transformations, issues = parse_why3_session(path.read_bytes(), artifact=path.name, mappings=mappings)
                session_attempts.extend(attempts)
                transformations.extend(parsed_transformations)
                if issues:
                    parts.append(ParsedGnatproveArtifacts((), (), (), (), (), issues, False, mappings.outcome_mapping_version, mappings.category_mapping_version))
            elif artifact.logical_kind == "spark":
                parts.append(parse_spark(path.read_bytes(), capability_passed=self.manifest.capabilities.spark_parseability is True, artifact=path.name, mappings=mappings))
            elif artifact.logical_kind == "Solver_Input":
                input_roots.add(path.parent)
        merged = merge_parsed_artifacts(parts)
        inputs = []
        input_issues = []
        for root in sorted(input_roots):
            found, issues = discover_solver_inputs(root)
            inputs.extend(found)
            input_issues.extend(issues)
        merged = replace(merged, transformations=tuple(transformations), issues=(*merged.issues, *input_issues))
        return attach_session_and_inputs(merged, session_attempts, inputs)

    def normalize(self, raw_artifacts: Sequence[DiscoveredArtifact], mappings: object) -> NormalizedRun:
        parser_mappings = _value(mappings, "parser_mappings", ParserMappings())
        context = _value(mappings, "normalization_context", None)
        if context is None:
            context = GnatproveNormalizationContext(
                tool_version=self.manifest.tool_version,
                process_exit_status=0,
                normal_exit_statuses=self.manifest.normal_exit_statuses,
            )
        parsed = self._parse(raw_artifacts, parser_mappings)
        return normalize_parsed(parsed, context)

    def extract_specification(self, source_tree: str | Path | Mapping[str, str], extraction_rules: object):
        declared = frozenset(_value(extraction_rules, "declared_dependencies", ()))
        return extract_specification(source_tree, declared_dependencies=declared)

    def classify_lines(self, source_tree: str | Path | Mapping[str, str], classification_rules: object) -> LineClassificationResult:
        del classification_rules
        return classify_lines(source_tree)

    def detect_escape_hatches(self, source_tree: str | Path | Mapping[str, str], catalog: object) -> Sequence[EscapeHatchCandidate]:
        del catalog
        return detect_escape_hatches(source_tree)

    def detect_interactive_proof(
        self,
        source_tree: str | Path | Mapping[str, str],
        raw_artifacts: Sequence[DiscoveredArtifact],
        rules: object,
    ) -> InteractiveProofInventory:
        sessions = tuple((Path(item.path).name, Path(item.path).read_bytes()) for item in raw_artifacts if item.logical_kind == "Why3-session")
        return detect_interactive_proof(
            source_tree, sessions,
            automatic_transformations=frozenset(_value(rules, "automatic_transformations", ())),
            participant_transformations=frozenset(_value(rules, "participant_transformations", ())),
            script_languages=_value(rules, "script_languages", {".v": "Coq", ".why": "Why3"}),
        )

    def proof_cache_plan(self, source_tree: str | Path, run_kind: object) -> ProofCachePlan:
        del source_tree
        kind = _value(run_kind, "value", run_kind)
        cold = kind in {"cold", "cold-run", "solver-sweep", "mutation", "control-replay", "reproduction", "post-change", "post-change-verification"}
        return ProofCachePlan(clear_locations=("file-memcached-cache",) if cold else (), preserve_solution_state=True)

    def generate_source_mutation(self, source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int) -> MutatedSource:
        return generate_source_mutation(source_tree, kind, seed)


def _copy_with_solvers(settings: object, solvers: Sequence[str]) -> object:
    if isinstance(settings, Mapping):
        return {**settings, "solvers": tuple(solvers)}
    if hasattr(settings, "model_copy"):
        return settings.model_copy(update={"solvers": list(solvers)})
    return settings
