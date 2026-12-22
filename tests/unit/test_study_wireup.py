from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from typer.testing import CliRunner

from scbench import cli
from scbench.core import UtcInstant
from scbench.study.wireup import (
    WIREUP_CRITERIA,
    WireUpCriterion,
    evaluate_wireup_gate,
    freeze_wireup_artifacts,
)


def instant() -> UtcInstant:
    return UtcInstant(datetime(2026, 3, 2, tzinfo=timezone.utc))


def test_wireup_gate_passes_only_when_every_measurable_criterion_passes() -> None:
    criteria = tuple(
        WireUpCriterion(criterion=name, status="passed", detail=f"verified {name}")
        for name in WIREUP_CRITERIA
    )

    gate = evaluate_wireup_gate(criteria, evaluated_at=instant())

    assert gate.status == "passed"
    assert gate.unmet == ()
    assert gate.content_hash is not None


def test_wireup_gate_records_exact_blocker_and_hashed_manifest(tmp_path: Path) -> None:
    criteria = tuple(
        WireUpCriterion(
            criterion=name,
            status="blocked" if name == "harmless-capability-submit-query-cancel" else "passed",
            detail=(
                "SCBENCH_WORKER_HOST/PORT and mTLS identity references are absent"
                if name == "harmless-capability-submit-query-cancel"
                else f"verified {name}"
            ),
        )
        for name in reversed(WIREUP_CRITERIA)
    )

    gate = evaluate_wireup_gate(criteria, evaluated_at=instant())
    manifest = freeze_wireup_artifacts(tmp_path, gate)

    assert gate.status == "blocked"
    assert gate.unmet == (
        "harmless-capability-submit-query-cancel: SCBENCH_WORKER_HOST/PORT and mTLS identity references are absent",
    )
    assert manifest["phase_gate_status"] == "blocked"
    assert (tmp_path / "study/wireup/phase-gate.json").is_file()
    assert (tmp_path / f"study/wireup/phase-gate.{gate.content_hash.hex}.json").is_file()
    assert (tmp_path / f"study/wireup/manifest.{manifest['manifest_sha256']}.json").is_file()


def test_study_cli_exposes_lifecycle_backup_capability_and_checkpoint_commands() -> None:
    result = CliRunner().invoke(cli.app, ["study", "--help"])

    assert result.exit_code == 0
    for command in (
        "start", "stop", "init", "status", "backup", "restore",
        "backup-restore-smoke", "worker-diagnose", "capability", "wireup-check",
    ):
        assert command in result.stdout


def test_worker_cli_exposes_explicit_side_effect_free_service_command() -> None:
    result = CliRunner().invoke(cli.app, ["worker", "--help"])

    assert result.exit_code == 0
    assert "serve" in result.stdout
    assert "healthcheck" in result.stdout


def test_study_cli_missing_environment_fails_as_configuration_not_success(
    monkeypatch,
) -> None:
    for name in (
        "SCBENCH_APPLICATION_FACTORY",
        "SCBENCH_POSTGRES_DSN",
        "SCBENCH_ARCHIVE_ROOT",
        "SCBENCH_STATE_ROOT",
    ):
        monkeypatch.delenv(name, raising=False)

    result = CliRunner().invoke(cli.app, ["study", "status"])

    assert result.exit_code == 2
    assert "configuration error" in result.stderr
    assert "SCBENCH_APPLICATION_FACTORY" in result.stderr
