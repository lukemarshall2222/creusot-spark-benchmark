from __future__ import annotations

import os
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from scbench import cli
from scbench.repo.identity import (
    ParticipantGitIdentity,
    check_commit_identity,
    read_commit_metadata,
    resolve_commit,
)

runner = CliRunner()


def commit(repository: Path, *, author: str, author_email: str, committer: str, committer_email: str) -> str:
    if not (repository / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
    source = repository / "source.txt"
    source.write_text(source.read_text() + "x\n" if source.exists() else "x\n")
    subprocess.run(["git", "add", "source.txt"], cwd=repository, check=True)
    environment = os.environ | {
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": author_email,
        "GIT_COMMITTER_NAME": committer,
        "GIT_COMMITTER_EMAIL": committer_email,
        "GIT_AUTHOR_DATE": "2025-01-02T03:04:05+00:00",
        "GIT_COMMITTER_DATE": "2025-01-02T03:04:06+00:00",
    }
    subprocess.run(
        ["git", "commit", "-q", "-m", "fixture"],
        cwd=repository,
        check=True,
        env=environment,
    )
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_identity_policy_accepts_only_assigned_pseudonymous_author_and_committer(tmp_path: Path) -> None:
    valid = commit(
        tmp_path,
        author="P001",
        author_email="P001@participants.invalid",
        committer="P001",
        committer_email="P001@participants.invalid",
    )
    expected = ParticipantGitIdentity(
        pseudonym="P001", email="P001@participants.invalid"
    )

    assert check_commit_identity(tmp_path, valid, expected) == ()
    invalid = commit(
        tmp_path,
        author="real-name",
        author_email="real@example.com",
        committer="other",
        committer_email="other@example.com",
    )
    codes = {failure.code for failure in check_commit_identity(tmp_path, invalid, expected)}

    assert codes == {
        "git-author-name-mismatch",
        "git-author-email-mismatch",
        "git-committer-name-mismatch",
        "git-committer-email-mismatch",
    }


def test_commit_metadata_keeps_timestamp_and_excludes_identity_fields(tmp_path: Path) -> None:
    oid = commit(
        tmp_path,
        author="P001",
        author_email="P001",
        committer="P001",
        committer_email="P001",
    )

    metadata = read_commit_metadata(tmp_path, oid)
    resolution = resolve_commit(tmp_path, oid[:12])

    assert metadata.commit == oid
    assert str(metadata.committer_timestamp) == "2025-01-02T03:04:06.000Z"
    assert set(metadata.model_dump()) == {"commit", "committer_timestamp"}
    assert resolution.full_commit == oid


def test_repo_check_cli_is_receive_hook_suitable_and_rejects_violation(tmp_path: Path) -> None:
    oid = commit(
        tmp_path,
        author="wrong",
        author_email="wrong",
        committer="P001",
        committer_email="P001",
    )

    result = runner.invoke(
        cli.app,
        ["repo-check", "-C", str(tmp_path), "--pseudonym", "P001", oid],
    )

    assert result.exit_code == 1
    assert "git-author-name-mismatch" in result.stderr
    assert "wrong" not in result.stderr
