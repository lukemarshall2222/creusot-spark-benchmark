"""Wire Up checkpoint evaluation and immutable phase-gate artifacts."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, ClassVar, Literal
from uuid import UUID, uuid4

from pydantic import Field

from scbench.core import StrictModel, UtcInstant, canonical_payload_bytes
from scbench.study.app import StudyServices, create_services
from scbench.study.models import ContentAddressedModel


WIREUP_CRITERIA = (
    "concrete-factory-composition",
    "postgresql-18-migrations-role-isolation",
    "filesystem-archive-ready",
    "harmless-capability-submit-query-cancel",
    "persistence-reload",
    "record-export",
    "backup-restore-hash-comparison",
    "record-and-archive-integrity",
)


class WireUpCriterion(StrictModel):
    criterion: str = Field(min_length=1)
    status: Literal["passed", "blocked"]
    detail: str = Field(min_length=1)
    evidence_refs: tuple[str, ...] = ()


class WireUpPhaseGateRecord(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-wireup-phase-gate-v1"
    phase: Literal["wire-up"] = "wire-up"
    evaluation_number: int = Field(ge=1)
    status: Literal["passed", "blocked"]
    criteria: tuple[WireUpCriterion, ...]
    unmet: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    evaluated_at: UtcInstant


def evaluate_wireup_gate(
    criteria: tuple[WireUpCriterion, ...], *, evaluated_at: UtcInstant
) -> WireUpPhaseGateRecord:
    by_name = {item.criterion: item for item in criteria}
    if len(by_name) != len(criteria):
        raise ValueError("Wire Up criteria must be unique")
    missing = [name for name in WIREUP_CRITERIA if name not in by_name]
    extras = sorted(set(by_name) - set(WIREUP_CRITERIA))
    if missing or extras:
        raise ValueError(f"Wire Up criterion set mismatch: missing={missing}, extra={extras}")
    ordered = tuple(by_name[name] for name in WIREUP_CRITERIA)
    unmet = tuple(
        f"{item.criterion}: {item.detail}" for item in ordered if item.status == "blocked"
    )
    evidence = tuple(
        sorted({reference for item in ordered for reference in item.evidence_refs})
    )
    return WireUpPhaseGateRecord(
        evaluation_number=1,
        status="passed" if not unmet else "blocked",
        criteria=ordered,
        unmet=unmet,
        evidence_refs=evidence,
        evaluated_at=evaluated_at,
    )


def freeze_wireup_artifacts(
    workspace: Path, gate: WireUpPhaseGateRecord
) -> dict[str, Any]:
    root = workspace / "study/wireup"
    root.mkdir(parents=True, exist_ok=True)
    payload = canonical_payload_bytes(gate.model_dump(mode="json"))
    stable_gate = root / "phase-gate.json"
    hashed_gate = root / f"phase-gate.{gate.content_hash.hex}.json"
    stable_gate.write_bytes(payload)
    hashed_gate.write_bytes(payload)
    objects = tuple(
        {
            "path": path.relative_to(workspace).as_posix(),
            "byte_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size": path.stat().st_size,
        }
        for path in (stable_gate, hashed_gate)
    )
    manifest_payload = {
        "schema_version": "study-wireup-manifest-v1",
        "phase_gate_hash": gate.content_hash.hex,
        "phase_gate_status": gate.status,
        "objects": objects,
    }
    manifest_hash = hashlib.sha256(canonical_payload_bytes(manifest_payload)).hexdigest()
    manifest = {**manifest_payload, "manifest_sha256": manifest_hash}
    manifest_bytes = canonical_payload_bytes(manifest)
    (root / "manifest.json").write_bytes(manifest_bytes)
    (root / f"manifest.{manifest_hash}.json").write_bytes(manifest_bytes)
    return manifest


def _passed(name: str, detail: str, *refs: str) -> WireUpCriterion:
    return WireUpCriterion(
        criterion=name, status="passed", detail=detail, evidence_refs=tuple(refs)
    )


def _blocked(name: str, error: Exception | str, *refs: str) -> WireUpCriterion:
    detail = str(error) if isinstance(error, str) else f"{type(error).__name__}: {error}"
    return WireUpCriterion(
        criterion=name, status="blocked", detail=detail, evidence_refs=tuple(refs)
    )


def run_wireup_checkpoint(
    workspace: Path,
    *,
    evaluated_at: UtcInstant,
    services: StudyServices | None = None,
) -> tuple[WireUpPhaseGateRecord, dict[str, Any]]:
    """Run every independent Wire Up check and retain exact blockers.

    This function never constructs an in-memory store or worker. A criterion is
    passed only by the concrete factory and configured real endpoints.
    """

    checks: dict[str, WireUpCriterion] = {}
    owned = services is None
    try:
        active = services or create_services()
    except Exception as error:
        active = None
        checks["concrete-factory-composition"] = _blocked(
            "concrete-factory-composition", error
        )
    else:
        class_names = {
            type(active.results_store).__name__,
            type(active.operations_store).__name__,
            type(active.archive).__name__,
            type(active.worker_client).__name__,
        }
        forbidden = [name for name in class_names if "Fake" in name or "InMemory" in name]
        if forbidden:
            checks["concrete-factory-composition"] = _blocked(
                "concrete-factory-composition",
                f"test-double service types resolved: {sorted(forbidden)}",
            )
        else:
            checks["concrete-factory-composition"] = _passed(
                "concrete-factory-composition",
                "scbench.study.app:create_services resolved durable lazy service types",
                "src/scbench/study/app.py",
            )

    initialized = False
    execution_id: UUID | None = None
    terminal_record_id: UUID | None = None
    if active is not None:
        try:
            result = active.initialize()
            initialized = True
            checks["postgresql-18-migrations-role-isolation"] = _passed(
                "postgresql-18-migrations-role-isolation",
                f"clean/idempotent migration verification passed: {result['schema_versions']}",
                "src/scbench/store/sql/001_results_store.sql",
                "src/scbench/ops/sql/001_operations.sql",
            )
            checks["filesystem-archive-ready"] = _passed(
                "filesystem-archive-ready",
                f"filesystem archive initialized at {active.settings.archive_root}",
                str(active.settings.archive_root),
            )
        except Exception as error:
            checks["postgresql-18-migrations-role-isolation"] = _blocked(
                "postgresql-18-migrations-role-isolation", error
            )
            if active.settings.archive_root.is_dir():
                checks["filesystem-archive-ready"] = _passed(
                    "filesystem-archive-ready",
                    f"filesystem archive independently available at {active.settings.archive_root}",
                    str(active.settings.archive_root),
                )
            else:
                checks["filesystem-archive-ready"] = _blocked(
                    "filesystem-archive-ready",
                    f"archive root was not initialized: {active.settings.archive_root}",
                )

        if initialized:
            try:
                submitted = active.worker_router.submit()
                execution_id = submitted.execution_id
                queried = active.worker_router.status(execution_id)
                cancelled = active.worker_router.cancel(execution_id)
                terminal_record_id = cancelled.terminal_record_id
                if queried.capability is None or terminal_record_id is None:
                    raise RuntimeError("capability lifecycle lacked worker response or terminal record")
                checks["harmless-capability-submit-query-cancel"] = _passed(
                    "harmless-capability-submit-query-cancel",
                    f"real worker {queried.worker_identity} answered; lifecycle {execution_id} cancelled without tool execution",
                    f"record:{terminal_record_id}",
                )
            except Exception as error:
                checks["harmless-capability-submit-query-cancel"] = _blocked(
                    "harmless-capability-submit-query-cancel", error
                )
        else:
            checks["harmless-capability-submit-query-cancel"] = _blocked(
                "harmless-capability-submit-query-cancel",
                "durable operations schema was unavailable, so capability submission could not persist",
            )

        if execution_id is not None and terminal_record_id is not None:
            try:
                active.close()
                reloaded = create_services(active.settings)
                entry = reloaded.operations_store.get(execution_id)
                record = reloaded.results_store.get(terminal_record_id)
                if entry.terminal_record_id != terminal_record_id or record.record_type.value != "audit-record":
                    raise RuntimeError("reloaded lifecycle does not reference its immutable terminal record")
                active = reloaded
                checks["persistence-reload"] = _passed(
                    "persistence-reload",
                    f"reloaded operation {execution_id} and immutable record {terminal_record_id}",
                    f"record:{terminal_record_id}",
                )
            except Exception as error:
                checks["persistence-reload"] = _blocked("persistence-reload", error)
        else:
            checks["persistence-reload"] = _blocked(
                "persistence-reload", "capability lifecycle did not produce a persisted terminal record"
            )

        if initialized:
            try:
                export_path = active.settings.export_root / f"wireup-{uuid4()}"
                exported = active.exporter.export(export_path)
                checks["record-export"] = _passed(
                    "record-export",
                    f"exported through sequence {exported.snapshot_highest_sequence}",
                    str(exported.destination),
                )
            except Exception as error:
                checks["record-export"] = _blocked("record-export", error)
        else:
            checks["record-export"] = _blocked(
                "record-export", "PostgreSQL initialization did not complete"
            )

        restore_dsn = os.environ.get("SCBENCH_RESTORE_POSTGRES_DSN")
        restore_archive = os.environ.get("SCBENCH_RESTORE_ARCHIVE_ROOT")
        if initialized and restore_dsn and restore_archive:
            try:
                smoke_id = f"wireup-persistence-{uuid4()}"
                smoke = active.backup_restore.create_persistence_smoke(smoke_id)
                backup_path = active.settings.state_root / "backups" / f"wireup-{uuid4()}"
                manifest = active.backup_restore.backup(backup_path)
                if (
                    not manifest.records
                    or not manifest.correction_chains
                    or not manifest.artifact_manifests
                    or smoke.created_record_count < 3
                    or smoke.created_artifact_count < 1
                ):
                    raise RuntimeError("Wire Up backup did not contain the required non-empty smoke evidence")
                restored = active.backup_restore.restore(
                    backup_path,
                    target_dsn=restore_dsn,
                    target_archive_root=Path(restore_archive),
                )
                if not restored.valid:
                    raise RuntimeError("restore comparison was not valid")
                checks["backup-restore-hash-comparison"] = _passed(
                    "backup-restore-hash-comparison",
                    f"non-empty backup {manifest.content_hash.hex} restored {restored.restored_record_count} records with matching IDs, hashes, sequences, Correction chains, manifests, objects, PostgreSQL ownership/ACLs, and integrity",
                    str(backup_path / "manifest.json"),
                    f"record:{smoke.domain_record_id}",
                    f"record:{smoke.correction_record_id}",
                    f"manifest:{smoke.artifact_manifest_run_id}",
                )
            except Exception as error:
                checks["backup-restore-hash-comparison"] = _blocked(
                    "backup-restore-hash-comparison", error
                )
        else:
            missing = []
            if not initialized:
                missing.append("initialized PostgreSQL 18 source services")
            if not restore_dsn:
                missing.append("SCBENCH_RESTORE_POSTGRES_DSN for an explicitly clean PostgreSQL 18 target")
            if not restore_archive:
                missing.append("SCBENCH_RESTORE_ARCHIVE_ROOT for an explicitly clean archive target")
            checks["backup-restore-hash-comparison"] = _blocked(
                "backup-restore-hash-comparison", "; ".join(missing)
            )

        if initialized:
            try:
                integrity = active.integrity.check()
                if not integrity.report.valid:
                    raise RuntimeError(integrity.report.model_dump_json())
                checks["record-and-archive-integrity"] = _passed(
                    "record-and-archive-integrity",
                    f"integrity passed for {integrity.report.records_checked} records",
                    f"record:{integrity.result_record.record_id}",
                )
            except Exception as error:
                checks["record-and-archive-integrity"] = _blocked(
                    "record-and-archive-integrity", error
                )
        else:
            checks["record-and-archive-integrity"] = _blocked(
                "record-and-archive-integrity", "PostgreSQL initialization did not complete"
            )

    for name in WIREUP_CRITERIA:
        checks.setdefault(name, _blocked(name, "concrete factory could not be created"))
    gate = evaluate_wireup_gate(tuple(checks.values()), evaluated_at=evaluated_at)
    manifest = freeze_wireup_artifacts(workspace, gate)
    if owned and active is not None:
        active.close()
    return gate, manifest
