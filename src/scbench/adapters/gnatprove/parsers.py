"""Fail-closed parsers for GNATprove raw artifacts.

The parsers preserve raw labels and statuses.  Their default maps are a parser
contract only; a scored run must pass the versioned maps from its immutable
Experiment Configuration.  Representative golden files exercise this contract
but do not prove compatibility with any proprietary pinned binary.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from scbench.core import AttemptResult, GoalCategory, GoalOutcome, SourceLocation

_DIAGNOSTIC = re.compile(
    r"^(?P<path>[^:\n]+):(?P<line>[1-9][0-9]*)(?::(?P<column>[1-9][0-9]*))?:\s*"
    r"(?:(?:info|low|medium|high|warning|error):\s*)?(?P<message>.+)$",
    re.IGNORECASE,
)
_TIME = re.compile(r"(?P<value>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>ms|s|sec|seconds?)\b", re.I)
_STEPS = re.compile(r"(?P<value>[0-9]+)\s+(?:steps?|resource units?)\b", re.I)
_PROVER = re.compile(r"\b(?:proved by|prover[:=])\s*(?P<value>[A-Za-z0-9_.+@/-]+)", re.I)
_NATIVE_ID = re.compile(r"\[(?P<value>(?:VC|GOAL|CHECK)[A-Za-z0-9_.:-]*)\]")
_SCBENCH_FIELDS = re.compile(r"\b(?P<key>id|kind|status|solver|time_ms|steps|cache)=(?P<value>[^\s\]]+)")

DEFAULT_OUTCOME_MAP: dict[str, GoalOutcome] = {
    "proved": GoalOutcome.PROVED,
    "valid": GoalOutcome.PROVED,
    "justified": GoalOutcome.PROVED,
    "unproved": GoalOutcome.UNPROVED,
    "not proved": GoalOutcome.UNPROVED,
    "might fail": GoalOutcome.UNPROVED,
    "invalid": GoalOutcome.UNPROVED,
    "unknown": GoalOutcome.UNPROVED,
    "timeout": GoalOutcome.TIMEOUT,
    "timed out": GoalOutcome.TIMEOUT,
    "step limit": GoalOutcome.TIMEOUT,
    "resource limit": GoalOutcome.TIMEOUT,
    "error": GoalOutcome.ERROR,
    "failure": GoalOutcome.ERROR,
    "interrupted": GoalOutcome.ERROR,
}
DEFAULT_ATTEMPT_MAP: dict[str, AttemptResult] = {
    "proved": AttemptResult.PROVED,
    "valid": AttemptResult.PROVED,
    "justified": AttemptResult.PROVED,
    "invalid": AttemptResult.INVALID,
    "unproved": AttemptResult.UNKNOWN,
    "not proved": AttemptResult.UNKNOWN,
    "might fail": AttemptResult.UNKNOWN,
    "unknown": AttemptResult.UNKNOWN,
    "timeout": AttemptResult.TIMEOUT,
    "timed out": AttemptResult.TIMEOUT,
    "step limit": AttemptResult.STEP_OR_RESOURCE_LIMIT,
    "resource limit": AttemptResult.STEP_OR_RESOURCE_LIMIT,
    "interrupted": AttemptResult.INTERRUPTED,
    "error": AttemptResult.ERROR,
    "failure": AttemptResult.ERROR,
}
DEFAULT_CATEGORY_MAP: tuple[tuple[str, GoalCategory], ...] = (
    ("initialization", GoalCategory.INITIALIZATION),
    ("initialisation", GoalCategory.INITIALIZATION),
    ("depends", GoalCategory.FLOW),
    ("global", GoalCategory.FLOW),
    ("flow", GoalCategory.FLOW),
    ("loop invariant", GoalCategory.LOOP_INVARIANT),
    ("precondition", GoalCategory.PRECONDITION),
    ("postcondition", GoalCategory.POSTCONDITION),
    ("termination", GoalCategory.TERMINATION),
    ("loop variant", GoalCategory.TERMINATION),
    ("assertion", GoalCategory.ASSERTION),
    ("overflow", GoalCategory.RUNTIME_CHECK),
    ("range", GoalCategory.RUNTIME_CHECK),
    ("division", GoalCategory.RUNTIME_CHECK),
)


@dataclass(frozen=True, slots=True)
class ParserMappings:
    outcome_map: Mapping[str, GoalOutcome] = field(default_factory=lambda: DEFAULT_OUTCOME_MAP)
    attempt_map: Mapping[str, AttemptResult] = field(default_factory=lambda: DEFAULT_ATTEMPT_MAP)
    category_map: Sequence[tuple[str, GoalCategory]] = DEFAULT_CATEGORY_MAP
    outcome_mapping_version: str = "representative-contract-v1"
    category_mapping_version: str = "representative-contract-v1"


@dataclass(frozen=True, slots=True)
class ParserIssue:
    artifact: str
    code: str
    detail: str
    affected_id: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedSolverInput:
    path: str
    language: str
    byte_size: int
    sha256: str
    native_goal_id: str | None
    solver: str | None
    attempt_id: str | None
    sent_to_solver: bool | None


@dataclass(frozen=True, slots=True)
class ParsedAttempt:
    attempt_id: str
    native_goal_id: str | None
    raw_status: str
    result: AttemptResult | None
    solver: str | None
    time_ms: int | None
    steps: int | None
    solver_input: ParsedSolverInput | None = None


@dataclass(frozen=True, slots=True)
class ParsedGoal:
    goal_id: str
    native_id: str | None
    location: SourceLocation
    label: str | None
    raw_status: str | None
    outcome: GoalOutcome | None
    category: GoalCategory
    justified: bool
    cache_origin: str
    attempts: tuple[ParsedAttempt, ...]
    source_artifacts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParsedFlowCheck:
    check_id: str
    location: SourceLocation
    label: str | None
    raw_status: str | None
    result: str | None
    category: GoalCategory
    justified: bool
    source_artifacts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParsedTransformation:
    native_goal_id: str
    name: str
    origin: str
    applications: int = 1


@dataclass(frozen=True, slots=True)
class ParsedJustification:
    raw_kind: str
    location: SourceLocation | None
    aggregate_only: bool
    source_artifact: str


@dataclass(frozen=True, slots=True)
class ParsedGnatproveArtifacts:
    goals: tuple[ParsedGoal, ...]
    flow_checks: tuple[ParsedFlowCheck, ...]
    transformations: tuple[ParsedTransformation, ...]
    justifications: tuple[ParsedJustification, ...]
    solver_inputs: tuple[ParsedSolverInput, ...]
    issues: tuple[ParserIssue, ...]
    parsed_spark: bool
    outcome_mapping_version: str
    category_mapping_version: str
    summary_total_checks: int | None = None
    summary_justified_checks: int | None = None
    summary_unproved_checks: int | None = None


def _safe_repo_path(value: str) -> str:
    normalized = value.replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"source path is not repository-relative: {value!r}")
    return pure.as_posix()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "\0".join("" if part is None else str(part) for part in parts)
    return f"{prefix}-{hashlib.sha256(payload.encode()).hexdigest()[:24]}"


def _status_from_message(message: str) -> str | None:
    lowered = message.casefold()
    # Negative forms must precede their positive substrings.
    for status in (
        "not proved", "might fail", "timed out", "step limit", "resource limit",
        "interrupted", "justified", "proved", "valid", "invalid", "unknown",
        "timeout", "failure", "error", "unproved",
    ):
        if re.search(rf"\b{re.escape(status)}\b", lowered):
            return status
    return None


def _category(label: str | None, mappings: ParserMappings) -> GoalCategory:
    lowered = (label or "").casefold()
    matches = {category for token, category in mappings.category_map if token.casefold() in lowered}
    return next(iter(matches)) if len(matches) == 1 else GoalCategory.UNCATEGORIZED


def _location(path: str, line: int, column: int | None = None, end_line: int | None = None) -> SourceLocation:
    return SourceLocation(repo_path=_safe_repo_path(path), line=line, column=column, end_line=end_line)


def _record_from_fields(
    *,
    path: str,
    line: int,
    column: int | None,
    message: str,
    artifact: str,
    mappings: ParserMappings,
    explicit: Mapping[str, Any] | None = None,
) -> tuple[ParsedGoal | None, ParsedFlowCheck | None, ParsedJustification | None, ParserIssue | None]:
    values = {match.group("key"): match.group("value") for match in _SCBENCH_FIELDS.finditer(message)}
    if explicit:
        values.update({key: value for key, value in explicit.items() if value is not None})
    native_match = _NATIVE_ID.search(message)
    native_id = str(values.get("id")) if values.get("id") else (native_match.group("value") if native_match else None)
    label = str(values.get("kind") or values.get("label") or message)
    raw_status = str(values.get("status")) if values.get("status") else _status_from_message(message)
    location = _location(path, line, column)
    category = _category(label, mappings)
    justified = bool(values.get("justified")) or raw_status == "justified" or "justified" in message.casefold()
    justification = (
        ParsedJustification("Justified", location, False, artifact) if justified else None
    )
    if raw_status is None:
        affected = native_id or _stable_id("diagnostic", path, line, column, label)
        issue = ParserIssue(artifact, "missing-status", "diagnostic has no mapped raw status", affected)
    elif raw_status.casefold() not in mappings.outcome_map:
        affected = native_id or _stable_id("diagnostic", path, line, column, label)
        issue = ParserIssue(artifact, "unknown-status", f"unmapped status {raw_status!r}", affected)
    else:
        issue = None
    outcome = mappings.outcome_map.get(raw_status.casefold()) if raw_status else None
    cache_value = str(values.get("cache", "")).casefold()
    cache_origin = "cache" if cache_value in {"hit", "reused", "true"} or "cache hit" in message.casefold() else "computed"
    if category in {GoalCategory.FLOW, GoalCategory.INITIALIZATION}:
        check_id = native_id or _stable_id("check", path, line, column, label)
        check_result = None if outcome is None else ("passed" if outcome == GoalOutcome.PROVED else "failed")
        return None, ParsedFlowCheck(
            check_id=check_id,
            location=location,
            label=label,
            raw_status=raw_status,
            result=check_result,
            category=category,
            justified=justified,
            source_artifacts=(artifact,),
        ), justification, issue
    goal_id = _stable_id("goal", path, line, column, label, native_id)
    solver = values.get("solver")
    if solver is None:
        prover_match = _PROVER.search(message)
        solver = prover_match.group("value") if prover_match else None
    time_ms = None
    if values.get("time_ms") is not None:
        try:
            time_ms = int(str(values["time_ms"]))
        except ValueError:
            issue = ParserIssue(artifact, "malformed-time", f"invalid time_ms {values['time_ms']!r}", goal_id)
    else:
        time_match = _TIME.search(message)
        if time_match:
            amount = float(time_match.group("value"))
            time_ms = round(amount if time_match.group("unit").casefold() == "ms" else amount * 1000)
    steps = None
    if values.get("steps") is not None:
        try:
            steps = int(str(values["steps"]))
        except ValueError:
            issue = ParserIssue(artifact, "malformed-steps", f"invalid steps {values['steps']!r}", goal_id)
    else:
        steps_match = _STEPS.search(message)
        steps = int(steps_match.group("value")) if steps_match else None
    attempts: tuple[ParsedAttempt, ...] = ()
    if solver is not None and raw_status is not None:
        attempt_id = _stable_id("attempt", goal_id, solver, 0)
        attempts = (ParsedAttempt(
            attempt_id=attempt_id,
            native_goal_id=native_id,
            raw_status=raw_status,
            result=mappings.attempt_map.get(raw_status.casefold()),
            solver=str(solver),
            time_ms=time_ms,
            steps=steps,
        ),)
    return ParsedGoal(
        goal_id=goal_id,
        native_id=native_id,
        location=location,
        label=label,
        raw_status=raw_status,
        outcome=outcome,
        category=category,
        justified=justified,
        cache_origin=cache_origin,
        attempts=attempts,
        source_artifacts=(artifact,),
    ), None, justification, issue


def _summary_count(value: str) -> int:
    stripped = value.strip()
    if stripped == ".":
        return 0
    match = re.match(r"(?P<count>[0-9]+)\b", stripped)
    if match is None:
        raise ValueError(f"invalid GNATprove summary count {value!r}")
    return int(match.group("count"))


def parse_gnatprove_out(
    payload: str | bytes,
    *,
    artifact: str = "gnatprove.out",
    mappings: ParserMappings = ParserMappings(),
) -> ParsedGnatproveArtifacts:
    text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    goals: list[ParsedGoal] = []
    checks: list[ParsedFlowCheck] = []
    justifications: list[ParsedJustification] = []
    issues: list[ParserIssue] = []
    summary_total_checks: int | None = None
    summary_justified_checks: int | None = None
    summary_unproved_checks: int | None = None
    aggregate = re.compile(r"\bJustified\s*[:|]\s*(?P<count>[0-9]+)\b", re.IGNORECASE)
    for line_number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        summary_columns = re.split(r"\s{2,}", stripped)
        if summary_columns and summary_columns[0].casefold() == "total" and len(summary_columns) == 6:
            try:
                summary_total_checks = _summary_count(summary_columns[1])
                summary_justified_checks = _summary_count(summary_columns[4])
                summary_unproved_checks = _summary_count(summary_columns[5])
            except ValueError as error:
                issues.append(ParserIssue(artifact, "malformed-summary-total", f"line {line_number}: {error}"))
            continue
        match = _DIAGNOSTIC.match(stripped)
        if match:
            try:
                goal, check, justification, issue = _record_from_fields(
                    path=match.group("path"),
                    line=int(match.group("line")),
                    column=int(match.group("column")) if match.group("column") else None,
                    message=match.group("message"),
                    artifact=artifact,
                    mappings=mappings,
                )
            except ValueError as error:
                issues.append(ParserIssue(artifact, "unsafe-source-path", str(error)))
                continue
            if goal:
                goals.append(goal)
            if check:
                checks.append(check)
            if justification:
                justifications.append(justification)
            if issue:
                issues.append(issue)
            continue
        aggregate_match = aggregate.search(line)
        if aggregate_match and int(aggregate_match.group("count")):
            justifications.append(ParsedJustification(
                raw_kind=f"Justified total: {aggregate_match.group('count')}",
                location=None,
                aggregate_only=True,
                source_artifact=artifact,
            ))
        elif re.match(
            r"^\s*[A-Za-z][A-Za-z0-9_.]*\s+at\s+[^:]+:[0-9]+\s+flow analyzed\s+\([^)]*\)\s+and\s+(?:proved\s+\([0-9]+ checks?\)|not proved,\s+[0-9]+ checks? out of [0-9]+ proved)\s*$",
            line,
            re.IGNORECASE,
        ):
            # GNATprove 16.2.0 summary rows are aggregate unit status, not
            # malformed per-goal diagnostics. SARIF carries the goal records.
            continue
        elif ":" in line and re.search(
            r"\b(proved|unproved|timeout|justified|fail)\b", line, re.IGNORECASE
        ):
            issues.append(ParserIssue(artifact, "malformed-diagnostic", f"line {line_number}: {line}"))
    return ParsedGnatproveArtifacts(
        goals=tuple(goals), flow_checks=tuple(checks), transformations=(),
        justifications=tuple(justifications), solver_inputs=(), issues=tuple(issues),
        parsed_spark=False, outcome_mapping_version=mappings.outcome_mapping_version,
        category_mapping_version=mappings.category_mapping_version,
        summary_total_checks=summary_total_checks,
        summary_justified_checks=summary_justified_checks,
        summary_unproved_checks=summary_unproved_checks,
    )


def parse_sarif(
    payload: str | bytes,
    *,
    artifact: str = "gnatprove.sarif",
    mappings: ParserMappings = ParserMappings(),
) -> ParsedGnatproveArtifacts:
    raw = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        return _only_issue(artifact, "malformed-sarif", str(error), mappings)
    goals: list[ParsedGoal] = []
    checks: list[ParsedFlowCheck] = []
    justifications: list[ParsedJustification] = []
    issues: list[ParserIssue] = []
    runs = document.get("runs") if isinstance(document, dict) else None
    if not isinstance(runs, list):
        return _only_issue(artifact, "malformed-sarif", "runs must be an array", mappings)
    for run_index, run in enumerate(runs):
        results = run.get("results", []) if isinstance(run, dict) else []
        if not isinstance(results, list):
            issues.append(ParserIssue(artifact, "malformed-sarif", f"runs/{run_index}/results must be an array"))
            continue
        for result_index, result in enumerate(results):
            try:
                properties = result.get("properties", {})
                message_value = result.get("message", {})
                message = message_value.get("text", "") if isinstance(message_value, dict) else str(message_value)
                locations = result.get("locations", [])
                physical = locations[0]["physicalLocation"]
                path = physical["artifactLocation"]["uri"]
                region = physical["region"]
                explicit = {
                    "id": properties.get("vc_id") or properties.get("goal_id") or result.get("ruleId"),
                    "kind": properties.get("kind") or properties.get("check_kind") or result.get("ruleId"),
                    "status": properties.get("status") or result.get("level"),
                    "solver": properties.get("prover") or properties.get("solver"),
                    "time_ms": properties.get("time_ms"),
                    "steps": properties.get("steps"),
                    "cache": properties.get("cache"),
                    "justified": properties.get("justified"),
                }
                goal, check, justification, issue = _record_from_fields(
                    path=path, line=int(region["startLine"]),
                    column=int(region["startColumn"]) if region.get("startColumn") else None,
                    message=message, artifact=artifact, mappings=mappings, explicit=explicit,
                )
            except (KeyError, TypeError, ValueError, IndexError) as error:
                issues.append(ParserIssue(artifact, "malformed-sarif-result", f"result {result_index}: {error}"))
                continue
            if goal:
                goals.append(goal)
            if check:
                checks.append(check)
            if justification:
                justifications.append(justification)
            if issue:
                issues.append(issue)
    return ParsedGnatproveArtifacts(
        tuple(goals), tuple(checks), (), tuple(justifications), (), tuple(issues), False,
        mappings.outcome_mapping_version, mappings.category_mapping_version,
    )


def parse_why3_session(
    payload: str | bytes,
    *,
    artifact: str = "why3session.xml",
    mappings: ParserMappings = ParserMappings(),
) -> tuple[tuple[ParsedAttempt, ...], tuple[ParsedTransformation, ...], tuple[ParserIssue, ...]]:
    raw = payload if isinstance(payload, bytes) else payload.encode()
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        return (), (), (ParserIssue(artifact, "malformed-why3-session", str(error)),)
    attempts: list[ParsedAttempt] = []
    transformations: list[ParsedTransformation] = []
    issues: list[ParserIssue] = []
    for goal in root.iter():
        if goal.tag.rsplit("}", 1)[-1] != "goal":
            continue
        goal_id = goal.attrib.get("name") or goal.attrib.get("id")
        if not goal_id:
            issues.append(ParserIssue(artifact, "session-goal-without-id", "Why3 session goal has no name or id"))
            continue
        for node in goal.iter():
            tag = node.tag.rsplit("}", 1)[-1]
            if tag in {"proof", "proof_attempt", "prover"}:
                raw_status = (node.attrib.get("status") or node.attrib.get("result") or "").casefold()
                solver = node.attrib.get("prover") or node.attrib.get("name")
                if not raw_status:
                    issues.append(ParserIssue(artifact, "session-attempt-without-status", "proof attempt has no status", goal_id))
                    continue
                time_ms = None
                if node.attrib.get("time"):
                    try:
                        time_ms = round(float(node.attrib["time"]) * 1000)
                    except ValueError:
                        issues.append(ParserIssue(artifact, "malformed-time", f"invalid session time {node.attrib['time']!r}", goal_id))
                steps = None
                resource = node.attrib.get("steps") or node.attrib.get("steps_count")
                if resource:
                    try:
                        steps = int(resource)
                    except ValueError:
                        issues.append(ParserIssue(artifact, "malformed-steps", f"invalid session steps {resource!r}", goal_id))
                attempts.append(ParsedAttempt(
                    attempt_id=_stable_id("attempt", goal_id, solver, len(attempts)),
                    native_goal_id=goal_id,
                    raw_status=raw_status,
                    result=mappings.attempt_map.get(raw_status),
                    solver=solver,
                    time_ms=time_ms,
                    steps=steps,
                ))
                if raw_status not in mappings.attempt_map:
                    issues.append(ParserIssue(artifact, "unknown-attempt-status", f"unmapped attempt status {raw_status!r}", goal_id))
            elif tag in {"transf", "transformation"}:
                name = node.attrib.get("name")
                if name:
                    origin = node.attrib.get("origin", "unclassified")
                    transformations.append(ParsedTransformation(goal_id, name, origin))
    return tuple(attempts), tuple(transformations), tuple(issues)


def discover_solver_inputs(root: str | Path) -> tuple[tuple[ParsedSolverInput, ...], tuple[ParserIssue, ...]]:
    base = Path(root)
    inputs: list[ParsedSolverInput] = []
    issues: list[ParserIssue] = []
    for path in sorted(item for item in base.rglob("*") if item.is_file() and item.suffix.casefold() in {".smt2", ".ae", ".why"}):
        relative = path.relative_to(base).as_posix()
        payload = path.read_bytes()
        language = {".smt2": "SMT-LIB 2", ".ae": "Alt-Ergo", ".why": "Why3"}[path.suffix.casefold()]
        metadata_path = path.with_name(path.name + ".json")
        metadata: dict[str, Any] = {}
        if metadata_path.exists():
            try:
                loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    metadata = loaded
                else:
                    raise ValueError("metadata must be an object")
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
                issues.append(ParserIssue(relative, "malformed-solver-input-metadata", str(error)))
        stem_parts = path.stem.split("__")
        native_goal = metadata.get("goal_id") or (stem_parts[0] if len(stem_parts) >= 2 else None)
        solver = metadata.get("solver") or (stem_parts[1] if len(stem_parts) >= 2 else None)
        attempt_id = metadata.get("attempt_id")
        sent = metadata.get("sent_to_solver") if isinstance(metadata.get("sent_to_solver"), bool) else None
        if native_goal is None or solver is None:
            issues.append(ParserIssue(relative, "unlinked-solver-input", "saved prover file has no goal/Solver association"))
        inputs.append(ParsedSolverInput(relative, language, len(payload), hashlib.sha256(payload).hexdigest(), native_goal, solver, attempt_id, sent))
    return tuple(inputs), tuple(issues)


def parse_spark(
    payload: str | bytes,
    *,
    capability_passed: bool,
    artifact: str = "results.spark",
    mappings: ParserMappings = ParserMappings(),
) -> ParsedGnatproveArtifacts:
    if not capability_passed:
        # Deliberately do not inspect an unproven format.
        return ParsedGnatproveArtifacts((), (), (), (), (), (), False, mappings.outcome_mapping_version, mappings.category_mapping_version)
    raw = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        return _only_issue(artifact, "malformed-spark", str(error), mappings, parsed_spark=True)
    if not isinstance(document, dict) or not isinstance(document.get("checks"), list):
        return _only_issue(artifact, "malformed-spark", "expected an object with a checks array", mappings, parsed_spark=True)
    goals: list[ParsedGoal] = []
    checks: list[ParsedFlowCheck] = []
    justifications: list[ParsedJustification] = []
    issues: list[ParserIssue] = []
    for index, item in enumerate(document["checks"]):
        if not isinstance(item, dict):
            issues.append(ParserIssue(artifact, "malformed-spark-check", f"check {index} is not an object"))
            continue
        try:
            goal, check, justification, issue = _record_from_fields(
                path=str(item["file"]), line=int(item["line"]),
                column=int(item["column"]) if item.get("column") else None,
                message=str(item.get("message", item.get("kind", ""))), artifact=artifact,
                mappings=mappings, explicit=item,
            )
        except (KeyError, TypeError, ValueError) as error:
            issues.append(ParserIssue(artifact, "malformed-spark-check", f"check {index}: {error}"))
            continue
        if goal:
            goals.append(goal)
        if check:
            checks.append(check)
        if justification:
            justifications.append(justification)
        if issue:
            issues.append(issue)
    return ParsedGnatproveArtifacts(tuple(goals), tuple(checks), (), tuple(justifications), (), tuple(issues), True, mappings.outcome_mapping_version, mappings.category_mapping_version)


def merge_parsed_artifacts(parts: Sequence[ParsedGnatproveArtifacts]) -> ParsedGnatproveArtifacts:
    goals: dict[tuple[str, int, int | None, str | None], ParsedGoal] = {}
    checks: dict[tuple[str, int, int | None, str | None], ParsedFlowCheck] = {}
    transformations: list[ParsedTransformation] = []
    justifications: list[ParsedJustification] = []
    solver_inputs: list[ParsedSolverInput] = []
    issues: list[ParserIssue] = []
    parsed_spark = False
    outcome_version = "unknown"
    category_version = "unknown"
    summary_total_checks: int | None = None
    summary_justified_checks: int | None = None
    summary_unproved_checks: int | None = None
    for part in parts:
        outcome_version = part.outcome_mapping_version
        category_version = part.category_mapping_version
        parsed_spark = parsed_spark or part.parsed_spark
        if part.summary_total_checks is not None:
            summary_total_checks = part.summary_total_checks
        if part.summary_justified_checks is not None:
            summary_justified_checks = part.summary_justified_checks
        if part.summary_unproved_checks is not None:
            summary_unproved_checks = part.summary_unproved_checks
        for goal in part.goals:
            key = (goal.location.repo_path, goal.location.line, goal.location.column, goal.native_id or goal.label)
            prior = goals.get(key)
            if prior is None:
                goals[key] = goal
            else:
                attempts = {attempt.attempt_id: attempt for attempt in (*prior.attempts, *goal.attempts)}
                goals[key] = replace(
                    prior,
                    raw_status=goal.raw_status or prior.raw_status,
                    outcome=goal.outcome or prior.outcome,
                    justified=prior.justified or goal.justified,
                    cache_origin="cache" if "cache" in {prior.cache_origin, goal.cache_origin} else prior.cache_origin,
                    attempts=tuple(attempts.values()),
                    source_artifacts=tuple(dict.fromkeys((*prior.source_artifacts, *goal.source_artifacts))),
                )
        for check in part.flow_checks:
            key = (check.location.repo_path, check.location.line, check.location.column, check.check_id)
            prior = checks.get(key)
            checks[key] = check if prior is None else replace(check, source_artifacts=tuple(dict.fromkeys((*prior.source_artifacts, *check.source_artifacts))))
        transformations.extend(part.transformations)
        justifications.extend(part.justifications)
        solver_inputs.extend(part.solver_inputs)
        issues.extend(part.issues)
    return ParsedGnatproveArtifacts(
        tuple(goals.values()), tuple(checks.values()), tuple(transformations), tuple(justifications),
        tuple(solver_inputs), tuple(issues), parsed_spark, outcome_version, category_version,
        summary_total_checks, summary_justified_checks, summary_unproved_checks,
    )


def attach_session_and_inputs(
    parsed: ParsedGnatproveArtifacts,
    session_attempts: Sequence[ParsedAttempt],
    solver_inputs: Sequence[ParsedSolverInput],
) -> ParsedGnatproveArtifacts:
    updated: list[ParsedGoal] = []
    issues = list(parsed.issues)
    for goal in parsed.goals:
        aliases = {goal.goal_id}
        if goal.native_id:
            aliases.add(goal.native_id)
        attempts = list(goal.attempts)
        for attempt in session_attempts:
            if attempt.native_goal_id in aliases:
                attempts.append(attempt)
        deduplicated: dict[tuple[str | None, str, int | None, int | None], ParsedAttempt] = {}
        for attempt in attempts:
            key = (attempt.solver, attempt.raw_status, attempt.time_ms, attempt.steps)
            input_match = next((item for item in solver_inputs if item.native_goal_id in aliases and item.solver == attempt.solver), None)
            deduplicated[key] = replace(attempt, solver_input=input_match or attempt.solver_input)
        updated.append(replace(goal, attempts=tuple(deduplicated.values())))
    linked = {attempt.solver_input.path for goal in updated for attempt in goal.attempts if attempt.solver_input}
    for item in solver_inputs:
        if item.path not in linked:
            issues.append(ParserIssue(item.path, "unlinked-solver-input", "Solver Input could not be linked to a parsed attempt", item.native_goal_id))
    return replace(parsed, goals=tuple(updated), solver_inputs=tuple(solver_inputs), issues=tuple(issues))


def _only_issue(
    artifact: str,
    code: str,
    detail: str,
    mappings: ParserMappings,
    *,
    parsed_spark: bool = False,
) -> ParsedGnatproveArtifacts:
    return ParsedGnatproveArtifacts((), (), (), (), (), (ParserIssue(artifact, code, detail),), parsed_spark, mappings.outcome_mapping_version, mappings.category_mapping_version)
