from __future__ import annotations

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from scbench.study.runtime import MigrationRunner

ROOT = Path(__file__).resolve().parents[2]


def load_yaml(path: Path) -> dict:
    value = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def test_compose_defines_postgresql18_filesystem_and_optional_s3_with_health_and_volumes() -> None:
    compose_path = ROOT / "deploy/study/compose.yaml"
    compose = load_yaml(compose_path)
    services = compose["services"]

    assert set(services) == {"postgres", "archive", "worker", "s3"}
    assert "18.1" in services["postgres"]["image"]
    assert services["s3"]["profiles"] == ["s3"]
    assert all("healthcheck" in services[name] for name in services)
    assert {"postgres18-data", "worker-state", "s3-data"} <= set(compose["volumes"])
    assert "postgres18-data:/var/lib/postgresql" in services["postgres"]["volumes"]
    assert "SCBENCH_ARCHIVE_ROOT" in services["archive"]["volumes"][0]
    assert services["worker"]["platform"] == "${SCBENCH_WORKER_PLATFORM:-linux/arm64}"
    assert services["worker"]["healthcheck"]["test"][:3] == ["CMD", "scbench", "worker"]
    assert "/run/secrets/worker_server_key" == services["worker"]["environment"]["SCBENCH_WORKER_SERVER_KEY_FILE"]
    assert services["postgres"]["environment"]["POSTGRES_PASSWORD_FILE"].startswith("/run/secrets/")
    text = compose_path.read_text(encoding="utf-8")
    assert "POSTGRES_PASSWORD:" not in text
    assert "MINIO_ROOT_PASSWORD:" not in text
    assert ":latest" not in text.lower()
    assert "127.0.0.1:" in text


def test_compose_example_documents_factory_and_only_secret_file_references() -> None:
    text = (ROOT / "deploy/study/.env.example").read_text(encoding="utf-8")

    assert "SCBENCH_APPLICATION_FACTORY=scbench.study.app:create_services" in text
    assert "SCBENCH_POSTGRES_PASSWORD_FILE=" in text
    assert "SCBENCH_S3_SECRET_KEY_FILE=" in text
    assert "SCBENCH_WORKER_SERVER_CERT_FILE=" in text
    assert "SCBENCH_WORKER_SERVER_KEY_FILE=" in text
    assert "SCBENCH_WORKER_PLATFORM=linux/arm64" in text
    assert "POSTGRES_PASSWORD=" not in text


def test_migrations_are_contiguous_ordered_and_component_scoped() -> None:
    source_root = ROOT / "src/scbench"
    discovered = MigrationRunner(None, source_root).discover()

    assert [(item.component, item.version) for item in discovered] == [
        ("results_store", 1),
        ("operations", 1),
        ("operations", 2),
    ]
    assert all(item.path.is_file() for item in discovered)


def test_migration_discovery_rejects_gap(tmp_path: Path) -> None:
    for relative in ("store/sql", "ops/sql"):
        (tmp_path / relative).mkdir(parents=True)
    (tmp_path / "store/sql/001_first.sql").write_text("SELECT 1")
    (tmp_path / "store/sql/003_gap.sql").write_text("SELECT 3")
    (tmp_path / "ops/sql/001_first.sql").write_text("SELECT 1")

    with pytest.raises(ValueError, match="not contiguous"):
        MigrationRunner(None, tmp_path).discover()


def test_ci_gates_external_prerequisites_without_continue_on_error() -> None:
    workflow_path = ROOT / ".github/workflows/ci.yml"
    workflow = load_yaml(workflow_path)
    jobs = workflow["jobs"]

    assert {"unit-property", "postgres18", "worker", "container", "real-tool"} <= set(jobs)
    assert "if" not in jobs["unit-property"]
    for name in ("postgres18", "worker", "container", "real-tool"):
        assert "SCBENCH_RUN_" in str(jobs[name]["if"])
        assert "continue-on-error" not in str(jobs[name])
    summary = str(jobs["prerequisite-semantics"])
    assert "not Wire Up or Real Tools phase evidence" in summary
