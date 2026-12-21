"""Scenario-driven raw artifacts and normalization for the fake adapter."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from scbench.adapters.evidence import (
    ClockType,
    DeclaredLimit,
    EffectiveLimit,
    EffectiveSetting,
    EffectiveSettingsEvidence,
    EvidenceValue,
    FlowInitializationCheck,
    InteractiveProofEvidence,
    LimitMeasure,
    LimitScope,
    NormalizationIssue,
    NormalizedRun,
    PhaseTimings,
    PostSplitSubgoal,
    ProcessLaunch,
    ProcessResult,
    ProcessTelemetrySummary,
    ProofCacheEvidence,
    ProofCacheLocationEvidence,
    ResourceValue,
    RootGoal,
    SolverAttempt,
    SolverAttemptNode,
    SolverInputReference,
    TimingSource,
    TimingValue,
    ToolReportedTrustedItem,
    TransformationEvidence,
    TransformationNode,
)
from scbench.adapters.fake.common import artifact_ref, fake_hash, provenance
from scbench.adapters.fake.probes import FAKE_SOLVER_PATH, probe_solver
from scbench.adapters.fake.toy import (
    TOY_PARSER_VERSION,
    classify_lines,
    detect_escape_hatches,
    extract_specification,
)
from scbench.adapters.protocol import DiscoveredArtifact
from scbench.core import (
    AttemptResult,
    CpuTimeMs,
    GoalCategory,
    GoalOutcome,
    InteractiveLabel,
    ProofCacheState,
    RunStatus,
    SourceLocation,
    TaskOutcome,
    Tool,
    Unavailable,
)


class FakeScenario(StrEnum):
    FULLY_PROVED = "fully-proved"
    PARTIALLY_PROVED = "partially-proved"
    ZERO_ROOT_GOALS = "zero-root-goals"
    TIMEOUT = "timeout"
    TOOL_ERROR = "tool-error"
    CACHE_HIT = "cache-hit"
    RESULT_DEPENDENT_SPLIT_TREES = "result-dependent-split-trees"
    FLOW_FAILURE = "flow-failure"
    MISSING_ARTIFACT = "missing-artifact"
    MALFORMED_ARTIFACT = "malformed-artifact"
    UNKNOWN_STATUS = "unknown-status"
    CALIBRATION_SCALED_LIMITS = "calibration-scaled-limits"
    UNMATCHED_TOOL_JUSTIFICATION = "unmatched-tool-justification"


class FakeNormalizationError(ValueError):
    pass


DEFAULT_TOY_SOURCE = """\
contract demo uses helper: result >= 0
lemma helper: true
invariant loop_ok uses helper: index <= length
assertion bounds: index < length
trusted-region bypass
external-spec libc_copy uses helper: trusted binding
transformation goal-post split
fn executable_body
"""


def _base_roots() -> list[dict[str, Any]]:
    return [
        {
            "id": "goal-assert",
            "line": 4,
            "label": "assertion",
            "category": "assertion",
            "status": "proved",
            "cache": "computed",
            "attempts": [{"result": "valid", "effective_limit": 1000}],
        },
        {
            "id": "goal-post",
            "line": 1,
            "label": "postcondition",
            "category": "postcondition",
            "status": "proved",
            "cache": "computed",
            "attempts": [{"result": "valid", "effective_limit": 1000}],
        },
    ]


def _scenario_payload(
    scenario: FakeScenario,
    split_variant: Literal["early-success", "split-success"] = "split-success",
) -> dict[str, Any]:
    roots = _base_roots()
    payload: dict[str, Any] = {
        "scenario": scenario.value,
        "tool_version": "1.0",
        "run_status": "completed",
        "roots": roots,
        "flow_checks": [],
        "calibration_hash": None,
        "tool_reported": [],
        "split_variant": split_variant,
    }
    if scenario == FakeScenario.PARTIALLY_PROVED:
        roots[1]["status"] = "unproved"
        roots[1]["attempts"][0]["result"] = "invalid"
    elif scenario == FakeScenario.ZERO_ROOT_GOALS:
        payload["roots"] = []
    elif scenario == FakeScenario.TIMEOUT:
        payload["run_status"] = "run-timeout"
        roots[1]["status"] = "timeout"
        roots[1]["attempts"][0]["result"] = "timeout"
    elif scenario == FakeScenario.TOOL_ERROR:
        payload["run_status"] = "tool-error"
        roots[1]["status"] = None
        roots[1]["attempts"] = []
    elif scenario == FakeScenario.CACHE_HIT:
        roots[0]["cache"] = "cache"
        roots[0]["attempts"] = []
    elif scenario == FakeScenario.RESULT_DEPENDENT_SPLIT_TREES:
        roots[1]["attempts"] = []
        roots[1]["split"] = {
            "transformation": "split_goal_wp",
            "subgoals": (
                [
                    {"fingerprint": "leaf-early", "status": "proved", "attempts": [{"result": "valid"}]},
                ]
                if split_variant == "early-success"
                else [
                    {"fingerprint": "leaf-left", "status": "proved", "attempts": [{"result": "valid"}]},
                    {"fingerprint": "leaf-right", "status": "proved", "attempts": [{"result": "valid"}]},
                ]
            ),
        }
    elif scenario == FakeScenario.FLOW_FAILURE:
        payload["flow_checks"] = [
            {"id": "flow-1", "line": 8, "category": "flow", "status": "failed"}
        ]
    elif scenario == FakeScenario.UNKNOWN_STATUS:
        roots[1]["status"] = "unexpected-new-status"
        roots[1]["attempts"][0]["result"] = "solver-maybe"
    elif scenario == FakeScenario.CALIBRATION_SCALED_LIMITS:
        payload["calibration_hash"] = fake_hash("fake-calibration-data").hex
        for root in roots:
            root["attempts"][0]["effective_limit"] = 1500
    elif scenario == FakeScenario.UNMATCHED_TOOL_JUSTIFICATION:
        payload["tool_reported"] = [
            {"kind": "justification", "raw_kind": "unlisted-assumption", "line": 8}
        ]
    return payload


def create_scenario_artifacts(
    scenario: FakeScenario,
    staging_root: str | Path,
    *,
    split_variant: Literal["early-success", "split-success"] = "split-success",
    solver_name: str | None = None,
) -> tuple[DiscoveredArtifact, ...]:
    """Materialize deterministic fake raw artifacts for one scenario."""

    root = Path(staging_root)
    root.mkdir(parents=True, exist_ok=True)
    source = root / "source.toy"
    source.write_text(DEFAULT_TOY_SOURCE, encoding="utf-8")
    (root / "stdout.log").write_text(f"fake scenario: {scenario.value}\n", encoding="utf-8")
    if scenario == FakeScenario.MALFORMED_ARTIFACT:
        (root / "results.json").write_bytes(b"{not valid json")
    elif scenario != FakeScenario.MISSING_ARTIFACT:
        payload = _scenario_payload(scenario, split_variant)
        if solver_name is not None:
            payload["solver"] = solver_name
        (root / "results.json").write_text(
            json.dumps(payload, sort_keys=True, separators=(",", ":")), encoding="utf-8"
        )
        for root_goal in payload["roots"]:
            for index, _attempt in enumerate(root_goal.get("attempts", [])):
                (root / f"{root_goal['id']}-{index}.smt2").write_text(
                    f"(assert ; {root_goal['id']}\n true)\n(check-sat)\n", encoding="utf-8"
                )
            split = root_goal.get("split")
            if split:
                for sub_index, subgoal in enumerate(split["subgoals"]):
                    (root / f"{root_goal['id']}-split-{sub_index}.smt2").write_text(
                        f"(assert ; {subgoal['fingerprint']}\n true)\n(check-sat)\n",
                        encoding="utf-8",
                    )
    return discover_artifacts(root)


def discover_artifacts(staging_root: str | Path) -> tuple[DiscoveredArtifact, ...]:
    root = Path(staging_root)
    artifacts: list[DiscoveredArtifact] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        content = path.read_bytes()
        suffix_kind = {
            ".json": "fake-results",
            ".toy": "toy-source",
            ".smt2": "Solver_Input",
            ".log": "tool-log",
        }
        artifacts.append(
            DiscoveredArtifact(
                logical_kind=suffix_kind.get(path.suffix, "other"),
                path=str(path),
                content_hash=fake_hash(content),
                byte_size=len(content),
            )
        )
    return tuple(artifacts)


def _evidence_value(value: Any, path: str, rule: str = "fake-results-parser") -> EvidenceValue[Any]:
    return EvidenceValue(value=value, **provenance(path, rule))


def _timing(value: int, phase: str, path: str, clock: ClockType) -> TimingValue:
    return TimingValue(
        milliseconds=Unavailable.with_value(value),
        resolution_ms=1,
        source=TimingSource.TOOL_REPORTED,
        clock_type=clock,
        covered_phases=(phase,),
        **provenance(path, "fake-timing-parser"),
    )


def _attempt(
    root_id: str,
    node_id: str,
    sequence: int,
    raw: dict[str, Any],
    result_path: str,
    artifacts: tuple[DiscoveredArtifact, ...],
    solver: Any,
    *,
    input_name: str,
    calibration_hash: str | None,
) -> SolverAttemptNode:
    raw_result = str(raw.get("result", "error"))
    result_map = {
        "valid": AttemptResult.PROVED,
        "invalid": AttemptResult.INVALID,
        "unknown": AttemptResult.UNKNOWN,
        "timeout": AttemptResult.TIMEOUT,
        "resource-limit": AttemptResult.STEP_OR_RESOURCE_LIMIT,
        "interrupted": AttemptResult.INTERRUPTED,
        "error": AttemptResult.ERROR,
    }
    normalized = (
        Unavailable.with_value(result_map[raw_result])
        if raw_result in result_map
        else Unavailable.unavailable("unknown-attempt-status", raw_result)
    )
    input_artifact = next((item for item in artifacts if Path(item.path).name == input_name), None)
    if input_artifact is None:
        solver_input = Unavailable.unavailable("missing-solver-input", input_name)
    else:
        solver_input = Unavailable.with_value(
            SolverInputReference(
                artifact=artifact_ref(input_artifact.path),
                language="SMT-LIB 2",
                byte_size=input_artifact.byte_size,
                content_hash=input_artifact.content_hash,
                **provenance(input_artifact.path, "fake-solver-input-parser"),
            )
        )
    effective = int(raw.get("effective_limit", 1000))
    calibration = (
        Unavailable.with_value(fake_hash("fake-calibration-data"))
        if calibration_hash is not None
        else Unavailable.not_applicable("no-calibration-applied")
    )
    attempt = SolverAttempt(
        attempt_id=f"attempt-{root_id}-{sequence}",
        root_goal_id=root_id,
        attempt_node_id=node_id,
        solver=solver,
        sequence=sequence,
        raw_result=raw_result,
        normalized_result=_evidence_value(normalized, result_path),
        process_result=ProcessResult(
            exit_status=0 if raw_result not in {"error"} else 2,
            **provenance(result_path, "fake-process-result-parser"),
        ),
        declared_limits=(
            DeclaredLimit(
                value=1000,
                measure=LimitMeasure.WALL_CLOCK,
                scope=LimitScope.SOLVER_CALL,
                unit="ms",
                **provenance(result_path, "fake-settings-parser"),
            ),
        ),
        effective_limits=(
            EffectiveLimit(
                value=effective,
                measure=LimitMeasure.WALL_CLOCK,
                scope=LimitScope.SOLVER_CALL,
                unit="ms",
                evidence_source="fake launch argv",
                **provenance(result_path, "fake-effective-limit-parser"),
            ),
        ),
        calibration_data_hash=_evidence_value(calibration, result_path, "fake-calibration-parser"),
        cpu_time=_timing(10, "solver", result_path, ClockType.CPU),
        wall_time=_timing(12, "solver", result_path, ClockType.WALL_CLOCK),
        resource_values=(
            ResourceValue(
                value=Unavailable.with_value(42),
                measure="steps",
                unit="steps",
                **provenance(result_path, "fake-resource-parser"),
            ),
        ),
        solver_input=solver_input,
        proving=normalized.state == "value" and normalized.value == AttemptResult.PROVED,
        **provenance(result_path, "fake-attempt-parser"),
    )
    return SolverAttemptNode(
        node_id=node_id,
        attempt=attempt,
        **provenance(result_path, "fake-attempt-tree-parser"),
    )


def normalize_artifacts(raw_artifacts: tuple[DiscoveredArtifact, ...]) -> NormalizedRun:
    result_artifact = next((item for item in raw_artifacts if item.logical_kind == "fake-results"), None)
    if result_artifact is None:
        raise FakeNormalizationError("required fake-results artifact is missing")
    try:
        payload = json.loads(Path(result_artifact.path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise FakeNormalizationError(f"fake-results artifact is malformed: {error}") from error
    source_artifact = next((item for item in raw_artifacts if item.logical_kind == "toy-source"), None)
    if source_artifact is None:
        raise FakeNormalizationError("toy source artifact is missing")

    result_path = result_artifact.path
    source_path = source_artifact.path
    solver = probe_solver("fake:image").model_copy(
        update={"name": str(payload.get("solver", "fake-solver"))}
    )
    issues: list[NormalizationIssue] = []
    goals: list[RootGoal] = []
    status_map = {
        "proved": GoalOutcome.PROVED,
        "unproved": GoalOutcome.UNPROVED,
        "error": GoalOutcome.ERROR,
        "timeout": GoalOutcome.TIMEOUT,
    }
    for root_raw in payload.get("roots", []):
        root_id = str(root_raw["id"])
        raw_status = root_raw.get("status")
        if raw_status in status_map:
            outcome = Unavailable.with_value(status_map[raw_status])
        else:
            outcome = Unavailable.unavailable(
                "missing-goal-status" if raw_status is None else "unknown-goal-status",
                str(raw_status),
            )
            issues.append(
                NormalizationIssue(
                    code="collection-failed",
                    detail=f"goal {root_id} has unmapped status {raw_status!r}",
                    affected_id=root_id,
                    **provenance(result_path, "fake-goal-status-map"),
                )
            )
        tree: list[Any] = []
        for index, attempt_raw in enumerate(root_raw.get("attempts", [])):
            node_id = f"node-{root_id}-{index}"
            node = _attempt(
                root_id,
                node_id,
                index,
                attempt_raw,
                result_path,
                raw_artifacts,
                solver,
                input_name=f"{root_id}-{index}.smt2",
                calibration_hash=payload.get("calibration_hash"),
            )
            tree.append(node)
            if node.attempt.normalized_result.value.state != "value":
                issues.append(
                    NormalizationIssue(
                        code="collection-failed",
                        detail=f"attempt {node.attempt.attempt_id} has unmapped status {node.attempt.raw_result!r}",
                        affected_id=node.attempt.attempt_id,
                        **provenance(result_path, "fake-attempt-status-map"),
                    )
                )
        split = root_raw.get("split")
        if split:
            children: list[PostSplitSubgoal] = []
            for sub_index, subgoal in enumerate(split["subgoals"]):
                sub_node_id = f"node-{root_id}-split-{sub_index}"
                attempt_node = _attempt(
                    root_id,
                    f"{sub_node_id}-attempt",
                    sub_index,
                    subgoal["attempts"][0],
                    result_path,
                    raw_artifacts,
                    solver,
                    input_name=f"{root_id}-split-{sub_index}.smt2",
                    calibration_hash=payload.get("calibration_hash"),
                )
                children.append(
                    PostSplitSubgoal(
                        node_id=sub_node_id,
                        normalized_fingerprint=fake_hash(subgoal["fingerprint"]),
                        deterministic_sibling_index=sub_index,
                        outcome=_evidence_value(
                            Unavailable.with_value(status_map[subgoal["status"]]), result_path
                        ),
                        children=(attempt_node,),
                        **provenance(result_path, "fake-split-tree-parser"),
                    )
                )
            tree.append(
                TransformationNode(
                    node_id=f"node-{root_id}-transform",
                    name=split["transformation"],
                    origin="automatic-strategy",
                    deterministic_sibling_index=0,
                    children=tuple(children),
                    **provenance(result_path, "fake-split-tree-parser"),
                )
            )
        category = GoalCategory(root_raw["category"])
        goals.append(
            RootGoal(
                goal_id=root_id,
                native_id=f"fake::{root_id}",
                source_location=_evidence_value(
                    SourceLocation(repo_path="source.toy", line=int(root_raw["line"])), result_path
                ),
                enclosing_item="demo",
                frontend_label=_evidence_value(root_raw.get("label"), result_path),
                category=_evidence_value(category, result_path, "fake-goal-category-map"),
                outcome=_evidence_value(outcome, result_path, "fake-goal-status-map"),
                cache_origin=_evidence_value(root_raw.get("cache", "undetermined"), result_path),
                normalized_root_fingerprint=fake_hash(f"root:{root_id}"),
                proof_means=(),
                attempt_tree=tuple(tree),
                **provenance(result_path, "fake-root-goal-parser"),
            )
        )

    checks: list[FlowInitializationCheck] = []
    for check_raw in payload.get("flow_checks", []):
        category = GoalCategory(check_raw["category"])
        checks.append(
            FlowInitializationCheck(
                check_id=check_raw["id"],
                source_location=_evidence_value(
                    SourceLocation(repo_path="source.toy", line=check_raw["line"]), result_path
                ),
                category=_evidence_value(category, result_path, "fake-flow-category-map"),
                raw_result=check_raw["status"],
                result=_evidence_value(
                    Unavailable.with_value(check_raw["status"]), result_path, "fake-flow-status-map"
                ),
                **provenance(result_path, "fake-flow-parser"),
            )
        )

    if not goals:
        issues.append(
            NormalizationIssue(
                code="collection-failed",
                detail="run reported zero root goals",
                **provenance(result_path, "fake-root-goal-parser"),
            )
        )
    run_status = RunStatus(payload["run_status"])
    mapped_outcomes = [goal.outcome.value for goal in goals]
    if run_status != RunStatus.COMPLETED or issues:
        task_outcome = Unavailable.unavailable("run-or-collection-incomplete")
    elif goals and all(item.state == "value" and item.value == GoalOutcome.PROVED for item in mapped_outcomes) and all(check.result.value.value == "passed" for check in checks):
        task_outcome = Unavailable.with_value(TaskOutcome.FULLY_VERIFIED)
    elif goals:
        task_outcome = Unavailable.with_value(TaskOutcome.PARTIALLY_VERIFIED)
    else:
        task_outcome = Unavailable.unavailable("zero-root-goals")
    if any(check.result.value.state == "value" and check.result.value.value == "failed" for check in checks):
        task_outcome = Unavailable.with_value(TaskOutcome.PARTIALLY_VERIFIED)

    source_tree = {"source.toy": Path(source_path).read_text(encoding="utf-8")}
    classification = classify_lines(source_tree)
    specification = extract_specification(source_tree)
    escape_hatches = detect_escape_hatches(source_tree)
    tool_reported = tuple(
        ToolReportedTrustedItem(
            reported_kind=item["kind"],
            raw_kind=item["raw_kind"],
            location=SourceLocation(repo_path="source.toy", line=item["line"]),
            matched_candidate_id=None,
            aggregate_only=False,
            **provenance(result_path, "fake-justification-parser"),
        )
        for item in payload.get("tool_reported", [])
    )
    transformations = tuple(
        TransformationEvidence(
            root_goal_id="goal-post",
            name="split",
            origin="participant",
            applications=1,
            **provenance(source_path, "fake-interactive-proof-rules"),
        )
        for line in source_tree["source.toy"].splitlines()
        if line.startswith("transformation ")
    )
    cache_available = any(goal.cache_origin.value == "cache" for goal in goals)
    closure = solver.runtime_closure
    launch = ProcessLaunch(
        executable_path=FAKE_SOLVER_PATH,
        executable_hash=solver.executable_hash,
        runtime_closure_hash=solver.runtime_closure.closure_hash,
        launch_shim_path="/opt/scbench/bin/fake-launch-shim",
        launch_shim_hash=fake_hash("fake-launch-shim-v1"),
        argv=(FAKE_SOLVER_PATH, "--limit", "1000"),
        started_ms_from_run_start=5,
        ended_ms_from_run_start=25,
        exit_status=0,
        **provenance(result_path, "fake-tracer-parser"),
    )
    phase_timings = PhaseTimings(
        frontend=_timing(4, "front-end", result_path, ClockType.CPU),
        why3_generation=_timing(3, "why3-generation", result_path, ClockType.CPU),
        total_solver_cpu=_timing(20, "solver", result_path, ClockType.CPU),
        limited_or_interrupted_solver_cpu=_timing(0, "solver-limited", result_path, ClockType.CPU),
        total_cpu=_timing(30, "verification", result_path, ClockType.CPU),
        wall_clock=_timing(35, "verification", result_path, ClockType.WALL_CLOCK),
        **provenance(result_path, "fake-timing-parser"),
    )
    return NormalizedRun(
        tool=Tool.CREUSOT,
        tool_version=payload["tool_version"],
        run_status=_evidence_value(run_status, result_path, "fake-run-status-map"),
        task_outcome=_evidence_value(task_outcome, result_path, "fake-task-outcome-rule"),
        root_goals=tuple(goals),
        flow_initialization_checks=tuple(checks),
        proof_cache=ProofCacheEvidence(
            state=_evidence_value(
                ProofCacheState.AVAILABLE if cache_available else ProofCacheState.NOT_AVAILABLE,
                result_path,
                "fake-cache-rule",
            ),
            locations=(
                ProofCacheLocationEvidence(
                    location_id="fake-cache",
                    path=".fake-cache",
                    inspected=True,
                    had_content_at_start=Unavailable.with_value(cache_available),
                    **provenance(result_path, "fake-cache-probe"),
                ),
            ),
            isolation_actions=(),
            **provenance(result_path, "fake-cache-rule"),
        ),
        resolved_solvers=(solver,),
        phase_timings=phase_timings,
        effective_settings=EffectiveSettingsEvidence(
            settings=(
                EffectiveSetting(
                    name="per-goal-time-limit-ms",
                    assigned_value="1000",
                    effective_value=Unavailable.with_value(
                        "1500" if payload.get("calibration_hash") else "1000"
                    ),
                    source="fake assigned settings",
                    **provenance(result_path, "fake-effective-settings-parser"),
                ),
            ),
            **provenance(result_path, "fake-effective-settings-parser"),
        ),
        process_telemetry=ProcessTelemetrySummary(
            tracer="fake-launch-shim",
            complete=True,
            launches=(launch,),
            maximum_parallel_processes=1,
            total_cpu_time=phase_timings.total_cpu,
            run_wall_time=phase_timings.wall_clock,
            **provenance(result_path, "fake-tracer-parser"),
        ),
        construct_spans=classification.spans,
        specification=specification,
        escape_hatches=escape_hatches,
        tool_reported_trusted_items=tool_reported,
        interactive_proof=InteractiveProofEvidence(
            label=_evidence_value(
                InteractiveLabel.INTERACTIVE if transformations else InteractiveLabel.FULLY_AUTOMATIC,
                source_path,
                "fake-interactive-proof-rules",
            ),
            transformations=transformations,
            scripts=(),
            **provenance(source_path, "fake-interactive-proof-rules"),
        ),
        issues=tuple(issues),
        **provenance(result_path, "fake-results-parser"),
    )
