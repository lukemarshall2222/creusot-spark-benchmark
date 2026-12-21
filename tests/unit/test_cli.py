from typer.testing import CliRunner

from scbench import cli

runner = CliRunner()


def test_version_reports_package_version_and_full_commit(monkeypatch) -> None:
    commit = "0123456789abcdef" * 2 + "01234567"
    monkeypatch.setenv("SCBENCH_GIT_COMMIT", commit)

    result = runner.invoke(cli.app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == f"scbench 0.1.0 ({commit})"
