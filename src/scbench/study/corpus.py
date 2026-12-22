"""Frozen Task 6 corpus, stability-plan, and maintenance-plan validation."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ruamel.yaml import YAML

from scbench.core import canonical_payload_bytes

BASE_TASKS = (
    "T1-BINARY-SEARCH", "T1-INSERTION-SORT", "T1-BINARY-HEAP", "T1-EUCLIDEAN-GCD",
    "T2-LIST-REVERSE", "T2-BST-INSERT", "T2-MUTATE-WHILE-ITERATING",
    "T2-RETURN-MUTABLE-REFERENCE", "T2-DOUBLY-LINKED-LIST",
    "T3-FIELD-CARRY-NORMALIZE", "T3-SHA256-ROUND", "T3-CHACHA20-QUARTER-ROUND",
    "T3-BOUNDED-INTEGER-PARSE", "T4-MESSAGE-DECODER", "T4-RING-BUFFER",
    "T7-BOUNDED-PRODUCER-CONSUMER-QUEUE", "T7-SHARED-COUNTER",
)
TRACK5_TASKS = (
    "T1-BINARY-SEARCH", "T1-INSERTION-SORT", "T2-LIST-REVERSE", "T2-BST-INSERT",
    "T3-SHA256-ROUND", "T3-CHACHA20-QUARTER-ROUND", "T4-MESSAGE-DECODER", "T4-RING-BUFFER",
)
TRACK6_CHANGES = {
    "T1-BINARY-SEARCH": (
        ("CR-BS-FIRST", "first-occurrence", "Return the first matching index when duplicates exist."),
        ("CR-BS-INSERTION", "insertion-point", "Return a tagged insertion point when the value is absent."),
        ("CR-BS-SUBRANGE", "bounded-subrange", "Search only a validated half-open bounded subrange."),
    ),
    "T2-BST-INSERT": (
        ("CR-BST-REJECT-DUP", "reject-duplicates", "Reject duplicate keys without changing the tree."),
        ("CR-BST-UPDATE", "update-value", "Update the value associated with an existing key."),
        ("CR-BST-MEMBER", "membership-contract", "Add and use a membership-query contract in insertion."),
    ),
    "T3-BOUNDED-INTEGER-PARSE": (
        ("CR-PARSE-PLUS", "leading-plus", "Permit one leading plus sign."),
        ("CR-PARSE-HEX", "hexadecimal-mode", "Add explicit hexadecimal parsing mode."),
        ("CR-PARSE-UNDERSCORE", "underscore-placement", "Permit underscore separators only between digits."),
    ),
    "T4-RING-BUFFER": (
        ("CR-RING-PEEK", "peek", "Add a non-removing peek operation."),
        ("CR-RING-BULK", "bulk-enqueue", "Add atomic bounded bulk enqueue."),
        ("CR-RING-OVERWRITE", "overwrite-on-full", "Add configured overwrite-on-full behavior."),
    ),
}
TRACK_BY_PREFIX = {"T1": 1, "T2": 2, "T3": 3, "T4": 4, "T7": 7}
TOOLS = ("gnatprove", "creusot")
FORBIDDEN_SOURCE = re.compile(r"\b(?:todo|placeholder|unsafe|assume|admit|trusted)\b", re.IGNORECASE)
CLAUSE = re.compile(r"^- \*\*([A-Z0-9-]+) \(([^)]+)\):\*\*", re.MULTILINE)


@dataclass(frozen=True)
class TaskValidation:
    task_id: str
    root: Path
    manifest_hash: str
    executable_lines: dict[str, int]
    mutant_counts: dict[str, int]
    dispositions: dict[str, str]


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_hash(value: Any) -> str:
    return sha256_bytes(canonical_payload_bytes(value))


def _yaml(path: Path) -> dict[str, Any]:
    value = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"expected mapping in {path}")
    return value


def _portable(relative: str) -> bool:
    path = PurePosixPath(relative)
    return not path.is_absolute() and ".." not in path.parts and "\\" not in relative


def _executable_lines(path: Path) -> int:
    count = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("--", "//", "#")):
            continue
        count += 1
    return count


def task_root(corpus_root: Path, task_id: str) -> Path:
    return corpus_root / f"track{TRACK_BY_PREFIX[task_id[:2]]}" / task_id


def validate_task(corpus_root: Path, task_id: str) -> TaskValidation:
    root = task_root(corpus_root, task_id)
    if task_id == "T1-BINARY-SEARCH":
        # Task 5 is already frozen under the v1 schema and must not be silently
        # rewritten by corpus expansion. Its dedicated validator preserves that
        # immutable association while the corpus index can include it.
        from scbench.study.vertical_slice import validate_corpus_manifest

        validate_corpus_manifest(root)
        manifest = json.loads((root / "manifest.json").read_bytes())
        counts = {tool: sum(item.get("tool") == tool for item in manifest["mutants"]) for tool in TOOLS}
        return TaskValidation(
            task_id,
            root,
            sha256_file(root / "manifest.json"),
            {"gnatprove": 0, "creusot": 0},
            counts,
            {"gnatprove": "expressible", "creusot": "expressible"},
        )
    task = _yaml(root / "task.yaml")
    if task.get("schema_version") != "study-corpus-task-v1" or task.get("task_id") != task_id:
        raise ValueError(f"{task_id}: invalid task identity")
    expected_track = TRACK_BY_PREFIX[task_id[:2]]
    if task.get("track") != expected_track:
        raise ValueError(f"{task_id}: track mismatch")
    levels = tuple(task.get("property_levels", ()))
    if expected_track == 3 and levels != ("aorte", "functional-correctness"):
        raise ValueError(f"{task_id}: Track 3 requires separate AoRTE and functional-correctness levels")
    if expected_track == 4 and levels != ("aorte",):
        raise ValueError(f"{task_id}: Track 4 permits only AoRTE")

    neutral = (root / "neutral.md").read_text(encoding="utf-8")
    clauses = {match.group(1): match.group(2) for match in CLAUSE.finditer(neutral)}
    if len(clauses) < 3:
        raise ValueError(f"{task_id}: fewer than three numbered neutral clauses")
    mapping = _yaml(root / "clause-map.yaml")
    entries = mapping.get("entries", [])
    mapped = [entry.get("neutral_clause_id") for entry in entries]
    if len(mapped) != len(set(mapped)) or set(mapped) != set(clauses):
        raise ValueError(f"{task_id}: Clause_Map is not a total one-to-one neutral mapping")
    for entry in entries:
        if not entry.get("spark_clause_ids") or not entry.get("creusot_clause_ids"):
            raise ValueError(f"{task_id}: empty per-Tool clause mapping")
    functional = {entry["neutral_clause_id"] for entry in entries if entry.get("kind") == "functional"}

    expressibility = json.loads((root / "expressibility/records.json").read_bytes())
    records = {record["tool"]: record for record in expressibility.get("records", [])}
    if set(records) != set(TOOLS):
        raise ValueError(f"{task_id}: both Tool expressibility records are required")
    dispositions = {tool: str(records[tool]["disposition"]) for tool in TOOLS}
    for tool, record in records.items():
        if not record.get("tool_version") or not record.get("construct") or not record.get("evidence_refs"):
            raise ValueError(f"{task_id}: {tool} expressibility lacks version, construct, or real evidence")
        if record["disposition"] not in {"expressible", "partially-expressible", "not-expressible", "unsupported-capability"}:
            raise ValueError(f"{task_id}: unknown expressibility disposition")

    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get("schema_version") != "study-corpus-task-v2" or manifest.get("task_id") != task_id:
        raise ValueError(f"{task_id}: invalid manifest identity")
    required_roles = {
        "task", "neutral", "clause-map", "vectors", "workload", "baseline-source",
        "expressibility", "build-metadata", "spark-project", "spark-spec", "spark-body",
        "spark-vector-checks", "creusot-manifest", "creusot-library", "creusot-driver",
    }
    files = manifest.get("files", {})
    if not required_roles.issubset(files):
        raise ValueError(f"{task_id}: manifest roles missing: {sorted(required_roles - set(files))}")
    for role, item in files.items():
        relative = item.get("path", "")
        if not _portable(relative):
            raise ValueError(f"{task_id}: nonportable path for {role}")
        path = root / relative
        if not path.is_file() or sha256_file(path) != item.get("sha256"):
            raise ValueError(f"{task_id}: missing or changed {role}")
        if role in {"spark-spec", "spark-body", "spark-vector-checks", "creusot-library", "creusot-driver", "baseline-source"}:
            hit = FORBIDDEN_SOURCE.search(path.read_text(encoding="utf-8", errors="ignore"))
            if hit:
                raise ValueError(f"{task_id}: forbidden source marker {hit.group(0)!r} in {role}")

    mutants = manifest.get("mutants", [])
    counts = {tool: sum(item.get("tool") == tool for item in mutants) for tool in TOOLS}
    for item in mutants:
        relative = item.get("path", "")
        path = root / relative
        if not _portable(relative) or not path.is_file() or sha256_file(path) != item.get("sha256"):
            raise ValueError(f"{task_id}: invalid mutant {item.get('id')}")
    for tool in TOOLS:
        covered = {item["clause_id"] for item in mutants if item["tool"] == tool}
        non_applicable = set(records[tool].get("not_applicable_functional_clauses", ()))
        if covered | non_applicable != functional or covered & non_applicable:
            raise ValueError(f"{task_id}: {tool} mutant coverage/dispositions are not total")

    line_counts = {
        "gnatprove": sum(_executable_lines(root / item["path"]) for role, item in files.items() if role.startswith("spark-") and item["path"].endswith((".ads", ".adb"))),
        "creusot": sum(_executable_lines(root / item["path"]) for role, item in files.items() if role.startswith("creusot-") and item["path"].endswith(".rs")),
    }
    if expected_track == 4:
        for tool, count in line_counts.items():
            if not 1_000 <= count <= 3_000:
                raise ValueError(f"{task_id}: {tool} executable line count {count} outside 1000..3000")
    return TaskValidation(task_id, root, sha256_file(manifest_path), line_counts, counts, dispositions)


def validate_track5_plan(path: Path) -> dict[str, Any]:
    plan = json.loads(path.read_bytes())
    if tuple(plan.get("task_ids", ())) != TRACK5_TASKS:
        raise ValueError("Track 5 exact ordered input set changed")
    policy = plan.get("frozen_mutation_policy", {})
    counts = tuple(policy.get(name) for name in ("source_identifier_renames", "declaration_reorders", "query_symbol_renames", "assertion_shuffles", "solver_seeds", "alternative_solver_versions"))
    if counts != (3, 3, 3, 3, 5, 1) or sum(counts) != 18:
        raise ValueError("Track 5 frozen policy must contain exactly 18 mutations")
    for task in plan.get("tasks", []):
        if set(task.get("tools", {})) != set(TOOLS):
            raise ValueError("Track 5 requires both Tool source/applicability maps")
    return plan


def validate_track6_plan(path: Path) -> dict[str, Any]:
    plan = json.loads(path.read_bytes())
    if tuple(plan.get("task_ids", ())) != tuple(TRACK6_CHANGES):
        raise ValueError("Track 6 exact ordered input set changed")
    if "repair_time" in json.dumps(plan).lower() or "elapsed" in json.dumps(plan).lower():
        raise ValueError("Track 6 plan must not contain repair timing fields")
    for task_id, expected in TRACK6_CHANGES.items():
        changes = plan["tasks"][task_id]["changes"]
        if tuple((item["change_id"], item["slug"], item["statement"]) for item in changes) != expected:
            raise ValueError(f"{task_id}: ordered change series changed")
        for item in changes:
            if set(item.get("tool_patches", {})) != set(TOOLS):
                raise ValueError(f"{item['change_id']}: both Tool patch scaffolds are required")
    return plan


def validate_corpus(corpus_root: Path, track5_path: Path, track6_path: Path) -> tuple[TaskValidation, ...]:
    results = tuple(validate_task(corpus_root, task_id) for task_id in BASE_TASKS)
    validate_track5_plan(track5_path)
    validate_track6_plan(track6_path)
    return results


def build_corpus_index(results: tuple[TaskValidation, ...], track5_path: Path, track6_path: Path) -> dict[str, Any]:
    value = {
        "schema_version": "study-corpus-index-v1",
        "base_task_ids": list(BASE_TASKS),
        "tasks": [
            {
                "task_id": item.task_id,
                "manifest_path": item.root.joinpath("manifest.json").as_posix(),
                "manifest_sha256": item.manifest_hash,
                "executable_lines": item.executable_lines,
                "mutant_counts": item.mutant_counts,
                "expressibility": item.dispositions,
            }
            for item in results
        ],
        "track5_plan": {"path": track5_path.as_posix(), "sha256": sha256_file(track5_path)},
        "track6_plan": {"path": track6_path.as_posix(), "sha256": sha256_file(track6_path)},
    }
    value["content_hash"] = canonical_hash(value)
    return value
