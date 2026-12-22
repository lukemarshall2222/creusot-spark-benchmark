"""Explicit Linux worker service commands."""

from __future__ import annotations

import typer


def register_worker_commands(app: typer.Typer) -> None:
    worker = typer.Typer(help="Operate the authenticated Linux worker service.")
    app.add_typer(worker, name="worker")

    @worker.command("serve")
    def serve() -> None:
        """Serve the versioned worker protocol over mutual TLS."""
        from scbench.worker.server import WorkerServerSettings, WorkerTLSServer

        try:
            settings = WorkerServerSettings.from_environment()
            WorkerTLSServer(settings).serve_forever()
        except (OSError, ValueError) as error:
            typer.echo(f"worker service failed: {type(error).__name__}: {error}", err=True)
            raise typer.Exit(code=1) from error

    @worker.command("healthcheck")
    def healthcheck(
        host: str = typer.Option("127.0.0.1", "--host"),
        port: int = typer.Option(7443, "--port", min=1, max=65535),
    ) -> None:
        """Fail unless the configured worker listener accepts connections."""
        from scbench.worker.server import worker_listener_healthy

        if not worker_listener_healthy(host, port):
            raise typer.Exit(code=1)
        typer.echo("worker listener is accepting connections")
