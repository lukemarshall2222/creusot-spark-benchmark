from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from scbench import cli
from scbench.cli.services import (
    CommandResult,
    ReproductionCommandResult,
    ReproductionState,
    WorkerRoutedCliServices,
)


class WorkerRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def submit_run(self, document: Path) -> CommandResult:
        self.calls.append(("run", str(document)))
        return CommandResult(
            message="submitted via worker endpoint worker-1",
            payload={"worker_identity": "worker-1", "endpoint_id": "endpoint-1"},
        )

    def status(self, run_id: str) -> CommandResult:
        self.calls.append(("status", run_id))
        return CommandResult(
            message="running; reconciliation_state=resumed; worker=worker-1; endpoint=endpoint-1"
        )

    def cancel(self, run_id: str) -> CommandResult:
        self.calls.append(("cancel", run_id))
        return CommandResult(message="cancellation recorded by worker-1")

    def reproduce(self, run_id: str, requester: str) -> ReproductionCommandResult:
        self.calls.append(("reproduce", f"{run_id}:{requester}"))
        return ReproductionCommandResult(
            message="reproduction dispatched to worker-1",
            state=ReproductionState.MATCHED,
            record_id="record-1",
        )


class ControllerServices:
    pass


def test_macos_run_status_cancel_and_reproduce_route_through_worker_client(tmp_path) -> None:
    document = tmp_path / "run.json"
    document.write_text("{}")
    router = WorkerRouter()
    services = WorkerRoutedCliServices(
        ControllerServices(), router, supported_macos=True
    )
    runner = CliRunner()

    run = runner.invoke(cli.app, ["run", str(document)], obj=services)
    status = runner.invoke(cli.app, ["status", "run-1"], obj=services)
    cancel = runner.invoke(cli.app, ["cancel", "run-1"], obj=services)
    reproduce = runner.invoke(
        cli.app,
        ["reproduce", "00000000-0000-0000-0000-000000000001", "--requester", "reviewer"],
        obj=services,
    )

    assert [run.exit_code, status.exit_code, cancel.exit_code, reproduce.exit_code] == [0, 0, 0, 0]
    assert "reconciliation_state=resumed" in status.stdout
    assert router.calls == [
        ("run", str(document)),
        ("status", "run-1"),
        ("cancel", "run-1"),
        ("reproduce", "00000000-0000-0000-0000-000000000001:reviewer"),
    ]
    combined = run.stdout + status.stdout + cancel.stdout + reproduce.stdout
    assert "token" not in combined.lower()
    assert "credential" not in combined.lower()


def test_worker_routing_refuses_unsupported_macos(tmp_path) -> None:
    document = tmp_path / "run.json"
    document.write_text("{}")
    services = WorkerRoutedCliServices(
        ControllerServices(), WorkerRouter(), supported_macos=False
    )

    result = CliRunner().invoke(cli.app, ["run", str(document)], obj=services)

    assert result.exit_code == 2
    assert "supported macOS" in result.stderr
