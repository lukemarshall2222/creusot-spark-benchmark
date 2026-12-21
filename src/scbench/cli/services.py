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


class MacOSWorkerCommandRouter(Protocol):
    """Control-plane operations that must cross the authenticated worker client."""

    def submit_run(self, document: Path) -> CommandResult: ...
    def status(self, run_id: str) -> CommandResult: ...
    def cancel(self, run_id: str) -> CommandResult: ...
    def reproduce(self, run_id: str, requester: str) -> ReproductionCommandResult: ...


class WorkerRoutedCliServices:
    """Route scientific operations through workers on a supported macOS host.

    Controller-only operations continue through the existing application service.
    The router's payloads may contain endpoint/worker IDs and reconciliation state,
    but this boundary has no credential fields.
    """

    def __init__(
        self,
        controller_services: CliServices,
        worker_router: MacOSWorkerCommandRouter,
        *,
        supported_macos: bool,
    ) -> None:
        self.controller_services = controller_services
        self.worker_router = worker_router
        self.supported_macos = supported_macos

    def _require_supported(self) -> None:
        if not self.supported_macos:
            raise ServiceConfigurationError(
                "worker-routed operation requires a configured supported macOS host"
            )

    def request_run(self, document: Path) -> CommandResult:
        self._require_supported()
        return self.worker_router.submit_run(document)

    def run_status(self, run_id: str) -> CommandResult:
        self._require_supported()
        return self.worker_router.status(run_id)

    def cancel_run(self, run_id: str) -> CommandResult:
        self._require_supported()
        return self.worker_router.cancel(run_id)

    def reproduce(self, run_id: str, requester: str) -> ReproductionCommandResult:
        self._require_supported()
        return self.worker_router.reproduce(run_id, requester)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.controller_services, name)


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
