"""Fail-closed parsers for Creusot Coma, Why3find proof.json and Solver Inputs."""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from scbench.core import AttemptResult, GoalCategory, GoalOutcome, SourceLocation

DEFAULT_OUTCOME_MAP = {
    "valid": GoalOutcome.PROVED, "proved": GoalOutcome.PROVED,
    "invalid": GoalOutcome.UNPROVED, "unknown": GoalOutcome.UNPROVED,
    "timeout": GoalOutcome.TIMEOUT, "step-limit": GoalOutcome.TIMEOUT,
    "interrupted": GoalOutcome.ERROR, "failure": GoalOutcome.ERROR, "error": GoalOutcome.ERROR,
}
DEFAULT_ATTEMPT_MAP = {
    "valid": AttemptResult.PROVED, "proved": AttemptResult.PROVED,
    "invalid": AttemptResult.INVALID, "unknown": AttemptResult.UNKNOWN,
    "timeout": AttemptResult.TIMEOUT, "step-limit": AttemptResult.STEP_OR_RESOURCE_LIMIT,
    "interrupted": AttemptResult.INTERRUPTED, "failure": AttemptResult.ERROR, "error": AttemptResult.ERROR,
}
DEFAULT_CATEGORY_MAP = (
    ("overflow", GoalCategory.RUNTIME_CHECK), ("panic", GoalCategory.RUNTIME_CHECK),
    ("assertion", GoalCategory.ASSERTION), ("assert", GoalCategory.ASSERTION),
    ("loop invariant", GoalCategory.LOOP_INVARIANT),
    ("invariant", GoalCategory.LOOP_INVARIANT), ("requires", GoalCategory.PRECONDITION),
    ("precondition", GoalCategory.PRECONDITION), ("ensures", GoalCategory.POSTCONDITION),
    ("postcondition", GoalCategory.POSTCONDITION), ("variant", GoalCategory.TERMINATION),
    ("termination", GoalCategory.TERMINATION),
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
    goal_id: str | None
    solver: str | None
    attempt_id: str | None
    sent_to_solver: bool | None


@dataclass(frozen=True, slots=True)
class ParsedAttempt:
    attempt_id: str
    goal_id: str
    solver: str | None
    raw_status: str
    result: AttemptResult | None
    time_ms: int | None
    round_index: int
    declared_limit_ms: int | None
    effective_limit_ms: int | None
    solver_input: ParsedSolverInput | None = None


@dataclass(frozen=True, slots=True)
class ParsedTransformation:
    goal_id: str
    name: str
    origin: str
    round_index: int


@dataclass(frozen=True, slots=True)
class ParsedGoal:
    goal_id: str
    location: SourceLocation
    label: str | None
    raw_status: str | None
    outcome: GoalOutcome | None
    category: GoalCategory
    cache_origin: str
    attempts: tuple[ParsedAttempt, ...]
    source_artifacts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParsedCalibration:
    calibration_hash: str | None
    local_velocity: str | None
    reference_velocity: str | None


@dataclass(frozen=True, slots=True)
class ParsedCreusotArtifacts:
    goals: tuple[ParsedGoal, ...]
    transformations: tuple[ParsedTransformation, ...]
    solver_inputs: tuple[ParsedSolverInput, ...]
    issues: tuple[ParserIssue, ...]
    proof_mode: str | None
    cache_used: bool | None
    calibration: ParsedCalibration | None
    outcome_mapping_version: str
    category_mapping_version: str


def _safe_path(value: str) -> str:
    pure = PurePosixPath(value.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"source path is not repository-relative: {value!r}")
    return pure.as_posix()


def _category(label: str | None, mappings: ParserMappings) -> GoalCategory:
    text = label or ""
    matches = {
        kind
        for token, kind in mappings.category_map
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text, re.IGNORECASE)
    }
    return next(iter(matches)) if len(matches) == 1 else GoalCategory.UNCATEGORIZED


def _empty(mappings: ParserMappings, *issues: ParserIssue) -> ParsedCreusotArtifacts:
    return ParsedCreusotArtifacts((), (), (), tuple(issues), None, None, None, mappings.outcome_mapping_version, mappings.category_mapping_version)


