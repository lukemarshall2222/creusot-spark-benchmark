"""Generate the frozen Task 6 Track 5 and Track 6 source plans.

This script writes policy and patch-scaffold metadata only. It never executes a
mutation, maintenance change, verifier, compiler, container build, or study run.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from scbench.core import canonical_payload_bytes
from scbench.study.corpus import TRACK5_TASKS, TRACK6_CHANGES

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("gnatprove", "creusot")
CONDITIONS = ("controlled", "out-of-the-box")


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_payload_bytes(value))


def write_text(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = text.encode("utf-8")
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def source_map(task_id: str, tool: str) -> dict[str, object]:
    track = task_id[1]
    root = f"study/corpus/track{track}/{task_id}"
    if tool == "gnatprove":
        return {
            "solution_root": f"{root}/spark",
            "declaration_globs": ["src/*.ads", "src/*.adb"],
            "identifier_roles": ["local-variable", "formal-parameter", "loop-index"],
            "assertion_roles": ["pragma Assert", "pragma Loop_Invariant"],
            "query_symbol_source": "GNATprove-generated Why3 session",
        }
    return {
        "solution_root": f"{root}/creusot",
        "declaration_globs": ["src/*.rs"],
        "identifier_roles": ["local-variable", "formal-parameter", "loop-index"],
        "assertion_roles": ["proof_assert", "invariant"],
        "query_symbol_source": "Creusot-generated Coma/Why3find artifacts",
    }


def build_track5() -> dict[str, object]:
    tasks = []
    for task_id in TRACK5_TASKS:
        tools = {}
        for tool in TOOLS:
            query_supported = tool == "gnatprove"
            solver_supported = tool == "gnatprove"
            tools[tool] = {
                "source_map": source_map(task_id, tool),
                "applicability": {
                    "source_identifier_renames": {"configured": 3, "disposition": "applicable"},
                    "declaration_reorders": {"configured": 3, "disposition": "applicable"},
                    "query_symbol_renames": {
                        "configured": 3,
                        "disposition": "applicable" if query_supported else "not-applicable-capability",
                        "evidence_refs": ["study/real-tools/capability-matrix.json"],
                    },
                    "assertion_shuffles": {"configured": 3, "disposition": "applicable"},
                    "solver_seeds": {
                        "configured": 5,
                        "disposition": "applicable" if solver_supported else "not-applicable-capability",
                        "evidence_refs": ["study/real-tools/capability-matrix.json"],
                    },
                    "alternative_solver_versions": {
                        "configured": 1,
                        "disposition": "requires-compatible-pinned-alternative",
                        "evidence_refs": ["study/releases/release-lock.json"],
                    },
                },
            }
        tasks.append({"task_id": task_id, "conditions": list(CONDITIONS), "tools": tools})
    return {
        "schema_version": "study-track5-stability-plan-v1",
        "task_ids": list(TRACK5_TASKS),
        "conditions": list(CONDITIONS),
        "frozen_mutation_policy": {
            "source_identifier_renames": 3,
            "declaration_reorders": 3,
            "query_symbol_renames": 3,
            "assertion_shuffles": 3,
            "solver_seeds": 5,
            "alternative_solver_versions": 1,
            "configured_total_before_not_applicable_filtering": 18,
            "execution_state": "not-executed-task6-plan-only",
        },
        "tasks": tasks,
    }


def patch_text(task_id: str, change_id: str, statement: str, tool: str) -> str:
    language = "SPARK Ada" if tool == "gnatprove" else "safe Rust with Creusot contracts"
    return (
        f"Change: {change_id}\n"
        f"Task: {task_id}\n"
        f"Tool representation: {tool}\n"
        f"Language: {language}\n"
        f"Tool-neutral requirement: {statement}\n"
        "Patch boundary: update the reference operation, numbered Tool contract, clause map, "
        "shared positive vectors, clause-targeted wrong implementation, and affected workload input.\n"
        "Sequencing: apply to the immediately preceding approved task version.\n"
        "Verification: automatic proof and shared deterministic vectors; no interactive proof or escape hatch.\n"
    )


def build_track6() -> dict[str, object]:
    tasks: dict[str, object] = {}
    for task_id, definitions in TRACK6_CHANGES.items():
        changes = []
        for order, (change_id, slug, statement) in enumerate(definitions, 1):
            tool_patches = {}
            for tool in TOOLS:
                relative = f"study/track6/{task_id}/change-{order:02d}-{slug}/{tool}.patch-plan.txt"
                digest = write_text(ROOT / relative, patch_text(task_id, change_id, statement, tool))
                tool_patches[tool] = {"path": relative, "sha256": digest, "state": "frozen-scaffold-not-applied"}
            changes.append({
                "order": order,
                "change_id": change_id,
                "slug": slug,
                "statement": statement,
                "conditions": list(CONDITIONS),
                "tool_patches": tool_patches,
                "required_updates": ["neutral-clauses", "tool-contract", "clause-map", "positive-vectors", "negative-mutants", "workload-if-affected"],
                "metrics": ["broken-goals", "new-goals", "removed-goals", "line-class-additions", "line-class-deletions", "specification-hash-change"],
            })
        tasks[task_id] = {"changes": changes}
    return {
        "schema_version": "study-track6-maintenance-plan-v1",
        "task_ids": list(TRACK6_CHANGES),
        "conditions": list(CONDITIONS),
        "same_tool_neutral_sequence_for_both_tools": True,
        "execution_state": "not-executed-task6-plan-only",
        "tasks": tasks,
    }


def main() -> None:
    write_json(ROOT / "study/track5/stability-plan.json", build_track5())
    write_json(ROOT / "study/track6/maintenance-plan.json", build_track6())


if __name__ == "__main__":
    main()
