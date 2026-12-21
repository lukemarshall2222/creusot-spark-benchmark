"""Command-line entry point for scbench."""

from __future__ import annotations

import os
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import typer

app = typer.Typer(help="Run and inspect controlled SPARK/Creusot benchmarks.")


@app.callback()
def main() -> None:
    """Run and inspect controlled SPARK/Creusot benchmarks."""


def package_version() -> str:
    """Return the installed package version."""
    try:
        return version("scbench")
    except PackageNotFoundError:
        from scbench import __version__

        return __version__


def git_commit() -> str:
    """Return the full commit for this source tree, or ``unknown`` outside Git."""
    configured_commit = os.environ.get("SCBENCH_GIT_COMMIT")
    if configured_commit:
        return configured_commit

    package_root = Path(__file__).resolve().parents[2]
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=package_root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return "unknown"
    return result.stdout.strip() or "unknown"


@app.command("version")
def version_command() -> None:
    """Report the package version and full Git commit."""
    typer.echo(f"scbench {package_version()} ({git_commit()})")
