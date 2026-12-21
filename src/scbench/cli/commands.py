"""Typer commands backed only by application services."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer

from scbench.cli.services import (
    CliServices,
    CommandResult,
    ReproductionCommandResult,
    ReproductionState,
    ServiceConfigurationError,
    load_services_from_environment,
)


def services_from_context(context: typer.Context) -> CliServices:
    if context.obj is not None:
        return context.obj
    services = load_services_from_environment()
    context.obj = services
    return services


def _invoke(context: typer.Context, operation: Callable[[CliServices], CommandResult]) -> None:
    try:
        result = operation(services_from_context(context))
    except ServiceConfigurationError as error:
        typer.echo(f"configuration error: {error}", err=True)
        raise typer.Exit(code=2) from error
    except Exception as error:
        typer.echo(f"command failed: {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(result.message)


def register_commands(app: typer.Typer) -> None:
    document_argument = typer.Argument(..., exists=True, dir_okay=False, readable=True)
    controller_app = typer.Typer(help="Diagnose and operate the macOS Controller Host.")
    app.add_typer(controller_app, name="controller")

    @controller_app.command("diagnose")
    def controller_diagnose(
        context: typer.Context,
        document: Path = document_argument,
    ) -> None:
        """Check host support, dependencies, data services, and workers."""
        try:
            result = services_from_context(context).diagnose_controller(document)
        except ServiceConfigurationError as error:
            typer.echo(f"configuration error: {error}", err=True)
            raise typer.Exit(code=2) from error
        except Exception as error:
            typer.echo(f"controller diagnostic failed: {error}", err=True)
            raise typer.Exit(code=1) from error
        typer.echo(
            "detected: "
            f"{result.detected_host.operating_system} "
            f"{result.detected_host.macos_release}/{result.detected_host.architecture}"
        )
        typer.echo(
            "supported: "
            + ", ".join(
                f"{pair.macos_release}/{pair.architecture.value}"
                for pair in result.supported_pairs
            )
        )
        for finding in result.findings:
            typer.echo(f"[{finding.status.value}] {finding.check_id}: {finding.message}")
            if finding.correction:
                typer.echo(f"  correction: {finding.correction}")
        if not result.passed:
            raise typer.Exit(code=1)

    @app.command("corpus-init")
    def corpus_init(context: typer.Context, document: Path = document_argument) -> None:
        """Initialize a versioned corpus through Controller services."""
        _invoke(context, lambda services: services.initialize_corpus(document))

    @app.command("protocol-record")
    def protocol_record(context: typer.Context, document: Path = document_argument) -> None:
        """Append a Task-independent protocol record."""
        _invoke(context, lambda services: services.submit_protocol_record(document))

    @app.command("cancel")
    @app.command("run-cancel")
    def run_cancel(context: typer.Context, run_id: str = typer.Argument(...)) -> None:
        """Request idempotent cancellation of a submitted Run."""
        _invoke(context, lambda services: services.cancel_run(run_id))

    @app.command("status")
    @app.command("run-status")
    def run_status(context: typer.Context, run_id: str = typer.Argument(...)) -> None:
        """Query Run operation status."""
        _invoke(context, lambda services: services.run_status(run_id))

    @app.command("inspect")
    def inspect_record(context: typer.Context, record_id: str = typer.Argument(...)) -> None:
        """Inspect one immutable record through Controller services."""
        _invoke(context, lambda services: services.inspect_record(record_id))

    @app.command("config-register")
    def config_register(context: typer.Context, document: Path = document_argument) -> None:
        """Validate and register one immutable Experiment Configuration lock."""
        _invoke(context, lambda services: services.register_configuration(document))

    @app.command("task-register")
    def task_register(context: typer.Context, document: Path = document_argument) -> None:
        """Validate and register one immutable Task version."""
        _invoke(context, lambda services: services.register_task(document))

    @app.command("sign-off")
    def sign_off(context: typer.Context, document: Path = document_argument) -> None:
        """Append a structured specification Sign_Off."""
        _invoke(context, lambda services: services.submit_sign_off(document))

    @app.command("participant-register")
    def participant_register(context: typer.Context, document: Path = document_argument) -> None:
        """Register anonymized Participant metadata."""
        _invoke(context, lambda services: services.register_participant(document))

    @app.command("assignment-create")
    def assignment_create(context: typer.Context, document: Path = document_argument) -> None:
        """Create and append a Participant assignment."""
        _invoke(context, lambda services: services.create_assignment(document))

    @app.command("run")
    def run(context: typer.Context, document: Path = document_argument) -> None:
        """Submit a Run request using resolved service settings."""
        _invoke(context, lambda services: services.request_run(document))

    @app.command("solver-sweep")
    def solver_sweep(context: typer.Context, document: Path = document_argument) -> None:
        """Submit a Solver_Sweep request."""
        _invoke(context, lambda services: services.request_solver_sweep(document))

    @app.command("mutation")
    def mutation(context: typer.Context, document: Path = document_argument) -> None:
        """Submit a configured Mutation series request."""
        _invoke(context, lambda services: services.request_mutation(document))

    @app.command("change-request")
    def change_request(context: typer.Context, document: Path = document_argument) -> None:
        """Submit a maintenance Change_Request."""
        _invoke(context, lambda services: services.request_change(document))

    @app.command("performance")
    def performance(context: typer.Context, document: Path = document_argument) -> None:
        """Submit a configured performance measurement request."""
        _invoke(context, lambda services: services.request_performance(document))

    @app.command("integrity")
    def integrity(context: typer.Context) -> None:
        """Run and persist a Results Store and archive integrity check."""
        _invoke(context, lambda services: services.check_integrity())

    @app.command("report")
    def report(context: typer.Context, document: Path = document_argument) -> None:
        """Build a report through the report service."""
        _invoke(context, lambda services: services.build_report(document))

    @app.command("export")
    def export(context: typer.Context, document: Path = document_argument) -> None:
        """Publish a validated CSV/JSON export snapshot."""
        _invoke(context, lambda services: services.export_snapshot(document))

    @app.command("reproduce")
    def reproduce(
        context: typer.Context,
        run_id: str = typer.Argument(..., help="Original Run_Record UUID"),
        requester: str = typer.Option(..., "--requester", envvar="SCBENCH_REQUESTER"),
    ) -> None:
        """Re-run one Run_Record from its corrected immutable dependencies."""
        try:
            result: ReproductionCommandResult = services_from_context(context).reproduce(
                run_id, requester
            )
        except ServiceConfigurationError as error:
            typer.echo(f"configuration error: {error}", err=True)
            raise typer.Exit(code=2) from error
        except Exception as error:
            typer.echo(f"reproduction failed: {error}", err=True)
            raise typer.Exit(code=1) from error
        typer.echo(result.message)
        if result.state in {ReproductionState.REFUSED, ReproductionState.MISMATCHED}:
            raise typer.Exit(code=1)