def parse_coma(payload: str | bytes, *, artifact: str = "output.coma", mappings: ParserMappings = ParserMappings()) -> ParsedCreusotArtifacts:
    """Parse root declarations and versioned location metadata from Coma.

    Coma's declaration is authoritative for goal existence.  Creusot releases do
    not promise a stable source-location syntax, so the pinned capture adapter
    adds ``scbench-goal`` comments while preserving the original declaration.
    A marker without a declaration, or a declaration without pinned-version
    location metadata, is retained as a collection issue rather than guessed.
    """

    text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    issues: list[ParserIssue] = []
    marker = re.compile(r"\(\*\s*scbench-goal\s+(?P<body>.*?)\s*\*\)")
    fields_pattern = re.compile(r"(?P<key>id|file|line|column|label)=\"(?P<quoted>[^\"]*)\"|(?P<key2>id|file|line|column|label)=(?P<plain>[^\s]+)")
    metadata: dict[str, tuple[SourceLocation, str | None]] = {}
    for number, line in enumerate(text.splitlines(), 1):
        match = marker.search(line)
        if not match:
            continue
        fields: dict[str, str] = {}
        for item in fields_pattern.finditer(match.group("body")):
            fields[item.group("key") or item.group("key2")] = item.group("quoted") if item.group("key") else item.group("plain")
        try:
            goal_id = fields["id"]
            path = _safe_path(fields["file"])
            source_line = int(fields["line"])
            if source_line < 1:
                raise ValueError("line must be positive")
            column = int(fields["column"]) if "column" in fields else None
            if column is not None and column < 1:
                raise ValueError("column must be positive")
            if goal_id in metadata:
                raise ValueError(f"duplicate goal metadata {goal_id!r}")
            metadata[goal_id] = (
                SourceLocation(repo_path=path, line=source_line, column=column),
                fields.get("label"),
            )
        except (KeyError, ValueError) as error:
            issues.append(ParserIssue(artifact, "malformed-coma-goal", f"line {number}: {error}"))

    # This deliberately recognizes declarations rather than treating comments as
    # goals.  The permissive prefix covers the declaration shape emitted by the
    # pinned Coma/Why3 family while the fixture suite remains the schema oracle.
    declaration = re.compile(r"(?m)^\s*(?:axiom\s+)?goal\s+(?P<id>[A-Za-z_][A-Za-z0-9_'.:-]*)\b")
    declared = [match.group("id") for match in declaration.finditer(text)]
    goals: list[ParsedGoal] = []

    # Creusot v0.16.0 emits root obligations inside Coma function bodies rather
    # than top-level ``goal`` declarations. Source spans are declared once and
    # referenced by each ``[@expl:...]`` obligation. Accept only this observed
    # shape and normalize the worker's fixed /work prefix.
    if not declared and not metadata:
        span_pattern = re.compile(
            r'^\s*let%span\s+(?P<id>[A-Za-z_][A-Za-z0-9_\']*)\s*=\s*"(?P<path>[^"]+)"\s+'
            r'(?P<line>[0-9]+)\s+(?P<column>[0-9]+)\s+[0-9]+\s+[0-9]+',
            re.MULTILINE,
        )
        spans: dict[str, SourceLocation] = {}
        for item in span_pattern.finditer(text):
            raw_path = item.group("path").replace("\\", "/")
            relative_path = raw_path.removeprefix("/work/")
            try:
                spans[item.group("id")] = SourceLocation(
                    repo_path=_safe_path(relative_path),
                    line=int(item.group("line")),
                    column=int(item.group("column")) + 1,
                )
            except ValueError as error:
                issues.append(ParserIssue(artifact, "unsafe-source-path", str(error)))
        function_pattern = re.compile(r'^\s*let\s+(?P<name>[A-Za-z_][A-Za-z0-9_\']*)\b', re.M)
        obligation_pattern = re.compile(
            r'\[@expl:(?P<label>[^\]]+)\]\s+\[%#(?P<span>[A-Za-z_][A-Za-z0-9_\']*)\]'
        )
        functions = list(function_pattern.finditer(text))
        counts: dict[tuple[str, str], int] = {}
        for item in obligation_pattern.finditer(text):
            preceding = [function for function in functions if function.start() < item.start()]
            function_name = preceding[-1].group("name") if preceding else "coma"
            label = item.group("label").strip()
            key = (function_name, label)
            counts[key] = counts.get(key, 0) + 1
            goal_id = f"{function_name}.{re.sub(r'[^A-Za-z0-9]+', '-', label).strip('-').lower()}.{counts[key]}"
            location = spans.get(item.group("span"))
            if location is None:
                issues.append(ParserIssue(
                    artifact,
                    "coma-goal-location-unavailable",
                    "v0.16.0 obligation references an unknown span",
                    goal_id,
                ))
                continue
            goals.append(ParsedGoal(
                goal_id=goal_id,
                location=location,
                label=label,
                raw_status=None,
                outcome=None,
                category=_category(label, mappings),
                cache_origin="undetermined",
                attempts=(),
                source_artifacts=(artifact,),
            ))
        if goals:
            return ParsedCreusotArtifacts(
                tuple(goals), (), (), tuple(issues), None, None, None,
                mappings.outcome_mapping_version, mappings.category_mapping_version,
            )

    for goal_id in declared:
        located = metadata.get(goal_id)
        if located is None:
            issues.append(ParserIssue(
                artifact, "coma-goal-location-unavailable",
                "declared root goal lacks pinned-version source metadata", goal_id,
            ))
            continue
        location, label = located
        goals.append(ParsedGoal(
            goal_id=goal_id, location=location, label=label, raw_status=None,
            outcome=None, category=_category(label, mappings),
            cache_origin="undetermined", attempts=(), source_artifacts=(artifact,),
        ))
    for goal_id in sorted(set(metadata) - set(declared)):
        issues.append(ParserIssue(
            artifact, "coma-metadata-without-goal",
            "root-goal metadata has no matching Coma goal declaration", goal_id,
        ))
    if not declared:
        issues.append(ParserIssue(artifact, "malformed-coma", "no Coma goal declarations were found"))
    elif not goals and not issues:
        issues.append(ParserIssue(artifact, "coma-goal-map-unavailable", "no roots had usable source metadata"))
    return ParsedCreusotArtifacts(tuple(goals), (), (), tuple(issues), None, None, None, mappings.outcome_mapping_version, mappings.category_mapping_version)


