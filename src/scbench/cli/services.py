"""Service boundary used by every CLI command."""

from __future__ import annotations

import importlib
import os
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from pydantic import Field

from scbench.core import StrictModel
from scbench.controller.diagnostics import ControllerDiagnosticResult


class ServiceConfigurationError(RuntimeError):
    pass


class CommandResult(StrictModel):
    message: str = Field(min_length=1)
    payload: Any | None = None


class ReproductionState(StrEnum):
    MATCHED = "matched"
    MISMATCHED = "mismatched"
    REFUSED = "refused"


class ReproductionCommandResult(CommandResult):
    state: ReproductionState
    record_id: str | None = None


class CliServices(Protocol):
    def diagnose_controller(self, document: Path) -> ControllerDiagnosticResult: ...
    def initialize_corpus(self, document: Path) -> CommandResult: ...
    def register_configuration(self, document: Path) -> CommandResult: ...
    def register_task(self, document: Path) -> CommandResult: ...
    def submit_protocol_record(self, document: Path) -> CommandResult: ...
    def cancel_run(self, run_id: str) -> CommandResult: ...
    def run_status(self, run_id: str) -> CommandResult: ...
    def inspect_record(self, record_id: str) -> CommandResult: ...
    def submit_sign_off(self, document: Path) -> CommandResult: ...
    def register_participant(self, document: Path) -> CommandResult: ...
    def create_assignment(self, document: Path) -> CommandResult: ...
    def request_run(self, document: Path) -> CommandResult: ...
    def request_solver_sweep(self, document: Path) -> CommandResult: ...
    def request_mutation(self, document: Path) -> CommandResult: ...
    def request_change(self, document: Path) -> CommandResult: ...
    def request_performance(self, document: Path) -> CommandResult: ...
    def check_integrity(self) -> CommandResult: ...
    def build_report(self, document: Path) -> CommandResult: ...
    def export_snapshot(self, document: Path) -> CommandResult: ...
    def reproduce(self, run_id: str, requester: str) -> ReproductionCommandResult: ...


def load_services_from_environment() -> CliServices:
    target = os.environ.get("SCBENCH_APPLICATION_FACTORY")
    if not target:
        raise ServiceConfigurationError(
            "service configuration is absent; set SCBENCH_APPLICATION_FACTORY="
            "'module:factory' or invoke the Typer app with a CliServices context object"
        )
    module_name, separator, attribute = target.partition(":")
    if not separator or not module_name or not attribute:
        raise ServiceConfigurationError(
            "SCBENCH_APPLICATION_FACTORY must use the form 'module:factory'"
        )
    try:
        factory = getattr(importlib.import_module(module_name), attribute)
        services = factory()
    except Exception as error:
        raise ServiceConfigurationError(
            f"could not create CLI services from {target!r}: {error}"
        ) from error
    return services
