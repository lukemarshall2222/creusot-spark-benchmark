"""Freeze Decide-phase records and evaluate its measurable exit gate."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from scbench.core import canonical_payload_bytes
from scbench.study.configuration import StudyConfigBuilder, count_unapproved_values
from scbench.study.decisions import DecisionLedgerService
from scbench.study.models import DecidePhaseGateRecord, DecisionLedger, StudyConfigurationLock, StudyProfile


def evaluate_decide_gate(
    ledger: DecisionLedger,
    profile: StudyProfile,
    lock: StudyConfigurationLock,
    *,
    evaluated_at: date,
) -> DecidePhaseGateRecord:
    ledger_result = DecisionLedgerService().validate_complete(ledger.records)
    lock_result = StudyConfigBuilder().validate_approved(lock)
    payload = json.loads(lock.lock_document)
    unapproved_count = count_unapproved_values(payload)
    approved_count = sum(record.status == "approved" for record in ledger.records)
    unmet: list[str] = []
    if len(ledger.records) != 112 or not ledger_result.valid:
        unmet.append("exactly-112-complete-decisions")
    if approved_count != 112:
        unmet.append("exactly-112-approved-decisions")
    if unapproved_count:
        unmet.append("zero-unapproved-configuration-values")
    if not lock_result.valid:
        unmet.append("schema-valid-configuration-lock")
    if not all((ledger.content_hash, profile.content_hash, lock.content_hash)):
        unmet.append("three-immutable-hashes")
    return DecidePhaseGateRecord(
        phase="decide",
        evaluation_number=1,
        status="passed" if not unmet else "blocked",
        decision_count=len(ledger.records),
        approved_decision_count=approved_count,
        proposed_value_count=unapproved_count,
        schema_valid=lock_result.valid,
        decision_ledger_hash=ledger.content_hash,
        study_profile_hash=profile.content_hash,
        study_configuration_lock_hash=lock.content_hash,
        unmet=tuple(unmet),
        evidence_refs=(
            "study/decisions/decision-ledger.yaml",
            "study/profile.yaml",
            "study/configuration/study-configuration-lock.json",
        ),
        evaluated_at=evaluated_at,
    )


def _yaml_bytes(value: Any) -> bytes:
    yaml = YAML()
    yaml.default_flow_style = False
    yaml.width = 4096
    stream = StringIO()
    yaml.dump(value, stream)
    return stream.getvalue().encode("utf-8")


def _write(path: Path, data: bytes) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    study_index = max(index for index, component in enumerate(path.parts) if component == "study")
    return {
        "path": "/".join(path.parts[study_index:]),
        "byte_sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }


def freeze_decide_artifacts(
    workspace: Path,
    ledger: DecisionLedger,
    profile: StudyProfile,
    lock: StudyConfigurationLock,
    *,
    evaluated_at: date,
) -> tuple[dict[str, Any], DecidePhaseGateRecord]:
    """Write stable and content-addressed records without capability claims."""

    gate = evaluate_decide_gate(ledger, profile, lock, evaluated_at=evaluated_at)
    study_root = workspace / "study"
    ledger_payload = ledger.model_dump(mode="json")
    profile_payload = profile.model_dump(mode="json")
    lock_payload = lock.model_dump(mode="json")
    gate_payload = gate.model_dump(mode="json")

    artifacts: list[dict[str, Any]] = []
    artifacts.append(_write(study_root / "decisions/decision-ledger.yaml", _yaml_bytes(ledger_payload)))
    artifacts.append(_write(
        study_root / f"decisions/decision-ledger.{ledger.content_hash.hex}.json",
        canonical_payload_bytes(ledger_payload),
    ))
    artifacts.append(_write(study_root / "profile.yaml", _yaml_bytes(profile_payload)))
    artifacts.append(_write(
        study_root / f"profiles/profile.{profile.content_hash.hex}.json",
        canonical_payload_bytes(profile_payload),
    ))
    artifacts.append(_write(
        study_root / "configuration/study-configuration-lock.json",
        canonical_payload_bytes(lock_payload),
    ))
    artifacts.append(_write(
        study_root / f"configuration/study-configuration-lock.{lock.content_hash.hex}.json",
        canonical_payload_bytes(lock_payload),
    ))
    artifacts.append(_write(
        study_root / "decide/phase-gate.json",
        canonical_payload_bytes(gate_payload),
    ))
    artifacts.append(_write(
        study_root / f"decide/phase-gate.{gate.content_hash.hex}.json",
        canonical_payload_bytes(gate_payload),
    ))
    manifest_without_hash = {
        "schema_version": "study-decide-manifest-v1",
        "decision_ledger_hash": ledger.content_hash.hex,
        "study_profile_hash": profile.content_hash.hex,
        "study_configuration_lock_hash": lock.content_hash.hex,
        "phase_gate_hash": gate.content_hash.hex,
        "phase_gate_status": gate.status,
        "artifacts": sorted(artifacts, key=lambda item: item["path"]),
    }
    manifest_bytes = canonical_payload_bytes(manifest_without_hash)
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = {**manifest_without_hash, "manifest_sha256": manifest_hash}
    stable_manifest = canonical_payload_bytes(manifest)
    _write(study_root / "decide/manifest.json", stable_manifest)
    _write(study_root / f"decide/manifest.{manifest_hash}.json", stable_manifest)
    return manifest, gate
