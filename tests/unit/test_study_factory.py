from __future__ import annotations

import os
from pathlib import Path

import pytest

from scbench.cli.services import ServiceConfigurationError, load_services_from_environment
from scbench.study.app import StudyServices, create_services
from scbench.study.runtime import StudySettings


def settings(tmp_path: Path) -> StudySettings:
    return StudySettings(
        postgres_dsn="postgresql://127.0.0.1:1/scbench",
        archive_root=tmp_path / "archive",
        state_root=tmp_path / "state",
        export_root=tmp_path / "state/exports",
        compose_file=tmp_path / "compose.yaml",
    )


def test_factory_import_resolves_complete_lazy_graph_without_side_effects_or_test_doubles(
    tmp_path: Path,
) -> None:
    configured = settings(tmp_path)
    services = create_services(configured)

    assert isinstance(services, StudyServices)
    assert all(
        callable(getattr(services, name))
        for name in (
            "diagnose_controller", "initialize_corpus", "register_configuration",
            "register_task", "submit_protocol_record", "cancel_run", "run_status",
            "inspect_record", "submit_sign_off", "register_participant",
            "create_assignment", "request_run", "request_solver_sweep",
            "request_mutation", "request_change", "request_performance",
            "check_integrity", "build_report", "export_snapshot", "reproduce",
        )
    )
    required = {
        "results_store",
        "operations_store",
        "archive",
        "configuration_registry",
        "corpus_registry",
        "worker_client",
        "worker_router",
        "orchestrator",
        "gates",
        "metrics",
        "reports",
        "exporter",
        "integrity",
        "reproduction_planner",
        "decision_ledger_service",
        "study_config_builder",
        "migrations",
        "backup_restore",
    }
    assert required <= set(vars(services))
    service_types = {type(value).__name__ for value in vars(services).values()}
    assert not any("Fake" in name or "InMemory" in name for name in service_types)
    assert not services.results_store.connected
    assert not services.operations_store.connected
    assert not configured.archive_root.exists()
    assert not configured.state_root.exists()


def test_documented_environment_factory_value_loads_concrete_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in tuple(os.environ):
        if name.startswith("SCBENCH_WORKER_") or name == "SCBENCH_CONTROLLER_IDENTITY":
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SCBENCH_APPLICATION_FACTORY", "scbench.study.app:create_services")
    monkeypatch.setenv("SCBENCH_POSTGRES_DSN", "postgresql://127.0.0.1:1/scbench")
    monkeypatch.setenv("SCBENCH_ARCHIVE_ROOT", str(tmp_path / "archive"))
    monkeypatch.setenv("SCBENCH_STATE_ROOT", str(tmp_path / "state"))

    services = load_services_from_environment()

    assert isinstance(services, StudyServices)
    assert services.settings.safe_summary()["worker_endpoint_configured"] is False


def test_settings_report_missing_malformed_and_partial_environment_without_secrets(
    tmp_path: Path,
) -> None:
    with pytest.raises(ServiceConfigurationError, match="SCBENCH_POSTGRES_DSN"):
        StudySettings.from_environment({})
    with pytest.raises(ServiceConfigurationError, match="valid PostgreSQL DSN"):
        StudySettings.from_environment(
            {
                "SCBENCH_POSTGRES_DSN": "not a dsn ==",
                "SCBENCH_ARCHIVE_ROOT": str(tmp_path / "archive"),
                "SCBENCH_STATE_ROOT": str(tmp_path / "state"),
            }
        )
    with pytest.raises(ServiceConfigurationError, match="worker TLS configuration is partial"):
        StudySettings.from_environment(
            {
                "SCBENCH_POSTGRES_DSN": "postgresql://localhost/scbench",
                "SCBENCH_ARCHIVE_ROOT": str(tmp_path / "archive"),
                "SCBENCH_STATE_ROOT": str(tmp_path / "state"),
                "SCBENCH_WORKER_HOST": "worker.invalid",
            }
        )


def test_safe_summary_excludes_database_and_worker_key_secrets(tmp_path: Path) -> None:
    configured = settings(tmp_path).model_copy(
        update={"postgres_dsn": "postgresql://user:secret@localhost/scbench"}
    )

    rendered = repr(configured) + str(configured.safe_summary())

    assert "secret" not in rendered
    assert "postgres_dsn" not in rendered
