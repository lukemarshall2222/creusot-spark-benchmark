"""Git commit identity policy for receive hooks and Run pre-start checks."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

from pydantic import Field

from scbench.core import StrictModel, UtcInstant
from scbench.run.models import CheckFailure
from scbench.run.prestart import CheckRegistry, PreStartContext

_ZERO_OID = "0" * 40


class ParticipantGitIdentity(StrictModel):
    pseudonym: str = Field(min_length=1)
    email: str = Field(min_length=1)


class CommitResolution(StrictModel):
    requested: str = Field(min_length=1)
    candidates: tuple[str, ...]
    full_commit: str | None = None


class CommitMetadata(StrictModel):
    """Permitted persisted Git metadata. Identity fields are deliberately absent."""

    commit: str = Field(min_length=40, max_length=40)
    committer_timestamp: UtcInstant


class _CommitIdentity(StrictModel):
    author_name: str
    author_email: str
    committer_name: str
    committer_email: str
    committer_timestamp: UtcInstant


def _git(repository: str | Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *arguments],
        cwd=Path(repository),
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


def resolve_commit(repository: str | Path, requested: str) -> CommitResolution:
    """Resolve a commit prefix while preserving absent versus ambiguous states."""

    try:
        values = _git(repository, "rev-parse", f"--disambiguate={requested}").stdout.splitlines()
    except subprocess.CalledProcessError:
        values = []
    commits: list[str] = []
    for value in values:
        try:
            if _git(repository, "cat-file", "-t", value).stdout.strip() == "commit":
                commits.append(value)
        except subprocess.CalledProcessError:
            continue
    if len(requested) == 40 and not commits:
        try:
            full = _git(repository, "rev-parse", "--verify", f"{requested}^{{commit}}").stdout.strip()
            commits = [full]
        except subprocess.CalledProcessError:
            pass
    unique = tuple(sorted(set(commits)))
    return CommitResolution(
        requested=requested,
        candidates=unique,
        full_commit=unique[0] if len(unique) == 1 else None,
    )


def _identity(repository: str | Path, commit: str) -> _CommitIdentity:
    raw = _git(
        repository,
        "show",
        "-s",
        "--format=%an%x00%ae%x00%cn%x00%ce%x00%cI",
        commit,
    ).stdout.rstrip("\n")
    parts = raw.split("\x00")
    if len(parts) != 5:
        raise ValueError(f"Git returned malformed identity metadata for {commit}")
    timestamp = datetime.fromisoformat(parts[4].replace("Z", "+00:00")).astimezone(timezone.utc)
    timestamp = timestamp.replace(microsecond=(timestamp.microsecond // 1_000) * 1_000)
    return _CommitIdentity(
        author_name=parts[0],
        author_email=parts[1],
        committer_name=parts[2],
        committer_email=parts[3],
        committer_timestamp=UtcInstant(timestamp),
    )


def check_commit_identity(
    repository: str | Path, commit: str, expected: ParticipantGitIdentity
) -> tuple[CheckFailure, ...]:
    identity = _identity(repository, commit)
    failures: list[CheckFailure] = []
    if identity.author_name != expected.pseudonym:
        failures.append(
            CheckFailure(
                code="git-author-name-mismatch",
                message="Git author name does not equal the repository Participant pseudonym",
            )
        )
    if identity.author_email != expected.email:
        failures.append(
            CheckFailure(
                code="git-author-email-mismatch",
                message="Git author email does not equal the repository Participant pseudonymous email",
            )
        )
    if identity.committer_name != expected.pseudonym:
        failures.append(
            CheckFailure(
                code="git-committer-name-mismatch",
                message="Git committer name does not equal the repository Participant pseudonym",
            )
        )
    if identity.committer_email != expected.email:
        failures.append(
            CheckFailure(
                code="git-committer-email-mismatch",
                message="Git committer email does not equal the repository Participant pseudonymous email",
            )
        )
    return tuple(failures)


def read_commit_metadata(repository: str | Path, commit: str) -> CommitMetadata:
    identity = _identity(repository, commit)
    full = _git(repository, "rev-parse", "--verify", f"{commit}^{{commit}}").stdout.strip()
    return CommitMetadata(commit=full, committer_timestamp=identity.committer_timestamp)


def commits_from_receive_updates(
    repository: str | Path, updates: str
) -> tuple[str, ...]:
    """Return commits introduced by standard pre-receive ``old new ref`` lines."""

    commits: set[str] = set()
    for line_number, line in enumerate(updates.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 3:
            raise ValueError(f"invalid pre-receive input on line {line_number}")
        old, new, _ref = fields
        if new == _ZERO_OID:
            continue
        arguments = ["rev-list", new]
        if old == _ZERO_OID:
            arguments.extend(("--not", "--all"))
        else:
            arguments.append(f"^{old}")
        commits.update(_git(repository, *arguments).stdout.splitlines())
    return tuple(sorted(commits))


def check_repository_commits(
    repository: str | Path,
    commits: tuple[str, ...],
    expected: ParticipantGitIdentity,
) -> dict[str, tuple[CheckFailure, ...]]:
    return {
        commit: failures
        for commit in commits
        if (failures := check_commit_identity(repository, commit, expected))
    }


def register_identity_checks(registry: CheckRegistry) -> None:
    @registry.check("git-identity-policy", depends_on=("commit-resolution",))
    def git_identity_policy(context: PreStartContext) -> tuple[CheckFailure, ...]:
        if context.repository_path is None:
            return (
                CheckFailure(
                    code="git-repository-unavailable",
                    message="Solution Git repository is unavailable for identity policy",
                ),
            )
        if context.expected_git_identity is None:
            return (
                CheckFailure(
                    code="participant-pseudonym-unavailable",
                    message="Repository has no assigned Participant pseudonym for Git identity checks",
                ),
            )
        commit = context.state.get("full_commit", context.request.solution_commit)
        if commit is None:
            return ()
        failures = check_commit_identity(
            context.repository_path, commit, context.expected_git_identity
        )
        if not failures:
            context.git_commit_metadata = read_commit_metadata(context.repository_path, commit)
        return failures