def parse_proof_json(payload: str | bytes, *, artifact: str = "proof.json", mappings: ParserMappings = ParserMappings()) -> ParsedCreusotArtifacts:
    raw = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        return _empty(mappings, ParserIssue(artifact, "malformed-proof-json", str(error)))
    if not isinstance(document, dict) or not isinstance(document.get("goals"), list):
        return _empty(mappings, ParserIssue(artifact, "malformed-proof-json", "expected an object with a goals array"))
    mode = document.get("mode")
    if mode not in {"update", "fresh", "replay"}:
        mode_issue = ParserIssue(artifact, "unknown-proof-mode", f"unknown proof.json mode {mode!r}")
    else:
        mode_issue = None
    cache = document.get("cache")
    cache_used = cache.get("used") if isinstance(cache, dict) and isinstance(cache.get("used"), bool) else None
    issues = [mode_issue] if mode_issue else []
    if cache is not None and cache_used is None:
        issues.append(ParserIssue(artifact, "malformed-cache-evidence", "cache.used must be boolean"))
    calibration_raw = document.get("calibration")
    calibration = None
    if isinstance(calibration_raw, dict):
        calibration = ParsedCalibration(
            str(calibration_raw.get("hash")) if calibration_raw.get("hash") else None,
            str(calibration_raw.get("local_velocity")) if calibration_raw.get("local_velocity") is not None else None,
            str(calibration_raw.get("reference_velocity")) if calibration_raw.get("reference_velocity") is not None else None,
        )
        try:
            if calibration.calibration_hash is not None and not re.fullmatch(r"[0-9a-f]{64}", calibration.calibration_hash):
                raise ValueError("calibration hash is not lowercase SHA-256")
            for name, value in (("local_velocity", calibration.local_velocity), ("reference_velocity", calibration.reference_velocity)):
                if value is not None and float(value) <= 0:
                    raise ValueError(f"{name} must be positive")
        except ValueError as error:
            issues.append(ParserIssue(artifact, "malformed-calibration", str(error)))
    elif calibration_raw is not None:
        issues.append(ParserIssue(artifact, "malformed-calibration", "calibration must be an object"))
    goals: list[ParsedGoal] = []
    transformations: list[ParsedTransformation] = []
    seen_goal_ids: set[str] = set()
    for index, item in enumerate(document["goals"]):
        if not isinstance(item, dict):
            issues.append(ParserIssue(artifact, "malformed-proof-goal", f"goal {index} is not an object"))
            continue
        try:
            goal_id = str(item["id"])
            if not goal_id or goal_id in seen_goal_ids:
                raise ValueError("goal id is empty or duplicated")
            path = _safe_path(str(item["file"]))
            line = int(item["line"])
            column = int(item["column"]) if item.get("column") is not None else None
            if line < 1 or (column is not None and column < 1):
                raise ValueError("line and column must be positive")
            seen_goal_ids.add(goal_id)
        except (KeyError, TypeError, ValueError) as error:
            issues.append(ParserIssue(artifact, "malformed-proof-goal", f"goal {index}: {error}"))
            continue
        raw_status = str(item.get("status", "")).casefold() or None
        outcome = mappings.outcome_map.get(raw_status) if raw_status else None
        if raw_status and outcome is None:
            issues.append(ParserIssue(artifact, "unknown-goal-status", f"unmapped status {raw_status!r}", goal_id))
        attempts: list[ParsedAttempt] = []
        rounds = item.get("rounds", [])
        if not isinstance(rounds, list):
            issues.append(ParserIssue(artifact, "malformed-rounds", "rounds must be an array", goal_id))
            rounds = []
        for round_position, round_item in enumerate(rounds):
            if not isinstance(round_item, dict):
                issues.append(ParserIssue(artifact, "malformed-round", f"round {round_position} is not an object", goal_id))
                continue
            try:
                round_index = int(round_item.get("round", round_position))
                if round_index < 0:
                    raise ValueError("round index must be nonnegative")
            except (TypeError, ValueError) as error:
                issues.append(ParserIssue(artifact, "malformed-round-index", str(error), goal_id))
                continue
            tactic = round_item.get("tactic")
            if tactic is not None and not isinstance(tactic, str):
                issues.append(ParserIssue(artifact, "malformed-tactic", "tactic must be a string", goal_id))
                tactic = None
            if tactic:
                transformations.append(ParsedTransformation(goal_id, str(tactic), "automatic-strategy", round_index))
            declared = round_item.get("limit_ms")
            effective = round_item.get("effective_limit_ms", declared)
            round_attempts = round_item.get("attempts", [])
            if not isinstance(round_attempts, list):
                issues.append(ParserIssue(artifact, "malformed-attempts", "attempts must be an array", goal_id))
                continue
            for attempt_position, attempt in enumerate(round_attempts):
                if not isinstance(attempt, dict):
                    issues.append(ParserIssue(artifact, "malformed-attempt", f"attempt {attempt_position} is not an object", goal_id))
                    continue
                status = str(attempt.get("status", "")).casefold()
                solver = str(attempt["solver"]) if attempt.get("solver") else None
                attempt_id = str(attempt.get("id") or f"{goal_id}:r{round_index}:a{attempt_position}")
                result = mappings.attempt_map.get(status)
                if not status or result is None:
                    issues.append(ParserIssue(artifact, "unknown-attempt-status", f"unmapped status {status!r}", attempt_id))
                try:
                    time_ms = int(attempt["time_ms"]) if attempt.get("time_ms") is not None else None
                    declared_ms = int(declared) if declared is not None else None
                    effective_ms = int(effective) if effective is not None else None
                    if any(value is not None and value < 0 for value in (time_ms, declared_ms, effective_ms)):
                        raise ValueError("timings and limits must be nonnegative")
                except (TypeError, ValueError) as error:
                    issues.append(ParserIssue(artifact, "malformed-timing", str(error), attempt_id))
                    time_ms = declared_ms = effective_ms = None
                attempts.append(ParsedAttempt(attempt_id, goal_id, solver, status or "missing", result, time_ms, round_index, declared_ms, effective_ms))
        label = str(item["label"]) if item.get("label") is not None else None
        goals.append(ParsedGoal(
            goal_id=goal_id, location=SourceLocation(repo_path=path, line=line, column=column),
            label=label, raw_status=raw_status, outcome=outcome, category=_category(label, mappings),
            cache_origin="cache" if item.get("cached") is True else "computed",
            attempts=tuple(attempts), source_artifacts=(artifact,),
        ))
    return ParsedCreusotArtifacts(tuple(goals), tuple(transformations), (), tuple(issues), mode if isinstance(mode, str) else None, cache_used, calibration, mappings.outcome_mapping_version, mappings.category_mapping_version)


