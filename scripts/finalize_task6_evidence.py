"""Freeze Task 6 targeted real-run outcomes and raw process artifacts."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from scbench.core import canonical_payload_bytes
from scbench.study.corpus import BASE_TASKS, sha256_file, validate_corpus
from scbench.study.task4_probe import CREUSOT_DIGEST, GNATPROVE_DIGEST
from scbench.study.task6_probe import SCENARIOS

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "study/corpus-evidence"
RESULTS = EVIDENCE / "worker-results"
OBJECTS = ROOT / "study/real-tools/worker/objects/sha256"
RAW = EVIDENCE / "raw"


def write_json(path: Path, value: object) -> str:
    payload = canonical_payload_bytes(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    path.with_name(f"{path.stem}.{digest}{path.suffix}").write_bytes(payload)
    return digest


def main() -> None:
    validations = validate_corpus(
        ROOT / "study/corpus",
        ROOT / "study/track5/stability-plan.json",
        ROOT / "study/track6/maintenance-plan.json",
    )
    real_results = []
    for scenario in SCENARIOS:
        result_path = RESULTS / f"{scenario.scenario_id}.json"
        result = json.loads(result_path.read_bytes())
        plan_source = ROOT / "study/real-tools/worker/plans" / f"{scenario.scenario_id}.{result['plan_hash']}.json"
        plan_destination = EVIDENCE / "immutable-plans" / plan_source.name
        plan_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(plan_source, plan_destination)
        raw_objects = []
        role_counts: dict[str, int] = {}
        for item in result["evidence_manifest"]["output_objects"]:
            if item["role"] not in {"process-stdout", "process-stderr"}:
                continue
            role_counts[item["role"]] = role_counts.get(item["role"], 0) + 1
            suffix = role_counts[item["role"]]
            source = OBJECTS / item["content_hash"]["hex"]
            destination = RAW / scenario.scenario_id / f"{item['role']}-{suffix}.txt"
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            raw_objects.append({
                "role": item["role"],
                "path": destination.relative_to(ROOT).as_posix(),
                "sha256": sha256_file(destination),
                "size": destination.stat().st_size,
            })
        real_results.append({
            "scenario_id": scenario.scenario_id,
            "task_id": scenario.task_id,
            "tool": scenario.tool,
            "operation": scenario.operation,
            "status": result["status"],
            "plan_hash": result["plan_hash"],
            "plan_ref": plan_destination.relative_to(ROOT).as_posix(),
            "plan_sha256": sha256_file(plan_destination),
            "worker_execution_id": result["worker_execution_id"],
            "worker_identity": result["worker_identity"],
            "evidence_manifest_hash": result["evidence_manifest_hash"],
            "result_ref": result_path.relative_to(ROOT).as_posix(),
            "result_sha256": sha256_file(result_path),
            "raw_objects": raw_objects,
        })
    by_task = {}
    for task_id in BASE_TASKS:
        task_results = [item for item in real_results if item["task_id"] == task_id]
        if task_id == "T1-BINARY-SEARCH":
            by_task[task_id] = {
                "gnatprove": {"proof": "passed-task5", "build": "unsupported-pinned-image", "vectors": "passed-task5"},
                "creusot": {"proof": "passed-task5", "build": "passed-task5", "vectors": "passed-task5"},
                "evidence_refs": ["study/vertical-slice/phase-gate.json"],
            }
        elif task_id.startswith("T7-"):
            by_task[task_id] = {
                "gnatprove": {"proof": "unsupported-capability", "build": "not-run", "vectors": "not-run"},
                "creusot": {"proof": "unsupported-capability", "build": "not-run", "vectors": "not-run"},
                "evidence_refs": [f"study/corpus/track7/{task_id}/expressibility/records.json"],
            }
        else:
            tool_status = {}
            for tool in ("gnatprove", "creusot"):
                selected = [item for item in task_results if item["tool"] == tool]
                proof = next((item for item in selected if item["operation"] in {"automatic-proof", "automatic-proof-and-vector-assertions"}), None)
                build = next((item for item in selected if item["operation"] == "real-build-and-vector-driver"), None)
                tool_status[tool] = {
                    "proof": proof["status"] if proof else "not-run",
                    "build": build["status"] if build else ("unsupported-pinned-image" if tool == "gnatprove" else "not-run"),
                    "vectors": (
                        "smoke-succeeded-not-full-vector-set"
                        if build and build["status"] == "succeeded"
                        else (
                            "assertion-smoke-succeeded-not-full-vector-set"
                            if proof and proof["status"] == "succeeded"
                            else (proof["status"] if proof else "not-run")
                        )
                    ),
                }
            by_task[task_id] = {**tool_status, "evidence_refs": [item["result_ref"] for item in task_results]}
    status = {
        "schema_version": "study-task6-targeted-validation-v1",
        "release_association": {
            "release_lock": "study/releases/release-lock.json",
            "gnatprove_image_digest": f"sha256:{GNATPROVE_DIGEST}",
            "creusot_image_digest": f"sha256:{CREUSOT_DIGEST}",
            "images_rebuilt": False,
        },
        "task_status": by_task,
        "real_results": real_results,
        "summary_counts": {
            "succeeded": sum(item["status"] == "succeeded" for item in real_results),
            "failed": sum(item["status"] == "failed" for item in real_results),
            "refused": sum(item["status"] == "refused" for item in real_results),
        },
        "mutant_execution": "not-run-task7-full-automated-check",
        "complete": False,
        "blockers": [
            "Eleven Creusot reference proofs fail because pinned Why3find attempts unavailable cvc4 calibration; raw stderr is frozen per scenario.",
            "Generated clause mutants have stable source hashes but were not cold-run; Task 7 remains responsible for the full automated sweep.",
            "Track 3 AoRTE and functional correctness are not yet represented by separate real proof plans/results.",
            "Pinned GNATprove image has no gprbuild or gnatmake, so executable SPARK vector/build checks remain capability-unsupported.",
            "Track 7 concurrency dispositions still require construct-specific pinned-tool rejection probes rather than the general capability matrix alone.",
            "The generated SPARK and Creusot contracts currently establish only bounded safety scaffolds; operation-specific functional clauses and rejecting wrong implementations are not yet proved.",
            "Track 4 reaches the configured line count with mechanically expanded reachable opcode handlers; this has not been accepted as non-padding functional component code.",
            "Executable/vector plans currently run one deterministic smoke driver per Task, not every frozen shared vector; SPARK vector checks are likewise assertion smokes rather than full vector replay.",
        ],
    }
    status_hash = write_json(EVIDENCE / "targeted-validation.json", status)
    manifest = {
        "schema_version": "study-task6-evidence-manifest-v1",
        "targeted_validation": {"path": "study/corpus-evidence/targeted-validation.json", "sha256": status_hash},
        "corpus_index": {"path": "study/corpus/index.json", "sha256": sha256_file(ROOT / "study/corpus/index.json")},
        "track5_plan": {"path": "study/track5/stability-plan.json", "sha256": sha256_file(ROOT / "study/track5/stability-plan.json")},
        "track6_plan": {"path": "study/track6/maintenance-plan.json", "sha256": sha256_file(ROOT / "study/track6/maintenance-plan.json")},
        "task_manifests": [{"task_id": item.task_id, "path": item.root.joinpath("manifest.json").relative_to(ROOT).as_posix(), "sha256": item.manifest_hash} for item in validations],
        "raw_artifact_count": sum(len(item["raw_objects"]) for item in real_results),
        "complete": False,
    }
    write_json(EVIDENCE / "manifest.json", manifest)


if __name__ == "__main__":
    main()
