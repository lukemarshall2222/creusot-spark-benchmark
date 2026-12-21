"""Concrete, fail-closed Creusot ToolAdapter implementation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from scbench.adapters.creusot.common import contract_hash
from scbench.adapters.creusot.manifest import DEFAULT_MANIFEST
from scbench.adapters.creusot.normalize import CreusotNormalizationContext, normalize_parsed
from scbench.adapters.creusot.parsers import (
    ParsedCreusotArtifacts,
    ParserMappings,
    discover_solver_inputs,
    merge_artifacts,
    parse_coma,
    parse_proof_json,
    parse_why3_session,
)
from scbench.adapters.creusot.solvers import (
    parse_why3_configuration,
    plan_solver_sweep,
    probe_configured_solvers,
)
from scbench.adapters.creusot.source import (
    classify_lines,
    detect_escape_hatches,
    detect_interactive_proof,
    extract_specification,
    generate_source_mutation,
    load_source_tree,
)
from scbench.adapters.creusot.stages import inspect_cargo_build_policy, plan_stage_layout
from scbench.adapters.creusot.strategy import (
    ControlledCreusotSettings,
    constrained_why3find_argv,
    plan_controlled_strategy,
)
from scbench.adapters.evidence import EscapeHatchCandidate, NormalizedRun, ResolvedSolver, RuntimeClosure
from scbench.adapters.protocol import (
    AdapterManifest,
    Capability,
    CapabilityReport,
    ControlledStrategyModeKind,
    ControlledStrategyPlan,
    DiscoveredArtifact,
    EnvironmentProbe,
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


class CreusotAdapterError(RuntimeError):
    pass


def _value(obj: object, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _hash_file(path: Path) -> Hash:
    return Hash.from_hex(hashlib.sha256(path.read_bytes()).hexdigest())


def _decimal_limit(settings: object) -> Decimal:
    raw = _value(settings, "time_seconds")
    if raw is not None:
        return Decimal(str(raw))
    prover = _value(settings, "prover_settings", settings)
    time_limit = _value(prover, "per_goal_time_limit")
    if getattr(time_limit, "state", None) == "value":
        time_limit = getattr(time_limit, "value")
    duration = _value(time_limit, "duration", time_limit)
    milliseconds = _value(duration, "root", duration)
    if milliseconds is None:
        raise CreusotAdapterError("Creusot settings lack a per-goal time limit")
    return Decimal(str(milliseconds)) / Decimal(1000)


class CreusotAdapter:
    def __init__(self, manifest: AdapterManifest = DEFAULT_MANIFEST) -> None:
        if manifest.tool.value != "Creusot":
            raise ValueError("CreusotAdapter requires a Creusot manifest")
        self.manifest = manifest
        evidence = manifest.capabilities.fixture_evidence.get(Capability.CONTROLLED_STRATEGY)
        self.controlled_strategy_modes = tuple(
            RegisteredControlledStrategyMode(
                adapter_id=manifest.adapter_id, adapter_version=manifest.adapter_version,
                name=kind.value,
                command_template=("cargo", "creusot", "--only=prove") if kind == ControlledStrategyModeKind.CONSTRAINED_WHY3FIND else ("scbench-creusot-why3-driver",),
                effective_limit_evidence=EffectiveLimitEvidenceKind.TOOL_OUTPUT,
                fixture_hash=evidence or manifest.fixture_suite_hash,
                fixture_passed=kind in manifest.capabilities.controlled_strategy_modes and evidence is not None,
            )
            for kind in (ControlledStrategyModeKind.CONSTRAINED_WHY3FIND, ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3)
        )
        self._resolved_solvers: dict[str, ResolvedSolver] = {}

    def capabilities(self, environment: Mapping[str, object]) -> CapabilityReport:
        del environment
        return self.manifest.capabilities

    def resolve_settings(self, task: object, condition: ExperimentalCondition, config: object) -> object:
        del task
        for entry in _value(config, "entries", ()):
            if _value(entry, "tool") == self.manifest.tool and _value(entry, "condition") == condition:
                return _value(entry, "settings")
        raise CreusotAdapterError(f"no Creusot settings for {condition.value}")

    def inspect_solution(self, commit: str | Path) -> SolutionInspection:
        return inspect_cargo_build_policy(commit)

    def probe_environment(self, image: str) -> EnvironmentProbe:
        digest_text = image.rsplit("@sha256:", 1)[-1] if "@sha256:" in image else None
        digest = Hash.from_hex(digest_text) if digest_text and re.fullmatch(r"[0-9a-f]{64}", digest_text) else contract_hash(f"unresolved-image:{image}")
        return EnvironmentProbe(
            image_manifest_digest=digest,
            component_versions={"creusot": self.manifest.tool_version},
            host_attributes={}, evidence=("manifest-only; pinned image probes required",),
        )

    def probe_solvers(self, image: str, settings: object) -> Sequence[ResolvedSolver]:
        del image
        root = _value(settings, "namespace_root")
        image_digest = _value(settings, "image_manifest_digest")
        payload = _value(settings, "why3_conf_payload")
        names = tuple(_value(settings, "solvers", ()))
        if root is None or image_digest is None or not isinstance(payload, str):
            raise CreusotAdapterError("Solver probing requires namespace_root, image_manifest_digest, and Creusot's Why3 configuration")
        configuration = parse_why3_configuration(payload)
        digest = image_digest if isinstance(image_digest, Hash) else Hash.from_hex(str(image_digest))
        resolved = probe_configured_solvers(names, configuration, namespace_root=root, image_manifest_digest=digest)
        self._resolved_solvers = {solver.name: solver for solver in resolved}
        return resolved

    def resolve_runtime_closure(self, image: str, executable: str) -> RuntimeClosure:
        del image
        match = next((solver for solver in self._resolved_solvers.values() if solver.executable_path == executable), None)
        if match is None:
            raise CreusotAdapterError("runtime closure requires a successful Creusot Why3 Solver probe")
        return match.runtime_closure

    def _controlled(self, settings: object) -> tuple[ControlledStrategyModeKind, ControlledCreusotSettings]:
        prover = _value(settings, "prover_settings", settings)
        solvers = tuple(_value(prover, "solvers", _value(settings, "solvers", ())))
        if len(solvers) != 1:
            raise CreusotAdapterError("Controlled Creusot requires exactly one Solver")
        raw_mode = _value(settings, "controlled_strategy_mode", ControlledStrategyModeKind.CONSTRAINED_WHY3FIND)
        if hasattr(raw_mode, "value"):
            raw_mode = raw_mode.value
        mode = ControlledStrategyModeKind(str(raw_mode))
        switches = dict(_value(prover, "proof_affecting_switch_values", {}))
        proof_mode = str(switches.get("proof-json-mode", _value(settings, "proof_mode", "fresh")))
        return mode, ControlledCreusotSettings(
            solver=str(solvers[0]), time_seconds=_decimal_limit(settings), jobs=1,
            proof_mode=proof_mode, calibration_velocity=Decimal(str(_value(settings, "calibration_velocity", 1))),
        )

    def plan_controlled_strategy(self, task: object, settings: object) -> ControlledStrategyPlan:
        del task
        mode, controlled = self._controlled(settings)
        return plan_controlled_strategy(mode, controlled, self.manifest.capabilities, pilot_run=bool(_value(settings, "pilot_run", False)))

    def plan_verification(self, run_request: object, assigned_settings: object) -> ProcessPlan:
        condition = _value(run_request, "experimental_condition")
        if condition in {ExperimentalCondition.OUT_OF_THE_BOX, ExperimentalCondition.OUT_OF_THE_BOX.value}:
            proof_mode = str(_value(assigned_settings, "proof_mode", "update"))
            flag = {"update": "-u", "fresh": "-f", "replay": "-r"}.get(proof_mode)
            if flag is None:
                raise CreusotAdapterError(f"unknown proof.json mode {proof_mode!r}")
            argv = ("cargo", "creusot", "--", flag)
            return ProcessPlan(
                plan_id="creusot-out-of-box",
                stages=(ProcessStagePlan(stage_id="creusot", argv=argv, environment={"CARGO_NET_OFFLINE": "true"}, read_only_inputs=("source", "vendor", "lockfile", "solution-proof-state"), writable_outputs=("proof-output", "why3find-cache")),),
                expected_artifact_kinds=("Coma", "proof.json", "calibration", "tool-log"),
            )
        controlled = self.plan_controlled_strategy(None, assigned_settings)
        if len(controlled.stages) == 1:
            return plan_stage_layout(
                ("cargo", "creusot", "--only=coma"), controlled.stages[0].argv,
                self.manifest.capabilities, pilot_run=bool(_value(assigned_settings, "pilot_run", False)),
            )
        return controlled

    def plan_solver_sweep(self, run_request: object, assigned_settings: object) -> Sequence[ProcessPlan]:
        del run_request
        prover = _value(assigned_settings, "prover_settings", assigned_settings)
        solvers = tuple(_value(prover, "solvers", _value(assigned_settings, "solvers", ())))
        raw_mode = _value(assigned_settings, "controlled_strategy_mode", ControlledStrategyModeKind.CONSTRAINED_WHY3FIND)
        if hasattr(raw_mode, "value"):
            raw_mode = raw_mode.value
        return plan_solver_sweep(
            solvers, mode=ControlledStrategyModeKind(str(raw_mode)),
            time_seconds=_decimal_limit(assigned_settings), capabilities=self.manifest.capabilities,
            pilot_run=bool(_value(assigned_settings, "pilot_run", False)),
        )

    def plan_tests(self, task: object, solution: object) -> ProcessPlan:
        del task, solution
        return ProcessPlan(
            plan_id="creusot-test-vectors",
            stages=(ProcessStagePlan(stage_id="test-build", argv=("cargo", "test", "--offline", "--no-run"), read_only_inputs=("source", "vendor", "lockfile"), writable_outputs=("test-build",)),),
            expected_artifact_kinds=("compiler-log", "test-results"),
        )

    def plan_performance(self, task: object, variant: object) -> ProcessPlan:
        del task, variant
        return ProcessPlan(
            plan_id="creusot-performance",
            stages=(ProcessStagePlan(stage_id="performance-build", argv=("cargo", "build", "--offline", "--release"), read_only_inputs=("source", "vendor", "lockfile"), writable_outputs=("performance-build",)),),
            expected_artifact_kinds=("compiler-log", "performance-executable"),
        )

    def discover_artifacts(self, staging_root: str | Path) -> Sequence[DiscoveredArtifact]:
        root = Path(staging_root)
        result: list[DiscoveredArtifact] = []
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            relative = path.relative_to(root).as_posix()
            lowered = path.name.casefold()
            if path.suffix.casefold() == ".coma":
                kind = "Coma"
            elif lowered == "proof.json":
                kind = "proof.json"
            elif lowered == "why3session.xml":
                kind = "Why3-session"
            elif path.suffix.casefold() in {".smt2", ".ae", ".why"}:
                kind = "Solver_Input"
            elif lowered == "calibration.json":
                kind = "calibration"
            elif ".why3find" in path.parts:
                kind = "proof-cache"
            else:
                kind = "tool-log" if path.suffix.casefold() in {".log", ".out", ".err"} else "other"
            result.append(DiscoveredArtifact(logical_kind=kind, path=str(path), content_hash=_hash_file(path), byte_size=path.stat().st_size))
        return tuple(result)

    def _parse(self, artifacts: Sequence[DiscoveredArtifact], mappings: ParserMappings) -> ParsedCreusotArtifacts:
        parts: list[ParsedCreusotArtifacts] = []
        session_attempts = []
        transformations = []
        input_roots: set[Path] = set()
        input_issues = []
        inputs = []
        for artifact in artifacts:
            path = Path(artifact.path)
            if artifact.logical_kind == "Coma":
                parts.append(parse_coma(path.read_bytes(), artifact=path.name, mappings=mappings))
            elif artifact.logical_kind == "proof.json":
                parts.append(parse_proof_json(path.read_bytes(), artifact=path.name, mappings=mappings))
            elif artifact.logical_kind == "Why3-session":
                attempts, found_transformations, issues = parse_why3_session(path.read_bytes(), artifact=path.name, mappings=mappings)
                session_attempts.extend(attempts)
                transformations.extend(found_transformations)
                if issues:
                    parts.append(ParsedCreusotArtifacts((), (), (), issues, None, None, None, mappings.outcome_mapping_version, mappings.category_mapping_version))
            elif artifact.logical_kind == "Solver_Input":
                input_roots.add(path.parent)
        for root in sorted(input_roots):
            found, issues = discover_solver_inputs(root)
            inputs.extend(found)
            input_issues.extend(issues)
        merged = merge_artifacts(parts, session_attempts, transformations, inputs)
        if input_issues:
            merged = ParsedCreusotArtifacts(
                merged.goals, merged.transformations, merged.solver_inputs,
                (*merged.issues, *input_issues), merged.proof_mode, merged.cache_used,
                merged.calibration, merged.outcome_mapping_version, merged.category_mapping_version,
            )
        return merged

    def normalize(self, raw_artifacts: Sequence[DiscoveredArtifact], mappings: object) -> NormalizedRun:
        parser_mappings = _value(mappings, "parser_mappings", ParserMappings())
        context = _value(mappings, "normalization_context")
        if context is None:
            context = CreusotNormalizationContext(
                tool_version=self.manifest.tool_version, process_exit_status=0,
                normal_exit_statuses=self.manifest.normal_exit_statuses,
            )
        return normalize_parsed(self._parse(raw_artifacts, parser_mappings), context)

    def _source_names(self) -> Mapping[str, Sequence[str]]:
        return self.manifest.source_analysis_rule_definitions["names"]["creusot-release-manifest-names"]

    def extract_specification(self, source_tree: str | Path | Mapping[str, str], extraction_rules: object):
        return extract_specification(
            source_tree,
            resolved_output=_value(extraction_rules, "resolved_output"),
            expected_tool_version=_value(extraction_rules, "expected_tool_version"),
            pilot_run=bool(_value(extraction_rules, "pilot_run", False)),
            names=self._source_names(),
        )

    def classify_lines(self, source_tree: str | Path | Mapping[str, str], classification_rules: object) -> LineClassificationResult:
        del classification_rules
        return classify_lines(source_tree, names=self._source_names())

    def detect_escape_hatches(self, source_tree: str | Path | Mapping[str, str], catalog: object) -> Sequence[EscapeHatchCandidate]:
        del catalog
        return detect_escape_hatches(source_tree, names=self._source_names())

    def detect_interactive_proof(self, source_tree: str | Path | Mapping[str, str], raw_artifacts: Sequence[DiscoveredArtifact], rules: object) -> InteractiveProofInventory:
        transformations = []
        for artifact in raw_artifacts:
            if artifact.logical_kind == "proof.json":
                parsed = parse_proof_json(Path(artifact.path).read_bytes(), artifact=Path(artifact.path).name)
                transformations.extend({"goal_id": item.goal_id, "name": item.name} for item in parsed.transformations)
        return detect_interactive_proof(
            source_tree, transformations,
            automatic_transformations=frozenset(_value(rules, "automatic_transformations", ())),
            script_languages=_value(rules, "script_languages", {".v": "Coq", ".why": "Why3"}),
        )

    def proof_cache_plan(self, source_tree: str | Path, run_kind: object) -> ProofCachePlan:
        del source_tree
        kind = _value(run_kind, "value", run_kind)
        cold = kind in {"cold", "cold-run", "solver-sweep", "mutation", "control-replay", "reproduction", "post-change", "post-change-verification"}
        return ProofCachePlan(clear_locations=("why3find-cache",) if cold else (), preserve_solution_state=True)

    def generate_source_mutation(self, source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int) -> MutatedSource:
        return generate_source_mutation(source_tree, kind, seed)
