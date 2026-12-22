"""scbench command-line application and service boundary."""

from __future__ import annotations

from typing import Any

from scbench.cli.services import (
    CliServices,
    CommandResult,
    ReproductionCommandResult,
    ReproductionState,
    ServiceConfigurationError,
)


def __getattr__(name: str) -> Any:
    """Load the Typer application lazily to keep service factories acyclic."""

    if name in {"app", "git_commit", "package_version"}:
        from importlib import import_module

        app_module = import_module("scbench.cli.app")
        value = getattr(app_module, name)
        globals()[name] = value
        return value
    raise AttributeError(name)


__all__ = [
    "CliServices",
    "CommandResult",
    "ReproductionCommandResult",
    "ReproductionState",
    "ServiceConfigurationError",
    "app",
    "git_commit",
    "package_version",
]
