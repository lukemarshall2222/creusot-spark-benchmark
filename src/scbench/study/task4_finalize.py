"""Fold authenticated Task 4 probes into compact immutable release evidence."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scbench.core import UtcInstant, canonical_payload_bytes
from scbench.study.releases import (
    CAPABILITIES,
    CapabilityMatrix,
    CapabilityResult,
    FixtureProvenance,
    evaluate_real_tools_gate,
    freeze_real_tools_artifacts,
)
from scbench.study.task4_observations import observed_release_lock
from scbench.study.task4_probe import CREUSOT_DIGEST, GNATPROVE_DIGEST, SCENARIOS

TOOL_HASHES = {
    "gnatprove": "e2542213cd5a8a09074af9c71261e61f90ede7fd0e9c350d499f33e7615b9545",
    "creusot": "902f146f0410f6828821febbf2be70164f80e09ca90bfc1833deb2dbe3124d48",
}
SOLVER_CLOSURES = {
    "cvc5": "dec23fc2f719bab7b14843b295edbf363dfa2f6986aece20f1be86eccd3aea33",
    "Z3": "9cc5d37794c1e93f2be135cb967c621ce47ecabaee3acca965437162a55a966c",
}

CAPABILITY_EVIDENCE = {
    "gnatprove": {
        "execution": ("pass", ("gnatprove-success",), "minimal SPARK program proved all four checks"),
        "parsing": ("pass", ("gnatprove-success",), "actual 16.2.0 gnatprove.out and SARIF captured and parsed"),
        "solver-identity-and-effective-limits": ("pass", ("gnatprove-sweep-cvc5", "gnatprove-sweep-z3"), "cvc5 and Z3 completed exact --prover/--timeout plans"),
        "source-extraction": ("pass", ("gnatprove-success",), "Ada source and generated SPARK artifacts have authenticated source locations"),
        "artifacts": ("pass", ("gnatprove-success",), "gnatprove.out, SARIF, spark, Why3 session, and configuration were captured"),
        "cache-isolation": ("pass", ("gnatprove-success", "gnatprove-cache-replay"), "fresh per-plan workspaces produced matching success outcomes"),
        "solver-sweeps": ("pass", ("gnatprove-sweep-cvc5", "gnatprove-sweep-z3"), "both shared solver sweep plans succeeded"),
        "source-mutations": ("pass", ("gnatprove-mutation",), "renamed local result source mutation proved"),
        "test-build": ("unsupported", ("gnatprove-test-build",), "GNATprove image does not contain gprbuild; observed OCI start failure is terminal evidence"),
        "performance-build": ("unsupported", ("gnatprove-performance-build",), "GNATprove image does not contain gprbuild; observed OCI start failure is terminal evidence"),
        "reproduction": ("pass", ("gnatprove-success", "gnatprove-reproduction"), "independent immutable plans reproduced the proved outcome"),
    },
    "creusot": {
        "execution": ("pass", ("creusot-success",), "minimal contracted Rust function was proved by Creusot and Why3find"),
        "parsing": ("pass", ("creusot-coma", "creusot-success"), "actual v0.16.0 Coma output was captured and parsed"),
        "solver-identity-and-effective-limits": ("unsupported", ("creusot-success",), "out-of-box Why3find completed, but no exact per-solver cvc5/Z3 effective-limit command was observed"),
        "source-extraction": ("pass", ("creusot-success",), "Rust source and Coma spans preserve authenticated source locations"),
        "artifacts": ("pass", ("creusot-success", "creusot-coma"), "Coma and Why3find proof/cache artifacts were captured"),
        "cache-isolation": ("pass", ("creusot-success", "creusot-cache-replay"), "fresh per-plan workspaces produced matching success outcomes"),
        "solver-sweeps": ("unsupported", ("creusot-success",), "no pinned v0.16.0 exact single-solver sweep interface was established"),
        "source-mutations": ("pass", ("creusot-mutation",), "renamed argument mutation proved"),
        "test-build": ("fail", ("creusot-test-build",), "plain cargo test rejected Creusot-only contract syntax; terminal tool evidence retained"),
        "performance-build": ("fail", ("creusot-performance-build",), "plain release build rejected Creusot-only contract syntax; terminal tool evidence retained"),
        "reproduction": ("pass", ("creusot-success", "creusot-reproduction"), "independent immutable plans reproduced the proved outcome"),
    },
}


def _now() -> UtcInstant:
    value = datetime.now(UTC)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def _artifact(workspace: Path, relative: str, payload: bytes) -> dict[str, Any]:
    path = workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return {"path": relative, "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}


def _freeze_document(workspace: Path, relative: str, payload: dict[str, Any]) -> tuple[str, str]:
    data = canonical_payload_bytes(payload)
    digest = hashlib.sha256(data).hexdigest()
    path = workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.with_name(f"{path.stem}.{digest}{path.suffix}").write_bytes(data)
    return relative, digest


def _load_result(workspace: Path, scenario_id: str) -> dict[str, Any]:
    return json.loads((workspace / "study/real-tools/worker-results" / f"{scenario_id}.json").read_bytes())


def _load_plan(workspace: Path, scenario_id: str) -> dict[str, Any]:
    return json.loads((workspace / "study/real-tools/worker/plans" / f"{scenario_id}.json").read_bytes())["execution_plan"]


def _fixtures(workspace: Path) -> tuple[FixtureProvenance, ...]:
    fixtures = []
    for scenario in SCENARIOS:
        result = _load_result(workspace, scenario.scenario_id)
        plan = _load_plan(workspace, scenario.scenario_id)
        manifest = result["evidence_manifest"]
        succeeded = result["status"] == "succeeded"
        timed_out = any(item.get("timed_out") for item in manifest["observations"]["gates"])
        terminal = "timeout" if timed_out else "succeeded" if succeeded else "failed"
        outputs = {
            item["role"]: item["content_hash"]["hex"]
            for item in manifest["output_objects"]
            if item["role"] in {"process-stdout", "process-stderr"}
            or item["role"].endswith(("gnatprove.out", ".sarif", "why3session.xml", ".coma", "proof.json"))
        }
        fixtures.append(
            FixtureProvenance(
                fixture_id=scenario.scenario_id,
                tool=scenario.tool,
                scenario="minimal-program-success" if scenario.scenario_id.endswith("-success") else scenario.scenario_id,
                command=tuple(plan["stages"][-1]["argv"]),
                input_hashes={item["role"]: item["content_hash"]["hex"] for item in plan["input_objects"]},
                output_hashes=outputs,
                image_manifest_digest=f"sha256:{GNATPROVE_DIGEST if scenario.tool == 'gnatprove' else CREUSOT_DIGEST}",
                tool_hash=TOOL_HASHES[scenario.tool],
                solver_closure_hashes=SOLVER_CLOSURES,
                worker_identity=result["worker_identity"],
                worker_execution_id=result["worker_execution_id"],
                execution_plan_hash=result["plan_hash"],
                terminal_status=terminal,
                real_evidence=True,
                pinned_binary_capture=succeeded,
                capability_evidence=succeeded,
                evidence_manifest_hash=result["evidence_manifest_hash"],
            )
        )
    return tuple(fixtures)


def _matrix(lock_hash: Any) -> CapabilityMatrix:
    results = []
    for tool in ("gnatprove", "creusot"):
        for capability in CAPABILITIES:
            status, fixture_ids, detail = CAPABILITY_EVIDENCE[tool][capability]
            results.append(
                CapabilityResult(
                    tool=tool,
                    capability=capability,
                    status=status,
                    real_evidence=True,
                    evidence_refs=tuple(f"study/real-tools/fixtures/{item}.json" for item in fixture_ids),
                    detail=detail,
                )
            )
    return CapabilityMatrix(release_lock_hash=lock_hash, results=tuple(results))


def _image_record(workspace: Path, lock: Any) -> dict[str, Any]:
    definition = workspace / "images/task4/creusot.Containerfile"
    record = {
        "schema_version": "study-image-build-record-v2",
        "tool": "creusot",
        "version": "0.16.0",
        "tag": "localhost/scbench-creusot:0.16.0-task4-repro-c",
        "platform": "linux/arm64",
        "manifest_media_type": "application/vnd.oci.image.manifest.v1+json",
        "manifest_digest": "sha256:" + CREUSOT_DIGEST,
        "config_digest": "sha256:571a9594561c222cc238524198cf30c70ebe2a5b85e38ef0f1a160ca8c859b30",
        "rootfs_layer_digests": [
            "sha256:feb5e5706de0cffcbe11daf8e59176367219514800cf9c0a3a2e4cf778cfe295",
            "sha256:5f70bf18a086007016e948b04aed3b82103a36bea41755b6cddfaf10ace3c6ef",
        ],
        "definition_path": "images/task4/creusot.Containerfile",
        "definition_sha256": hashlib.sha256(definition.read_bytes()).hexdigest(),
        "input_closure_sha256": next(item.input_closure_sha256 for item in lock.images if item.name == "creusot"),
        "pinned_build_inputs": {
            "creusot_source_sha256": "5b21f3c619ca5722700692d1a266768913f0e9a6089cd9224870079358fa2e4f",
            "rust_nightly_manifest_sha256": "30a8f28734cd228b77408dd728e623979ab7fca40cb6e49bcdb0b081f1314f64",
            "opam_repository_commit": "0492914e1842a854cf6c89d430477613c500322d",
            "opam_repository_archive_sha256": "19c6875b1b784109726b46baa848e8547b4d680fedeeb2586704f498f3478d5c",
            "debian_snapshot": "20251208T000000Z",
            "libflint_dev": "3.1.3-2",
            "shared_solver_manifest_digest": "sha256:2b9d675572c637d8738b1cfb422b88ca833f507599323949e9de26f2b59259f8",
        },
        "observed_commands": {
            "cargo_creusot_sha256": TOOL_HASHES["creusot"],
            "why3_version": "Why3 platform, version 1.8.2+git",
            "why3_sha256": "c9e3be745d5ed8841b79e6a971a880d7b2d5521e249beba96d88b3d07f2a0e30",
            "why3find_version": "v1.3.0+dev",
            "why3find_sha256": "2a0096912d31a87a4c5a1f950bc68f0e2d4953a7267e8a478fefc280a0cabf52",
            "cvc5_version": "1.4.1",
            "z3_version": "5.3.2",
        },
        "acceptance": {
            "build_status": "built-once",
            "successful_cached_builds_accepted": 1,
            "operator_no_rebuild_policy": True,
            "clean_rebuild_performed": False,
            "reproducibility_comparison_performed": False,
            "statement": "Only the existing successful cached build was accepted. This record makes no clean-build or reproducibility claim.",
        },
    }
    _freeze_document(workspace, "study/real-tools/builds/creusot-linux-arm64.json", record)
    return record


def finalize_task4(workspace: Path) -> dict[str, Any]:
    lock = observed_release_lock()
    _image_record(workspace, lock)
    fixtures = _fixtures(workspace)
    matrix = _matrix(lock.content_hash)
    gate = evaluate_real_tools_gate(lock, matrix, fixtures, evaluated_at=_now(), evaluation_number=2)
    manifest = freeze_real_tools_artifacts(workspace, lock, matrix, fixtures, gate)

    release_manifest = json.loads((workspace / "study/releases/release-manifest.json").read_bytes())
    release_manifest.update({
        "approval_scope": "public-input-identities-and-real-capabilities",
        "capability_approved": gate.status == "passed",
        "status": "approved-real-tools" if gate.status == "passed" else "blocked-real-tools",
        "release_lock_hash": lock.content_hash.hex,
        "capability_matrix_hash": matrix.content_hash.hex,
        "phase_gate_hash": gate.content_hash.hex,
    })
    _freeze_document(workspace, "study/releases/release-manifest.json", release_manifest)

    compact = []
    for fixture_id, output_role, name in (
        ("gnatprove-success", "process-stdout", "gnatprove-success.stdout"),
        ("gnatprove-success", "workspace-artifact:obj/gnatprove/gnatprove.out", "gnatprove.out"),
        ("creusot-success", "process-stdout", "creusot-success.stdout"),
        ("creusot-success", "workspace-artifact:verif/scbench_creusot_probe_rlib/increment.coma", "increment.coma"),
    ):
        result = _load_result(workspace, fixture_id)
        output = next(item for item in result["evidence_manifest"]["output_objects"] if item["role"] == output_role)
        source = workspace / "study/real-tools/worker/objects/sha256" / output["content_hash"]["hex"]
        compact.append(_artifact(workspace, f"study/real-tools/fixtures/actual/{name}", source.read_bytes()))
    fixture_manifest = {
        "schema_version": "task4-actual-text-fixtures-v1",
        "artifacts": compact,
    }
    fixture_manifest["manifest_sha256"] = hashlib.sha256(canonical_payload_bytes(fixture_manifest)).hexdigest()
    _freeze_document(workspace, "study/real-tools/fixtures/actual/manifest.json", fixture_manifest)
    return {
        "release_lock_hash": lock.content_hash.hex,
        "capability_matrix_hash": matrix.content_hash.hex,
        "matrix_counts": {status: sum(item.status == status for item in matrix.results) for status in ("pass", "fail", "unsupported")},
        "gate_status": gate.status,
        "gate_hash": gate.content_hash.hex,
        "manifest_hash": manifest["manifest_sha256"],
        "fixtures": {item.fixture_id: item.content_hash.hex for item in fixtures},
    }
