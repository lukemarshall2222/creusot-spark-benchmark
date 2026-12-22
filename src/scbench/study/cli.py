"""Study service lifecycle, capability, backup, and phase-checkpoint commands."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
import typer
from psycopg.conninfo import conninfo_to_dict

from scbench.cli.services import ServiceConfigurationError, load_services_from_environment
from scbench.core import UtcInstant
from scbench.study.app import StudyServices
from scbench.study.wireup import run_wireup_checkpoint


def _services(context: typer.Context) -> StudyServices:
    candidate = context.obj if context.obj is not None else load_services_from_environment()
    if not isinstance(candidate, StudyServices):
        raise ServiceConfigurationError(
            "study lifecycle commands require scbench.study.app:create_services"
        )
    context.obj = candidate
    return candidate


def _invoke(operation: object) -> None:
    try:
        message = operation()  # type: ignore[operator]
    except ServiceConfigurationError as error:
        typer.echo(f"configuration error: {error}", err=True)
        raise typer.Exit(code=2) from error
    except Exception as error:
        typer.echo(f"study command failed: {type(error).__name__}: {error}", err=True)
        raise typer.Exit(code=1) from error
    if isinstance(message, str):
        typer.echo(message)
    else:
        typer.echo(json.dumps(message, sort_keys=True, default=str))


def register_study_commands(app: typer.Typer) -> None:
    study = typer.Typer(help="Operate durable study services and Wire Up evidence.")
    capability = typer.Typer(help="Run the harmless persisted worker capability lifecycle.")
    study.add_typer(capability, name="capability")
    app.add_typer(study, name="study")

    @study.command("start")
    def start(context: typer.Context, s3: bool = typer.Option(False, "--s3")) -> None:
        """Start PostgreSQL 18 and archive services through Compose."""
        _invoke(lambda: _services(context).compose.start(s3=s3))

    @study.command("stop")
    def stop(context: typer.Context) -> None:
        """Stop the Compose services without deleting persistent volumes."""
        _invoke(lambda: _services(context).compose.stop())

    @study.command("init")
    def initialize(context: typer.Context) -> None:
        """Apply migrations and initialize durable paths explicitly."""
        _invoke(lambda: _services(context).initialize())

    @study.command("status")
    def status(context: typer.Context) -> None:
        """Report real endpoint health and exact unavailable prerequisites."""
        _invoke(lambda: _services(context).service_status().model_dump(mode="json"))

    @study.command("compose-status")
    def compose_status(context: typer.Context) -> None:
        """Report raw Compose service status."""
        _invoke(lambda: _services(context).compose.status())

    @study.command("backup")
    def backup(context: typer.Context, destination: Path = typer.Argument(...)) -> None:
        """Back up PostgreSQL and filesystem archive with one hash manifest."""
        def execute() -> object:
            result = _services(context).backup_restore.backup(destination)
            return {
                "backup_manifest_hash": result.content_hash.hex,
                "destination": str(destination.resolve()),
                "record_count": len(result.records),
            }
        _invoke(execute)

    @study.command("restore")
    def restore(context: typer.Context, backup: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
        """Restore only into explicitly configured clean endpoints."""
        def execute() -> object:
            target_dsn = os.environ.get("SCBENCH_RESTORE_POSTGRES_DSN")
            archive_root = os.environ.get("SCBENCH_RESTORE_ARCHIVE_ROOT")
            if not target_dsn or not archive_root:
                raise ServiceConfigurationError(
                    "set SCBENCH_RESTORE_POSTGRES_DSN and SCBENCH_RESTORE_ARCHIVE_ROOT to explicitly clean targets"
                )
            return _services(context).backup_restore.restore(
                backup,
                target_dsn=target_dsn,
                target_archive_root=Path(archive_root),
            ).model_dump(mode="json")
        _invoke(execute)

    @study.command("backup-restore-smoke")
    def backup_restore_smoke(
        context: typer.Context,
        clean_restore: bool = typer.Option(False, "--clean-restore"),
    ) -> None:
        """Create non-empty evidence and verify backup/restore end to end."""

        def execute() -> object:
            services = _services(context)
            target_dsn = os.environ.get("SCBENCH_RESTORE_POSTGRES_DSN")
            archive_text = os.environ.get("SCBENCH_RESTORE_ARCHIVE_ROOT")
            if not target_dsn or not archive_text:
                raise ServiceConfigurationError(
                    "set SCBENCH_RESTORE_POSTGRES_DSN and SCBENCH_RESTORE_ARCHIVE_ROOT"
                )
            if services.settings.postgres_admin_dsn is None:
                raise ServiceConfigurationError(
                    "SCBENCH_POSTGRES_ADMIN_DSN is required for backup/restore smoke"
                )
            source_identity = conninfo_to_dict(services.settings.postgres_admin_dsn)
            target_identity = conninfo_to_dict(target_dsn)
            identity_fields = ("host", "port", "dbname")
            if all(source_identity.get(name) == target_identity.get(name) for name in identity_fields):
                raise ServiceConfigurationError("restore PostgreSQL endpoint must differ from source")
            restore_archive = Path(archive_text).resolve()
            if restore_archive == services.settings.archive_root.resolve():
                raise ServiceConfigurationError("restore archive endpoint must differ from source")
            if clean_restore:
                with psycopg.connect(target_dsn, autocommit=True) as connection:
                    connection.execute("DROP SCHEMA IF EXISTS operations CASCADE")
                    connection.execute("DROP SCHEMA IF EXISTS results_store CASCADE")
                    connection.execute("DROP SCHEMA IF EXISTS scbench_migrations CASCADE")
                if restore_archive.exists():
                    shutil.rmtree(restore_archive)
            restore_archive.mkdir(parents=True, exist_ok=True)
            services.initialize()
            smoke_id = f"task3-persistence-{uuid4()}"
            smoke = services.backup_restore.create_persistence_smoke(smoke_id)
            backup_path = services.settings.state_root / "backups" / f"task3-{uuid4()}"
            manifest = services.backup_restore.backup(backup_path)
            restored = services.backup_restore.restore(
                backup_path,
                target_dsn=target_dsn,
                target_archive_root=restore_archive,
            )
            return {
                "backup_manifest_hash": manifest.content_hash.hex,
                "backup_path": str(backup_path),
                "source_record_count": len(manifest.records),
                "source_correction_chain_count": len(manifest.correction_chains),
                "source_artifact_manifest_count": len(manifest.artifact_manifests),
                "created_record_count": smoke.created_record_count,
                "created_artifact_count": smoke.created_artifact_count,
                "artifact_hash": smoke.artifact_hash.hex,
                "artifact_manifest_hash": smoke.artifact_manifest_hash.hex,
                **restored.model_dump(mode="json"),
                "valid": restored.valid,
            }

        _invoke(execute)

    @study.command("worker-diagnose")
    def worker_diagnose(context: typer.Context) -> None:
        """Query the configured authenticated Linux worker capability endpoint."""
        _invoke(lambda: _services(context).worker_client.inspect_capability().model_dump(mode="json"))

    @capability.command("submit")
    def capability_submit(context: typer.Context) -> None:
        """Persist a harmless capability lifecycle without launching a Tool."""
        _invoke(lambda: _services(context).worker_router.submit().model_dump(mode="json"))

    @capability.command("status")
    def capability_status(context: typer.Context, execution_id: str = typer.Argument(...)) -> None:
        """Query the real worker and persist its capability observation."""
        _invoke(lambda: _services(context).worker_router.status(execution_id).model_dump(mode="json"))

    @capability.command("cancel")
    def capability_cancel(context: typer.Context, execution_id: str = typer.Argument(...)) -> None:
        """Cancel and terminally persist the harmless lifecycle."""
        _invoke(lambda: _services(context).worker_router.cancel(execution_id).model_dump(mode="json"))

    @study.command("wireup-check")
    def wireup_check(context: typer.Context, workspace: Path = typer.Option(Path("."), "--workspace")) -> None:
        """Run the Wire Up checkpoint and write a content-hashed gate record."""
        def execute() -> object:
            now = datetime.now(timezone.utc)
            gate, manifest = run_wireup_checkpoint(
                workspace.resolve(),
                evaluated_at=UtcInstant(now.replace(microsecond=(now.microsecond // 1000) * 1000)),
                services=_services(context),
            )
            if gate.status != "passed":
                typer.echo(json.dumps(gate.model_dump(mode="json"), sort_keys=True), err=True)
                raise typer.Exit(code=1)
            return {
                "phase_gate_status": gate.status,
                "phase_gate_hash": gate.content_hash.hex,
                "manifest_sha256": manifest["manifest_sha256"],
            }
        _invoke(execute)
