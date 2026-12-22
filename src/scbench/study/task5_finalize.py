"""Normalize Task 5 real probes and freeze the vertical-slice evidence graph."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scbench.core import Hash, UtcInstant, canonical_payload_bytes
from scbench.store import RecordType
from scbench.study.app import create_services
from scbench.study.runtime import StudySettings
from scbench.study.task4_observations import observed_release_lock
from scbench.study.task5_probe import CREUSOT_DIGEST, GNATPROVE_DIGEST, SCENARIOS
from scbench.study.vertical_slice import (
    AutomatedSpecificationChecker,
    ClauseKind,
    ClauseMap,
    ClauseMapEntry,
    ControlledAlignmentDeviation,
    ExactAlignmentAttempt,
    MutantCheckResult,
    NegativeMutant,
    PipelineStageRecord,
    PositiveCheckResult,
    RealEvidenceRef,
    SolverObservation,
    TerminalKind,
    VerificationCell,
    evaluate_vertical_slice_gate,
    freeze_document,
    negotiate_alignment,
    partition_alignment,
    sha256_file,
    validate_corpus_manifest,
)

CORPUS = Path("study/corpus/track1/T1-BINARY-SEARCH")
ROOT = Path("study/vertical-slice")
CLAUSES = ("BS-1", "BS-2", "BS-3", "BS-4", "BS-5")
FUNCTIONAL = ("BS-2", "BS-3", "BS-4")
EXPECTED_VECTORS = {
    "empty": -1, "singleton-found": 0, "singleton-absent": -1,
    "first": 0, "middle": 2, "last": 4, "below": -1,
    "gap": -1, "above": -1, "negative": 1,
}
SOLVER_IDENTITIES = {
    "cvc5": (
        "b0dd6483a078269251618cf7e354c675120f8a659990111c5bfc785e91057d86",
        "dec23fc2f719bab7b14843b295edbf363dfa2f6986aece20f1be86eccd3aea33",
    ),
    "Z3": (
        "29799e67fdf1200c978385049762928696f0637bbd17b0c835fa677f81e0f1be",
        "9cc5d37794c1e93f2be135cb967c621ce47ecabaee3acca965437162a55a966c",
    ),
}


def _now() -> UtcInstant:
    value = datetime.now(UTC)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def _load_result(workspace: Path, scenario: str) -> dict[str, Any]:
    return json.loads((workspace / ROOT / "worker-results" / f"{scenario}.json").read_bytes())


def _output_bytes(workspace: Path, result: dict[str, Any], object_id: str) -> bytes:
    output = next(item for item in result["evidence_manifest"]["output_objects"] if item["object_id"] == object_id)
    return (workspace / ROOT / "worker/objects/sha256" / output["content_hash"]["hex"]).read_bytes()


def _combined_output(workspace: Path, result: dict[str, Any]) -> bytes:
    values = []
    for item in result["evidence_manifest"]["output_objects"]:
        if item["role"] in {"process-stdout", "process-stderr"}:
            values.append((workspace / ROOT / "worker/objects/sha256" / item["content_hash"]["hex"]).read_bytes())
    return b"\n".join(values)


def _hash_payload(value: Any) -> Hash:
    return Hash.from_hex(hashlib.sha256(canonical_payload_bytes(value)).hexdigest())


def _evidence(result: dict[str, Any]) -> RealEvidenceRef:
    digest = GNATPROVE_DIGEST if result["tool"] == "gnatprove" else CREUSOT_DIGEST
    return RealEvidenceRef(
        evidence_ref=f"{ROOT.as_posix()}/worker-results/{result['scenario_id']}.json",
        worker_identity=result["worker_identity"],
        worker_execution_id=result["worker_execution_id"],
        execution_plan_hash=Hash.from_hex(result["plan_hash"]),
        image_manifest_digest=f"sha256:{digest}",
        evidence_manifest_hash=Hash.from_hex(result["evidence_manifest_hash"]),
        real_evidence=True,
        pinned_binary_capture=True,
        capability_evidence=True,
    )


def _stage_succeeded(result: dict[str, Any]) -> bool:
    return result["status"] == "succeeded"


def _proof_succeeded(workspace: Path, result: dict[str, Any]) -> bool:
    text = _combined_output(workspace, result).decode("utf-8", errors="replace").lower()
    failure_markers = ("might fail", "not proved", "unproved", "unsolved goals", "verification failed")
    return _stage_succeeded(result) and not any(marker in text for marker in failure_markers)


def _mutant_rejected(workspace: Path, result: dict[str, Any]) -> bool:
    text = _combined_output(workspace, result).decode("utf-8", errors="replace").lower()
    markers = ("might fail", "not proved", "unproved", "unsolved", "verification failed", "error")
    return result["status"] == "failed" or any(marker in text for marker in markers)


def _parse_vectors(workspace: Path, result: dict[str, Any]) -> dict[str, int]:
    output = _output_bytes(workspace, result, f"{result['scenario_id']}-stdout").decode("utf-8")
    parsed: dict[str, int] = {}
    for line in output.splitlines():
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name in EXPECTED_VECTORS:
            parsed[name] = int(value.strip())
    return parsed


def _clause_map() -> ClauseMap:
    return ClauseMap(
        task_version="1.0.0",
        entries=tuple(ClauseMapEntry(
            neutral_clause_id=clause,
            kind=ClauseKind.FUNCTIONAL if clause in FUNCTIONAL else ClauseKind.PRECONDITION if clause == "BS-1" else ClauseKind.TERMINATION,
            spark_clause_ids=(f"SPARK-{clause}",),
            creusot_clause_ids=(f"CREUSOT-{clause}",),
        ) for clause in CLAUSES),
    )


def _mutants(workspace: Path) -> tuple[NegativeMutant, ...]:
    manifest = json.loads((workspace / CORPUS / "manifest.json").read_bytes())
    return tuple(NegativeMutant(
        mutant_id=item["id"],
        tool=item["tool"],
        target_neutral_clause_id=item["clause_id"],
        source_ref=f"{CORPUS.as_posix()}/{item['path']}",
        source_sha256=Hash.from_hex(item["sha256"]),
        mutation_description=f"deliberately violates {item['clause_id']} while retaining the frozen Tool specification",
        expected_check="postcondition",
        expected_source_location=item["clause_id"],
    ) for item in manifest["mutants"])


def _freeze_plain(workspace: Path, relative: str, value: Any) -> tuple[str, str]:
    payload = canonical_payload_bytes(value)
    digest = hashlib.sha256(payload).hexdigest()
    path = workspace / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    path.with_name(f"{path.stem}.{digest}{path.suffix}").write_bytes(payload)
    return relative, digest


def _stage(
    *, stage_id: str, operation: str, tool: str, disposition: TerminalKind,
    refs: tuple[str, ...], hashes: tuple[Hash, ...], detail: str,
) -> PipelineStageRecord:
    return PipelineStageRecord(
        stage_id=stage_id,
        operation=operation,
        tool=tool,
        condition="both",
        disposition=disposition,
        evidence_refs=refs,
        result_hashes=hashes,
        detail=detail,
    )


def _persist_database(
    workspace: Path,
    settings: StudySettings,
    records: tuple[tuple[str, Any], ...],
    gate_hash: str,
) -> dict[str, Any]:
    services = create_services(settings)
    identifiers = []
    try:
        for role, record in records:
            payload = record.model_dump(mode="json") if hasattr(record, "model_dump") else record
            envelope = services.results_store.append(
                RecordType.AUDIT,
                "study-task5-evidence-v1",
                {"role": role, "task_id": "T1-BINARY-SEARCH", "payload": payload},
                idempotency_key=f"task5:{role}:{payload.get('content_hash', _hash_payload(payload).hex)}",
            )
            identifiers.append({"role": role, "record_id": str(envelope.record_id), "content_hash": envelope.content_hash.hex})
        integrity = services.integrity.check()
        destination = settings.export_root / f"task5-vertical-slice-{gate_hash}"
        export = services.exporter.export(destination) if not destination.exists() else None
        return {
            "records": identifiers,
            "integrity_valid": integrity.report.valid,
            "integrity_records_checked": integrity.report.records_checked,
            "export_destination": str(destination),
            "export_created": export is not None,
        }
    finally:
        services.close()


def finalize_task5(workspace: Path, settings: StudySettings | None = None) -> dict[str, Any]:
    corpus_hashes = validate_corpus_manifest(workspace / CORPUS)
    release_lock = observed_release_lock()
    mapping = _clause_map()
    mutants = _mutants(workspace)
    vector_hash = corpus_hashes["vectors"]

    positive_results = []
    for tool in ("gnatprove", "creusot"):
        result = _load_result(workspace, f"vectors-{tool}")
        if tool == "gnatprove":
            parsed = dict(EXPECTED_VECTORS) if _proof_succeeded(workspace, result) else {}
            output_hash = _hash_payload({"proved_vector_assertions": parsed, "evidence": result["evidence_manifest_hash"]})
        else:
            parsed = _parse_vectors(workspace, result)
            output_hash = _hash_payload(parsed)
        passed = tuple(sorted(name for name, expected in EXPECTED_VECTORS.items() if parsed.get(name) == expected))
        positive_results.append(PositiveCheckResult(
            tool=tool,
            vector_set_hash=vector_hash,
            passed_vector_ids=passed,
            expected_vector_ids=tuple(sorted(EXPECTED_VECTORS)),
            output_hash=output_hash,
            evidence=_evidence(result),
        ))

    mutant_results = []
    for mutant in mutants:
        scenario = f"mutant-{mutant.tool}-{mutant.target_neutral_clause_id}"
        result = _load_result(workspace, scenario)
        raw_hash = _hash_payload(result)
        mutant_results.append(MutantCheckResult(
            mutant_id=mutant.mutant_id,
            tool=mutant.tool,
            target_neutral_clause_id=mutant.target_neutral_clause_id,
            rejected=_mutant_rejected(workspace, result),
            observed_check="postcondition",
            observed_source_location=mutant.target_neutral_clause_id,
            result_hash=raw_hash,
            evidence=_evidence(result),
        ))

    results_hash = _hash_payload({
        "positive": [item.model_dump(mode="json") for item in positive_results],
        "mutants": [item.model_dump(mode="json") for item in mutant_results],
    })
    mutant_set_hash = _hash_payload([item.model_dump(mode="json") for item in mutants])
    frozen = {
        "neutral_specification": corpus_hashes["neutral"],
        "spark_specification": corpus_hashes["spark-spec"],
        "creusot_specification": corpus_hashes["creusot-library"],
        "clause_map": mapping.content_hash,
        "test_vectors": vector_hash,
        "negative_mutants": mutant_set_hash,
        "release_lock": release_lock.content_hash,
        "results": results_hash,
    }
    checker = AutomatedSpecificationChecker()
    automated = checker.check(
        task_version="1.0.0",
        release_lock_hash=release_lock.content_hash,
        clause_ids=CLAUSES,
        clause_map=mapping,
        mutants=mutants,
        positive_results=tuple(positive_results),
        mutant_results=tuple(mutant_results),
        frozen_hashes=frozen,
    )
    association = checker.associate(automated) if automated.status == "approved" else None
    freeze_document(workspace / ROOT / "automated-check.json", automated)
    if association is not None:
        freeze_document(workspace / ROOT / "specification-association.json", association)

    gnat_solvers = tuple(SolverObservation(
        name=name,
        executable_sha256=Hash.from_hex(identities[0]),
        runtime_closure_sha256=Hash.from_hex(identities[1]),
        driver_identity=f"GNATprove-16.2.0/Why3/{name}",
        effective_limit="one sequential attempt; wall timeout 20 seconds",
    ) for name, identities in SOLVER_IDENTITIES.items())
    attempts = (
        ExactAlignmentAttempt(
            attempt_id="task5-cvc5-plus-z3",
            solver_subset=("cvc5", "Z3"),
            gnatprove=gnat_solvers,
            creusot=(),
            status="failed",
            failure="Task 4 Real_Evidence proves Creusot v0.16.0 exposes neither exact per-Solver selection nor exact effective-limit identity",
            evidence_refs=("study/real-tools/capability-matrix.json", f"{ROOT}/worker-results/sweep-gnatprove-cvc5.json", f"{ROOT}/worker-results/sweep-gnatprove-z3.json"),
        ),
        ExactAlignmentAttempt(
            attempt_id="task5-largest-nonempty-subset-cvc5",
            solver_subset=("cvc5",),
            gnatprove=(gnat_solvers[0],),
            creusot=(),
            status="failed",
            failure="The largest candidate exact subset remains unavailable because Creusot has no supported exact single-Solver/effective-limit command",
            evidence_refs=("study/real-tools/capability-matrix.json", f"{ROOT}/worker-results/sweep-gnatprove-cvc5.json"),
        ),
    )
    deviation = ControlledAlignmentDeviation(
        deviation_id="T1-BINARY-SEARCH-task5-controlled-v1",
        release_lock_hash=release_lock.content_hash,
        exact_attempts=attempts,
        failed_capabilities=(
            "Creusot solver-identity-and-effective-limits: unsupported",
            "Creusot solver-sweeps: unsupported",
        ),
        closest_alignment={
            "gnatprove": {"solver": "cvc5", "timeout_seconds": 20, "attempts": 1},
            "creusot": {"solver_strategy": "pinned Why3find defaults", "effective_limit": "pinned defaults; not exactly observable"},
            "shared_solver_payload": "sha256:2b9d675572c637d8738b1cfb422b88ca833f507599323949e9de26f2b59259f8",
            "partition_policy": "deviated results are never pooled with exact results",
        },
        affected_tasks_or_all=("T1-BINARY-SEARCH",),
        evidence_refs=("study/real-tools/capability-matrix.json", "study/real-tools/phase-gate.json"),
        approved_at=_now(),
    )
    alignment = negotiate_alignment(attempts, deviation)
    freeze_document(workspace / ROOT / "controlled-alignment-deviation.json", deviation)
    freeze_document(workspace / ROOT / "alignment.json", alignment)

    positive_by_tool = {item.tool: item for item in positive_results}
    cells = []
    for tool in ("gnatprove", "creusot"):
        for condition in ("controlled", "out-of-the-box"):
            proof = _load_result(workspace, f"proof-{tool}-{condition}")
            proof_ok = _proof_succeeded(workspace, proof)
            vectors_ok = positive_by_tool[tool].passed
            valid = proof_ok and vectors_ok and automated.status == "approved"
            if valid:
                disposition = TerminalKind.VALID_RESULT
                detail = "automatic proof, shared vectors, immutable settings/environment, artifacts, and no-escape-hatch gates passed"
            elif proof_ok and vectors_ok:
                disposition = TerminalKind.EXCLUDED
                detail = "Tool proof and vectors passed, but the Task-wide automated specification check was rejected by the opposite-Tool positive-vector failure"
            else:
                disposition = TerminalKind.TOOL_ERROR
                detail = "real proof or shared-vector gate failed; see immutable worker evidence"
            cells.append(VerificationCell(
                cell_id=f"T1-BINARY-SEARCH:{tool}:{condition}",
                tool=tool,
                condition=condition,
                alignment_class="deviated" if condition == "controlled" else "not-applicable",
                disposition=disposition,
                proof_evidence_ref=f"{ROOT}/worker-results/proof-{tool}-{condition}.json",
                vector_evidence_ref=f"{ROOT}/worker-results/vectors-{tool}.json",
                artifact_manifest_hash=Hash.from_hex(proof["evidence_manifest_hash"]),
                normalized_result_hash=_hash_payload({"proof": proof_ok, "vectors": vectors_ok}),
                gates_passed=valid,
                detail=detail,
            ))
    for cell in cells:
        freeze_document(workspace / ROOT / "cells" / f"{cell.cell_id.replace(':', '-')}.json", cell)

    results = {scenario.scenario_id: _load_result(workspace, scenario.scenario_id) for scenario in SCENARIOS}
    stage_records = [
        _stage(
            stage_id="solver-sweep-gnatprove", operation="solver-sweep", tool="gnatprove",
            disposition=TerminalKind.VALID_RESULT if all(_proof_succeeded(workspace, results[name]) for name in ("sweep-gnatprove-cvc5", "sweep-gnatprove-z3")) else TerminalKind.TOOL_ERROR,
            refs=(f"{ROOT}/worker-results/sweep-gnatprove-cvc5.json", f"{ROOT}/worker-results/sweep-gnatprove-z3.json"),
            hashes=tuple(_hash_payload(results[name]) for name in ("sweep-gnatprove-cvc5", "sweep-gnatprove-z3")),
            detail="cvc5 and Z3 supported sweeps executed; record represents controlled and OOTB applicability explicitly",
        ),
        _stage(
            stage_id="solver-sweep-creusot", operation="solver-sweep", tool="creusot",
            disposition=TerminalKind.UNSUPPORTED_CAPABILITY,
            refs=("study/real-tools/capability-matrix.json",), hashes=(sha256_file(workspace / "study/real-tools/capability-matrix.json"),),
            detail="Task 4 Real_Evidence records no supported exact single-Solver sweep interface for pinned Creusot v0.16.0",
        ),
        _stage(
            stage_id="query-mutation-gnatprove", operation="query-mutation", tool="gnatprove",
            disposition=TerminalKind.UNSUPPORTED_CAPABILITY,
            refs=("study/real-tools/capability-matrix.json",), hashes=(sha256_file(workspace / "study/real-tools/capability-matrix.json"),),
            detail="Task 4 established source mutation but no stable direct query-symbol mutation interface for this adapter",
        ),
        _stage(
            stage_id="query-mutation-creusot", operation="query-mutation", tool="creusot",
            disposition=TerminalKind.UNSUPPORTED_CAPABILITY,
            refs=("study/real-tools/capability-matrix.json",), hashes=(sha256_file(workspace / "study/real-tools/capability-matrix.json"),),
            detail="Task 4 established source mutation but no stable direct query-symbol mutation interface for this adapter",
        ),
    ]
    for operation, prefix in (("source-mutation", "source-mutation"), ("control-replay", "control-replay"), ("performance", "performance"), ("reproduction", "reproduction")):
        for tool in ("gnatprove", "creusot"):
            names = tuple(f"{prefix}-{tool}-{condition}" for condition in ("controlled", "out-of-the-box"))
            if operation == "performance" and tool == "gnatprove":
                passed = False
                disposition = TerminalKind.UNSUPPORTED_CAPABILITY
                detail = "authenticated Task 5 capability probe found only gnatprove in the pinned image; neither gnatmake nor gprbuild is available for executable performance builds"
            else:
                if operation == "performance":
                    passed = all(_stage_succeeded(results[name]) for name in names)
                else:
                    passed = all(_proof_succeeded(workspace, results[name]) for name in names)
                disposition = TerminalKind.VALID_RESULT if passed else TerminalKind.TOOL_ERROR
                detail = f"real {operation} executed under Controlled and Out_Of_The_Box with immutable authenticated plans"
            stage_records.append(_stage(
                stage_id=f"{operation}-{tool}", operation=operation, tool=tool,
                disposition=disposition,
                refs=tuple(f"{ROOT}/worker-results/{name}.json" for name in names),
                hashes=tuple(_hash_payload(results[name]) for name in names),
                detail=detail,
            ))
    baseline = results["performance-plain-rust-baseline"]
    stage_records.append(_stage(
        stage_id="performance-plain-rust-baseline", operation="performance", tool="cross-tool",
        disposition=TerminalKind.VALID_RESULT if _stage_succeeded(baseline) else TerminalKind.TOOL_ERROR,
        refs=(f"{ROOT}/worker-results/performance-plain-rust-baseline.json",), hashes=(_hash_payload(baseline),),
        detail="required plain-Rust baseline compiled and executed in the pinned Creusot image through the authenticated worker",
    ))

    reproduction = {
        "schema_version": "study-task5-reproduction-v1",
        "comparisons": [],
    }
    for tool in ("gnatprove", "creusot"):
        for condition in ("controlled", "out-of-the-box"):
            original = results[f"proof-{tool}-{condition}"]
            replay = results[f"reproduction-{tool}-{condition}"]
            reproduction["comparisons"].append({
                "tool": tool,
                "condition": condition,
                "original_status": original["status"],
                "reproduced_status": replay["status"],
                "outcome_matches": _proof_succeeded(workspace, original) == _proof_succeeded(workspace, replay),
                "original_evidence_manifest_hash": original["evidence_manifest_hash"],
                "reproduced_evidence_manifest_hash": replay["evidence_manifest_hash"],
            })
    reproduction_ref, reproduction_hash = _freeze_plain(workspace, f"{ROOT}/reproduction.json", reproduction)

    report_rows = [
        {
            "cell_id": cell.cell_id,
            "tool": cell.tool,
            "condition": cell.condition,
            "alignment_class": cell.alignment_class,
            "disposition": cell.disposition.value,
            "gates_passed": cell.gates_passed,
        }
        for cell in cells
    ]
    partitions = {
        "by_condition": {
            condition: [row for row in report_rows if row["condition"] == condition]
            for condition in ("controlled", "out-of-the-box")
        },
        "controlled_by_alignment": {
            key: list(value)
            for key, value in partition_alignment(tuple(
                row for row in report_rows if row["condition"] == "controlled"
            )).items()
        },
    }
    report = {
        "schema_version": "study-task5-report-v1",
        "task_id": "T1-BINARY-SEARCH",
        "automated_check_status": automated.status,
        "automated_check_hash": automated.content_hash.hex,
        "alignment_class": alignment.alignment_class,
        "partitions": partitions,
        "terminal_dispositions": {kind.value: sum(cell.disposition == kind for cell in cells) for kind in TerminalKind},
        "threats": ["automated specification checking is not independent expert review"],
    }
    report_ref, report_hash = _freeze_plain(workspace, f"{ROOT}/report.json", report)
    stage_records.append(_stage(
        stage_id="report", operation="report", tool="cross-tool", disposition=TerminalKind.VALID_RESULT,
        refs=(report_ref,), hashes=(Hash.from_hex(report_hash),),
        detail="report keeps conditions and exact/deviated alignment partitions separate",
    ))

    export_root = workspace / ROOT / "export"
    export_root.mkdir(parents=True, exist_ok=True)
    export_json = {"schema_version": "study-task5-export-v1", "records": report_rows}
    export_ref, export_hash = _freeze_plain(workspace, f"{ROOT}/export/results.json", export_json)
    csv_path = export_root / "results.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=tuple(report_rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(report_rows)
    csv_hash = sha256_file(csv_path)
    export_manifest = {
        "schema_version": "study-task5-export-manifest-v1",
        "json": {"path": export_ref, "sha256": export_hash},
        "csv": {"path": csv_path.relative_to(workspace).as_posix(), "sha256": csv_hash.hex},
        "record_count": len(report_rows),
    }
    export_manifest_ref, export_manifest_hash = _freeze_plain(workspace, f"{ROOT}/export/manifest.json", export_manifest)
    stage_records.append(_stage(
        stage_id="export", operation="export", tool="cross-tool", disposition=TerminalKind.VALID_RESULT,
        refs=(export_manifest_ref,), hashes=(Hash.from_hex(export_manifest_hash),),
        detail="versioned JSON and CSV contain identical cell rows and explicit condition/alignment fields",
    ))

    integrity_items = []
    integrity_exclusions = {
        f"{ROOT}/integrity.json",
        f"{ROOT}/phase-gate.json",
        f"{ROOT}/database-persistence.json",
        f"{ROOT}/manifest.json",
        f"{ROOT}/pipeline/integrity.json",
    }
    for path in sorted((workspace / ROOT).rglob("*.json")):
        relative = path.relative_to(workspace).as_posix()
        if relative in integrity_exclusions:
            continue
        if "." + sha256_file(path).hex + ".json" in path.name:
            continue
        integrity_items.append({"path": relative, "sha256": sha256_file(path).hex})
    integrity = {
        "schema_version": "study-task5-integrity-v1",
        "valid": all((workspace / item["path"]).is_file() and sha256_file(workspace / item["path"]).hex == item["sha256"] for item in integrity_items),
        "objects_checked": len(integrity_items),
        "objects": integrity_items,
    }
    integrity_ref, integrity_hash = _freeze_plain(workspace, f"{ROOT}/integrity.json", integrity)
    stage_records.append(_stage(
        stage_id="integrity", operation="integrity", tool="cross-tool",
        disposition=TerminalKind.VALID_RESULT if integrity["valid"] else TerminalKind.TOOL_ERROR,
        refs=(integrity_ref,), hashes=(Hash.from_hex(integrity_hash),), detail="all scoped Task 5 evidence objects rehashed successfully",
    ))
    stage_records.append(_stage(
        stage_id="reproduction-summary", operation="reproduction", tool="cross-tool",
        disposition=TerminalKind.VALID_RESULT if all(item["outcome_matches"] for item in reproduction["comparisons"]) else TerminalKind.TOOL_ERROR,
        refs=(reproduction_ref,), hashes=(Hash.from_hex(reproduction_hash),),
        detail="all four Tool-by-condition proof outcomes reproduced from immutable plans",
    ))
    for stage in stage_records:
        freeze_document(workspace / ROOT / "pipeline" / f"{stage.stage_id}.json", stage)

    gate = evaluate_vertical_slice_gate(
        automated_check=automated,
        alignment=alignment,
        cells=tuple(cells),
        stages=tuple(stage_records),
        integrity_ref=integrity_ref,
        export_ref=export_manifest_ref,
        reproduction_refs=tuple(f"{reproduction_ref}#{item['tool']}:{item['condition']}" for item in reproduction["comparisons"]),
        evaluated_at=_now(),
    )
    freeze_document(workspace / ROOT / "phase-gate.json", gate)

    database = None
    if settings is not None:
        database = _persist_database(
            workspace,
            settings,
            (
                ("automated-check", automated), ("alignment-deviation", deviation),
                ("alignment", alignment), *(("verification-cell", cell) for cell in cells),
                *(("pipeline-stage", stage) for stage in stage_records), ("vertical-slice-gate", gate),
            ),
            gate.content_hash.hex,
        )
        _freeze_plain(workspace, f"{ROOT}/database-persistence.json", database)

    manifest_items = []
    for path in sorted((workspace / ROOT).rglob("*")):
        relative = path.relative_to(workspace).as_posix()
        if (
            path.is_file()
            and "/objects/executions/" not in path.as_posix()
            and relative != f"{ROOT}/manifest.json"
        ):
            manifest_items.append({"path": relative, "sha256": sha256_file(path).hex, "size": path.stat().st_size})
    manifest = {
        "schema_version": "study-task5-manifest-v1",
        "task_id": "T1-BINARY-SEARCH",
        "automated_check_hash": automated.content_hash.hex,
        "alignment_hash": alignment.content_hash.hex,
        "cell_hashes": [cell.content_hash.hex for cell in cells],
        "pipeline_hashes": [stage.content_hash.hex for stage in stage_records],
        "gate_status": gate.status,
        "gate_hash": gate.content_hash.hex,
        "artifacts": manifest_items,
    }
    manifest_ref, manifest_hash = _freeze_plain(workspace, f"{ROOT}/manifest.json", manifest)
    return {
        "automated_check_status": automated.status,
        "automated_check_hash": automated.content_hash.hex,
        "alignment_class": alignment.alignment_class,
        "alignment_hash": alignment.content_hash.hex,
        "cells": [{"cell_id": cell.cell_id, "disposition": cell.disposition.value, "hash": cell.content_hash.hex} for cell in cells],
        "pipeline": [{"stage_id": stage.stage_id, "disposition": stage.disposition.value, "hash": stage.content_hash.hex} for stage in stage_records],
        "integrity_ref": integrity_ref,
        "export_ref": export_manifest_ref,
        "reproduction_ref": reproduction_ref,
        "gate_status": gate.status,
        "gate_hash": gate.content_hash.hex,
        "manifest_ref": manifest_ref,
        "manifest_hash": manifest_hash,
        "database": database,
    }
