from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from scbench.cli import app
from scbench.cli.services import CommandResult, ReproductionCommandResult, ReproductionState

runner = CliRunner()


class RecordingServices:
    def __init__(self, reproduction_state=ReproductionState.MATCHED) -> None:
        self.calls: list[tuple[str, object]] = []
        self.reproduction_state = reproduction_state

    def _document(self, name: str, document: Path) -> CommandResult:
        self.calls.append((name, document))
        return CommandResult(message=f"{name} stored")

    def register_configuration(self, document): return self._document("config", document)
    def register_task(self, document): return self._document("task", document)
    def submit_sign_off(self, document): return self._document("sign-off", document)
    def register_participant(self, document): return self._document("participant", document)
    def create_assignment(self, document): return self._document("assignment", document)
    def request_run(self, document): return self._document("run", document)
    def request_solver_sweep(self, document): return self._document("sweep", document)
    def request_mutation(self, document): return self._document("mutation", document)
    def request_change(self, document): return self._document("change", document)
    def request_performance(self, document): return self._document("performance", document)
    def build_report(self, document): return self._document("report", document)
    def export_snapshot(self, document): return self._document("export", document)

    def check_integrity(self):
        self.calls.append(("integrity", None))
        return CommandResult(message="integrity stored")

    def reproduce(self, run_id: str, requester: str):
        self.calls.append(("reproduce", (run_id, requester)))
        return ReproductionCommandResult(
            message=f"reproduction {self.reproduction_state.value}; required record stored",
            state=self.reproduction_state,
            record_id="record-1",
        )


@pytest.mark.parametrize(
    ("command", "method"),
    [
        ("config-register", "config"),
        ("task-register", "task"),
        ("sign-off", "sign-off"),
        ("participant-register", "participant"),
        ("assignment-create", "assignment"),
        ("run", "run"),
        ("solver-sweep", "sweep"),
        ("mutation", "mutation"),
        ("change-request", "change"),
        ("performance", "performance"),
        ("report", "report"),
        ("export", "export"),
    ],
)
def test_document_commands_dispatch_to_services(tmp_path: Path, command: str, method: str) -> None:
    document = tmp_path / "request.yaml"
    document.write_text("request: value\n")
    services = RecordingServices()

    result = runner.invoke(app, [command, str(document)], obj=services)

    assert result.exit_code == 0, result.output
    assert services.calls == [(method, document)]


def test_integrity_dispatches_to_service() -> None:
    services = RecordingServices()
    result = runner.invoke(app, ["integrity"], obj=services)
    assert result.exit_code == 0
    assert services.calls == [("integrity", None)]


@pytest.mark.parametrize(
    ("state", "exit_code"),
    [
        (ReproductionState.MATCHED, 0),
        (ReproductionState.MISMATCHED, 1),
        (ReproductionState.REFUSED, 1),
    ],
)
def test_reproduce_exit_codes_preserve_required_record_result(state, exit_code) -> None:
    services = RecordingServices(state)

    result = runner.invoke(
        app,
        ["reproduce", "00000000-0000-0000-0000-000000000001", "--requester", "reviewer"],
        obj=services,
    )

    assert result.exit_code == exit_code
    assert "required record stored" in result.output
    assert services.calls == [
        ("reproduce", ("00000000-0000-0000-0000-000000000001", "reviewer"))
    ]


def test_command_fails_clearly_when_service_configuration_is_absent(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("SCBENCH_APPLICATION_FACTORY", raising=False)
    document = tmp_path / "request.yaml"
    document.write_text("request: value\n")

    result = runner.invoke(app, ["run", str(document)])

    assert result.exit_code == 2
    assert "service configuration is absent" in result.output