def parse_why3_session(payload: str | bytes, *, artifact: str = "why3session.xml", mappings: ParserMappings = ParserMappings()) -> tuple[tuple[ParsedAttempt, ...], tuple[ParsedTransformation, ...], tuple[ParserIssue, ...]]:
    try:
        root = ET.fromstring(payload if isinstance(payload, bytes) else payload.encode())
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
            issues.append(ParserIssue(artifact, "session-goal-without-id", "goal has no id"))
            continue
        for node in goal.iter():
            tag = node.tag.rsplit("}", 1)[-1]
            if tag in {"proof", "proof_attempt", "prover"}:
                status = (node.attrib.get("status") or node.attrib.get("result") or "").casefold()
                attempt_id = node.attrib.get("id") or f"{goal_id}:session:{len(attempts)}"
                time_ms = None
                try:
                    if node.attrib.get("time") is not None:
                        time_ms = round(float(node.attrib["time"]) * 1000)
                except ValueError:
                    issues.append(ParserIssue(artifact, "malformed-time", node.attrib["time"], attempt_id))
                attempts.append(ParsedAttempt(attempt_id, goal_id, node.attrib.get("prover") or node.attrib.get("name"), status or "missing", mappings.attempt_map.get(status), time_ms, -1, None, None))
            elif tag in {"transf", "transformation"} and node.attrib.get("name"):
                transformations.append(ParsedTransformation(goal_id, node.attrib["name"], node.attrib.get("origin", "unclassified"), -1))
    return tuple(attempts), tuple(transformations), tuple(issues)


