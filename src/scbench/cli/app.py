"""Command-line entry point for scbench."""

from __future__ import annotations

import os
import subprocess
import sys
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


@app.command("repo-check")
def repo_check_command(
    repository: Path = typer.Option(Path("."), "--repository", "-C", exists=True, file_okay=False),
    pseudonym: str = typer.Option(..., "--pseudonym", envvar="SCBENCH_PARTICIPANT_PSEUDONYM"),
    email: str | None = typer.Option(None, "--email", envvar="SCBENCH_PARTICIPANT_EMAIL"),
    commits: list[str] | None = typer.Argument(None),
) -> None:
    """Reject commits whose Git identities differ from the assigned pseudonym.

    With no commit arguments, read standard server-side pre-receive hook lines
    (``old new ref``) from standard input.
    """

    from scbench.repo.identity import (
        ParticipantGitIdentity,
        check_repository_commits,
        commits_from_receive_updates,
    )

    expected = ParticipantGitIdentity(pseudonym=pseudonym, email=email or pseudonym)
    try:
        selected = tuple(commits or ())
        if not selected:
            selected = commits_from_receive_updates(repository, sys.stdin.read())
        violations = check_repository_commits(repository, selected, expected)
    except (ValueError, subprocess.SubprocessError) as error:
        typer.echo(f"repo-check failed: {error}", err=True)
        raise typer.Exit(code=2) from error
    if violations:
        for commit, failures in sorted(violations.items()):
            for failure in failures:
                typer.echo(f"{commit}: {failure.code}: {failure.message}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"repo-check passed for {len(selected)} commit(s)")


from scbench.cli.commands import register_commands
from scbench.study.cli import register_study_commands
from scbench.worker.cli import register_worker_commands

register_commands(app)
register_study_commands(app)
register_worker_commands(app)
