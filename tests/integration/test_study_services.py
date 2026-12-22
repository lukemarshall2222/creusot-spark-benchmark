from __future__ import annotations

import os
import shutil
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from typer.testing import CliRunner

from scbench import cli
from scbench.store import RecordType
from scbench.study.app import create_services
from scbench.study.runtime import StudySettings

pytestmark = pytest.mark.postgres


@pytest.fixture
def concrete_services(tmp_path: Path):
    dsn = os.environ.get("SCBENCH_POSTGRES18_DSN")
    if not dsn:
        pytest.skip(
            "SCBENCH_POSTGRES18_DSN is not set; no explicitly disposable PostgreSQL 18 instance is available"
        )
    with psycopg.connect(dsn, autocommit=True) as connection:
        if connection.info.server_version < 180000:
            pytest.skip(
                f"PostgreSQL 18 or later is required, found server_version={connection.info.server_version}"
            )
        existing = connection.execute(
            "SELECT schema_name FROM information_schema.schemata WHERE schema_name IN "
            "('results_store','operations','scbench_migrations')"
        ).fetchall()
        if existing:
            pytest.skip(f"configured PostgreSQL database is not clean: {existing}")
    configured = StudySettings(
        postgres_dsn=dsn,
        postgres_admin_dsn=dsn,
        archive_root=tmp_path / "archive",
        state_root=tmp_path / "state",
        export_root=tmp_path / "state/exports",
        compose_file=Path(__file__).resolve().parents[2] / "deploy/study/compose.yaml",
    )
    services = create_services(configured)
    try:
        yield services
    finally:
        services.close()
        with psycopg.connect(dsn, autocommit=True) as connection:
            connection.execute("DROP SCHEMA IF EXISTS operations CASCADE")
            connection.execute("DROP SCHEMA IF EXISTS results_store CASCADE")
            connection.execute("DROP SCHEMA IF EXISTS scbench_migrations CASCADE")


def test_concrete_factory_migrates_persists_reloads_exports_backs_up_and_checks_integrity(
    concrete_services,
    tmp_path: Path,
) -> None:
    services = concrete_services
    initialized = services.initialize()
    repeated = services.initialize()
    assert initialized["schema_versions"] == repeated["schema_versions"] == {
        "operations": 2,
        "results_store": 1,
    }

    artifact = services.archive.put_bytes(b"wire-up-artifact")
    record = services.results_store.append(
        RecordType.AUDIT,
        "wireup-integration-v1",
        {"artifact_hash": artifact.content_hash.hex},
        idempotency_key="wireup-integration-record",
    )
    execution_id = uuid4()
    services.operations_store.enqueue(
        execution_id,
        {"operation": "persistence-smoke"},
        idempotency_key=f"persistence-smoke:{execution_id}",
    )
    services.close()

    reloaded = create_services(services.settings)
    assert reloaded.results_store.get(record.record_id).content_hash == record.content_hash
    assert reloaded.operations_store.get(execution_id).request_payload == {
        "operation": "persistence-smoke"
    }
    export = reloaded.exporter.export(tmp_path / "export")
    assert export.snapshot_highest_sequence == record.write_sequence
    integrity = reloaded.integrity.check()
    assert integrity.report.valid

    if shutil.which("pg_dump") is None:
        reloaded.close()
        pytest.skip("pg_dump is unavailable; backup command cannot run on this host")
    backup = reloaded.backup_restore.backup(tmp_path / "backup")
    assert backup.records
    assert reloaded.backup_restore.verify_backup(tmp_path / "backup") == backup
    reloaded.close()


def test_postgresql18_nonempty_restore_replays_acl_ownership_and_migration_ledger(
    concrete_services,
    tmp_path: Path,
) -> None:
    restore_dsn = os.environ.get("SCBENCH_RESTORE_POSTGRES_DSN")
    if not restore_dsn:
        pytest.skip("SCBENCH_RESTORE_POSTGRES_DSN is not set for the disposable restore database")
    if restore_dsn == concrete_services.settings.postgres_admin_dsn:
        pytest.fail("restore PostgreSQL DSN must differ from the source DSN")
    with psycopg.connect(restore_dsn, autocommit=True) as connection:
        if connection.info.server_version < 180000:
            pytest.skip("restore database is not PostgreSQL 18 or later")
        connection.execute("DROP SCHEMA IF EXISTS operations CASCADE")
        connection.execute("DROP SCHEMA IF EXISTS results_store CASCADE")
        connection.execute("DROP SCHEMA IF EXISTS scbench_migrations CASCADE")

    services = concrete_services
    services.initialize()
    smoke = services.backup_restore.create_persistence_smoke("postgres18-restore-regression")
    backup = services.backup_restore.backup(tmp_path / "nonempty-backup")
    restored_archive = tmp_path / "restored-archive"
    try:
        result = services.backup_restore.restore(
            tmp_path / "nonempty-backup",
            target_dsn=restore_dsn,
            target_archive_root=restored_archive,
        )
        assert result.valid
        assert result.restored_record_count >= smoke.created_record_count
        assert result.corrections_match
        assert result.artifact_manifests_match
        assert result.migration_ledger_replayed
        assert result.schema_ownership_valid
        assert backup.correction_chains
        assert backup.artifact_manifests
    finally:
        with psycopg.connect(restore_dsn, autocommit=True) as connection:
            connection.execute("DROP SCHEMA IF EXISTS operations CASCADE")
            connection.execute("DROP SCHEMA IF EXISTS results_store CASCADE")
            connection.execute("DROP SCHEMA IF EXISTS scbench_migrations CASCADE")


def test_study_cli_init_and_status_use_concrete_factory(concrete_services) -> None:
    runner = CliRunner()

    initialized = runner.invoke(cli.app, ["study", "init"], obj=concrete_services)
    status = runner.invoke(cli.app, ["study", "status"], obj=concrete_services)

    assert initialized.exit_code == 0
    assert status.exit_code == 0
    assert '"postgres_reachable": true' in status.stdout
    assert "authenticated-linux-worker" in status.stdout