def discover_solver_inputs(root: str | Path) -> tuple[tuple[ParsedSolverInput, ...], tuple[ParserIssue, ...]]:
    base = Path(root)
    inputs: list[ParsedSolverInput] = []
    issues: list[ParserIssue] = []
    for path in sorted(item for item in base.rglob("*") if item.is_file() and item.suffix.casefold() in {".smt2", ".ae", ".why"}):
        payload = path.read_bytes()
        relative = path.relative_to(base).as_posix()
        metadata_path = path.with_name(path.name + ".json")
        metadata: dict[str, Any] = {}
        try:
            loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("metadata must be an object")
            metadata = loaded
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
            issues.append(ParserIssue(relative, "missing-or-malformed-solver-input-metadata", str(error)))
        sent = metadata.get("sent_to_solver") if isinstance(metadata.get("sent_to_solver"), bool) else None
        if sent is not True:
            issues.append(ParserIssue(relative, "solver-input-not-proven-sent", "capture lacks positive sent_to_solver evidence"))
        language = {".smt2": "SMT-LIB 2", ".ae": "Alt-Ergo", ".why": "Why3"}[path.suffix.casefold()]
        inputs.append(ParsedSolverInput(relative, language, len(payload), hashlib.sha256(payload).hexdigest(), metadata.get("goal_id"), metadata.get("solver"), metadata.get("attempt_id"), sent))
    return tuple(inputs), tuple(issues)


def merge_artifacts(parts: Sequence[ParsedCreusotArtifacts], session_attempts: Sequence[ParsedAttempt] = (), session_transformations: Sequence[ParsedTransformation] = (), solver_inputs: Sequence[ParsedSolverInput] = ()) -> ParsedCreusotArtifacts:
    goals: dict[str, ParsedGoal] = {}
    transformations: list[ParsedTransformation] = list(session_transformations)
    issues: list[ParserIssue] = []
    mode = None
    cache_used = None
    calibration = None
    outcome_version = category_version = "unknown"
    for part in parts:
        outcome_version, category_version = part.outcome_mapping_version, part.category_mapping_version
        mode = part.proof_mode or mode
        cache_used = part.cache_used if part.cache_used is not None else cache_used
        calibration = part.calibration or calibration
        transformations.extend(part.transformations)
        issues.extend(part.issues)
        for goal in part.goals:
            prior = goals.get(goal.goal_id)
            if prior is None:
                goals[goal.goal_id] = goal
            else:
                attempts = (*prior.attempts, *goal.attempts)
                goals[goal.goal_id] = replace(goal, attempts=attempts, source_artifacts=tuple(dict.fromkeys((*prior.source_artifacts, *goal.source_artifacts))))
    for goal_id, goal in tuple(goals.items()):
        attempts = [*goal.attempts, *(item for item in session_attempts if item.goal_id == goal_id)]
        updated: list[ParsedAttempt] = []
        for attempt in attempts:
            capture = next((item for item in solver_inputs if item.goal_id == goal_id and (item.attempt_id == attempt.attempt_id or item.solver == attempt.solver)), None)
            updated.append(replace(attempt, solver_input=capture))
        goals[goal_id] = replace(goal, attempts=tuple(updated))
    linked = {attempt.solver_input.path for goal in goals.values() for attempt in goal.attempts if attempt.solver_input}
    for solver_input in solver_inputs:
        if solver_input.path not in linked:
            issues.append(ParserIssue(solver_input.path, "unlinked-solver-input", "Solver Input does not match a root goal attempt", solver_input.goal_id))
    return ParsedCreusotArtifacts(tuple(goals.values()), tuple(transformations), tuple(solver_inputs), tuple(issues), mode, cache_used, calibration, outcome_version, category_version)
