"""Durable service configuration, lazy clients, migrations, and Compose lifecycle."""

from __future__ import annotations

import os
import shutil
import socket
import ssl
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pydantic import ConfigDict, Field, field_validator

from scbench.archive import FilesystemArchive
from scbench.cli.services import ServiceConfigurationError
from scbench.core import StrictModel
from scbench.ops import PostgreSQLOperationsStore
from scbench.store import PostgreSQLResultsStore


class PrerequisiteUnavailable(RuntimeError):
    """A real external prerequisite is absent; callers must not substitute a fake."""


class StudySettings(StrictModel):
    """Nonsecret endpoint/path contract for the concrete application factory.

    DSNs may refer to secret files or environment-injected credentials. They are
    excluded from repr/serialization to keep command output and gate evidence safe.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    postgres_dsn: str = Field(min_length=1, repr=False, exclude=True)
    postgres_admin_dsn: str | None = Field(default=None, repr=False, exclude=True)
    archive_root: Path
    state_root: Path
    export_root: Path
    compose_file: Path
    compose_project_name: str = Field(default="scbench-study", pattern=r"^[a-z0-9][a-z0-9_-]*$")
    compose_runtime: str | None = None
    container_runtime: str = "podman"
    results_endpoint_identity: str = "postgresql:results_store"
    archive_endpoint_identity: str = "filesystem:raw_artifact_archive"
    worker_host: str | None = None
    worker_port: int | None = Field(default=None, ge=1, le=65535)
    worker_server_name: str | None = None
    worker_ca_file: Path | None = None
    worker_certificate_file: Path | None = None
    worker_key_file: Path | None = Field(default=None, repr=False, exclude=True)
    worker_identity: str | None = None
    controller_identity: str | None = None

    @field_validator("archive_root", "state_root", "export_root", "compose_file")
    @classmethod
    def absolute_paths(cls, value: Path) -> Path:
        if not value.is_absolute():
            raise ValueError("study service paths must be absolute")
        return value

    @property
    def worker_configured(self) -> bool:
        values = (
            self.worker_host,
            self.worker_port,
            self.worker_server_name,
            self.worker_ca_file,
            self.worker_certificate_file,
            self.worker_key_file,
            self.worker_identity,
            self.controller_identity,
        )
        return all(value is not None for value in values)

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None) -> "StudySettings":
        env = dict(os.environ if environment is None else environment)
        root = Path(__file__).resolve().parents[3]

        def required(name: str) -> str:
            value = env.get(name, "").strip()
            if not value:
                raise ServiceConfigurationError(f"missing required environment variable {name}")
            return value

        dsn = required("SCBENCH_POSTGRES_DSN")
        try:
            conninfo_to_dict(dsn)
        except psycopg.Error as error:
            raise ServiceConfigurationError("SCBENCH_POSTGRES_DSN is not a valid PostgreSQL DSN") from error
        admin_dsn = env.get("SCBENCH_POSTGRES_ADMIN_DSN") or None
        if admin_dsn is not None:
            try:
                conninfo_to_dict(admin_dsn)
            except psycopg.Error as error:
                raise ServiceConfigurationError(
                    "SCBENCH_POSTGRES_ADMIN_DSN is not a valid PostgreSQL DSN"
                ) from error

        worker_port_text = env.get("SCBENCH_WORKER_PORT")
        try:
            worker_port = int(worker_port_text) if worker_port_text else None
        except ValueError as error:
            raise ServiceConfigurationError("SCBENCH_WORKER_PORT must be an integer") from error

        try:
            settings = cls(
                postgres_dsn=dsn,
                postgres_admin_dsn=admin_dsn,
                archive_root=Path(required("SCBENCH_ARCHIVE_ROOT")),
                state_root=Path(required("SCBENCH_STATE_ROOT")),
                export_root=Path(env.get("SCBENCH_EXPORT_ROOT", required("SCBENCH_STATE_ROOT") + "/exports")),
                compose_file=Path(env.get("SCBENCH_COMPOSE_FILE", str(root / "deploy/study/compose.yaml"))),
                compose_project_name=env.get("SCBENCH_COMPOSE_PROJECT", "scbench-study"),
                compose_runtime=env.get("SCBENCH_COMPOSE_RUNTIME") or None,
                container_runtime=env.get("SCBENCH_CONTAINER_RUNTIME", "podman"),
                results_endpoint_identity=env.get(
                    "SCBENCH_RESULTS_ENDPOINT_IDENTITY", "postgresql:results_store"
                ),
                archive_endpoint_identity=env.get(
                    "SCBENCH_ARCHIVE_ENDPOINT_IDENTITY", "filesystem:raw_artifact_archive"
                ),
                worker_host=env.get("SCBENCH_WORKER_HOST") or None,
                worker_port=worker_port,
                worker_server_name=env.get("SCBENCH_WORKER_SERVER_NAME") or None,
                worker_ca_file=(Path(env["SCBENCH_WORKER_CA_FILE"]) if env.get("SCBENCH_WORKER_CA_FILE") else None),
                worker_certificate_file=(Path(env["SCBENCH_WORKER_CERT_FILE"]) if env.get("SCBENCH_WORKER_CERT_FILE") else None),
                worker_key_file=(Path(env["SCBENCH_WORKER_KEY_FILE"]) if env.get("SCBENCH_WORKER_KEY_FILE") else None),
                worker_identity=env.get("SCBENCH_WORKER_IDENTITY") or None,
                controller_identity=env.get("SCBENCH_CONTROLLER_IDENTITY") or None,
            )
        except ValueError as error:
            raise ServiceConfigurationError(f"invalid study service configuration: {error}") from error

        worker_values = (
            settings.worker_host,
            settings.worker_port,
            settings.worker_server_name,
            settings.worker_ca_file,
            settings.worker_certificate_file,
            settings.worker_key_file,
            settings.worker_identity,
            settings.controller_identity,
        )
        if any(value is not None for value in worker_values) and not settings.worker_configured:
            raise ServiceConfigurationError(
                "worker TLS configuration is partial; set host, port, server name, CA, certificate, key, worker identity, and controller identity"
            )
        return settings

    def safe_summary(self) -> dict[str, object]:
        return {
            "archive_root": str(self.archive_root),
            "state_root": str(self.state_root),
            "export_root": str(self.export_root),
            "compose_file": str(self.compose_file),
            "compose_project_name": self.compose_project_name,
            "results_endpoint_identity": self.results_endpoint_identity,
            "archive_endpoint_identity": self.archive_endpoint_identity,
            "worker_endpoint_configured": self.worker_configured,
            "worker_identity": self.worker_identity,
        }


class LazyPostgreSQLResultsStore:
    """Real PostgreSQL Results Store with connection creation deferred to first use."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._connection: psycopg.Connection[Any] | None = None
        self._backend: PostgreSQLResultsStore | None = None

    @property
    def connected(self) -> bool:
        return self._connection is not None and not self._connection.closed

    def _store(self) -> PostgreSQLResultsStore:
        if not self.connected:
            self._connection = psycopg.connect(self._dsn, autocommit=True)
            self._connection.execute("SET ROLE scbench_app")
            self._backend = PostgreSQLResultsStore(self._connection)
        assert self._backend is not None
        return self._backend

    def append(self, *args: Any, **kwargs: Any) -> Any:
        return self._store().append(*args, **kwargs)

    def get(self, *args: Any, **kwargs: Any) -> Any:
        return self._store().get(*args, **kwargs)

    def records(self, *args: Any, **kwargs: Any) -> Any:
        return self._store().records(*args, **kwargs)

    def reject_immutable_operation(self, *args: Any, **kwargs: Any) -> Any:
        return self._store().reject_immutable_operation(*args, **kwargs)

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
        self._connection = None
        self._backend = None


class LazyPostgreSQLOperationsStore:
    """Real mutable operations store with a lazy least-role connection."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._connection: psycopg.Connection[Any] | None = None
        self._backend: PostgreSQLOperationsStore | None = None

    @property
    def connected(self) -> bool:
        return self._connection is not None and not self._connection.closed

    def _store(self) -> PostgreSQLOperationsStore:
        if not self.connected:
            self._connection = psycopg.connect(self._dsn, autocommit=True)
            self._connection.execute("SET ROLE scbench_operations")
            self._backend = PostgreSQLOperationsStore(self._connection)
        assert self._backend is not None
        return self._backend

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._store(), name)

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
        self._connection = None
        self._backend = None


class LazyFilesystemArchive:
    """Real filesystem archive whose directories are created only on initialize/use."""

    def __init__(self, root: Path, *, audit_store: Any) -> None:
        self.root = root
        self.audit_store = audit_store
        self._backend: FilesystemArchive | None = None

    @property
    def initialized(self) -> bool:
        return self._backend is not None

    def initialize(self) -> FilesystemArchive:
        if self._backend is None:
            self._backend = FilesystemArchive(self.root, audit_store=self.audit_store)
        return self._backend

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.initialize(), name)


@dataclass(frozen=True, slots=True)
class Migration:
    component: str
    version: int
    path: Path


class MigrationRunner:
    """Apply ordered SQL migrations transactionally and verify installed versions."""

    def __init__(self, dsn: str | None, source_root: Path) -> None:
        self.dsn = dsn
        self.source_root = source_root

    def discover(self) -> tuple[Migration, ...]:
        values: list[Migration] = []
        for component, relative in (
            ("results_store", "store/sql"),
            ("operations", "ops/sql"),
        ):
            directory = self.source_root / relative
            for path in sorted(directory.glob("[0-9][0-9][0-9]_*.sql")):
                values.append(Migration(component, int(path.name[:3]), path))
        for component in ("results_store", "operations"):
            versions = [item.version for item in values if item.component == component]
            if versions != list(range(1, len(versions) + 1)):
                raise ValueError(f"{component} migrations are not contiguous from version 1: {versions}")
        return tuple(values)

    def _dsn(self) -> str:
        if self.dsn is None:
            raise PrerequisiteUnavailable(
                "SCBENCH_POSTGRES_ADMIN_DSN is required for migrations and schema verification"
            )
        return self.dsn

    def apply(self) -> dict[str, int]:
        migrations = self.discover()
        with psycopg.connect(self._dsn(), autocommit=False) as connection:
            if connection.info.server_version < 180000:
                raise PrerequisiteUnavailable(
                    f"PostgreSQL 18 or later is required; observed server_version={connection.info.server_version}"
                )
            with connection.transaction():
                connection.execute("CREATE SCHEMA IF NOT EXISTS scbench_migrations")
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS scbench_migrations.schema_versions ("
                    "component text NOT NULL, version integer NOT NULL CHECK (version > 0), "
                    "script_sha256 text NOT NULL CHECK (script_sha256 ~ '^[0-9a-f]{64}$'), "
                    "applied_at timestamptz NOT NULL DEFAULT clock_timestamp(), "
                    "PRIMARY KEY(component, version))"
                )
            import hashlib

            for migration in migrations:
                script = migration.path.read_bytes()
                digest = hashlib.sha256(script).hexdigest()
                existing = connection.execute(
                    "SELECT script_sha256 FROM scbench_migrations.schema_versions "
                    "WHERE component=%s AND version=%s",
                    (migration.component, migration.version),
                ).fetchone()
                if existing is not None:
                    if existing[0] != digest:
                        raise RuntimeError(
                            f"installed migration {migration.component}/{migration.version} hash differs from source"
                        )
                    continue
                with connection.transaction():
                    connection.execute(script.decode("utf-8"))
                    connection.execute(
                        "INSERT INTO scbench_migrations.schema_versions(component,version,script_sha256) "
                        "VALUES (%s,%s,%s)",
                        (migration.component, migration.version, digest),
                    )
            return self.verify(connection)

    def verify(self, connection: psycopg.Connection[Any] | None = None) -> dict[str, int]:
        owns_connection = connection is None
        current = connection or psycopg.connect(self._dsn(), autocommit=True)
        try:
            if current.info.server_version < 180000:
                raise PrerequisiteUnavailable(
                    f"PostgreSQL 18 or later is required; observed server_version={current.info.server_version}"
                )
            rows = current.execute(
                "SELECT component, max(version), count(*) FROM scbench_migrations.schema_versions "
                "GROUP BY component ORDER BY component"
            ).fetchall()
            versions = {str(component): int(version) for component, version, _count in rows}
            expected = self.discover()
            for component in ("results_store", "operations"):
                source_versions = [item.version for item in expected if item.component == component]
                if versions.get(component) != max(source_versions, default=0):
                    raise RuntimeError(f"{component} schema version does not match migration source")
            checks = {
                "public_cannot_execute_append": not current.execute(
                    "SELECT has_function_privilege('public', "
                    "'results_store.append_record(text,text,bytea,text,jsonb,text,uuid)', 'EXECUTE')"
                ).fetchone()[0],
                "app_cannot_select_base_records": not current.execute(
                    "SELECT has_table_privilege('scbench_app','results_store.records','SELECT')"
                ).fetchone()[0],
                "operations_cannot_select_results": not current.execute(
                    "SELECT has_table_privilege('scbench_operations','results_store.records','SELECT')"
                ).fetchone()[0],
                "app_can_read_view": current.execute(
                    "SELECT has_table_privilege('scbench_app','results_store.records_readonly','SELECT')"
                ).fetchone()[0],
            }
            failed = [name for name, passed in checks.items() if not passed]
            if failed:
                raise RuntimeError(f"database role isolation checks failed: {', '.join(failed)}")
            return versions
        finally:
            if owns_connection:
                current.close()


class ComposeManager:
    """Invoke Docker Compose or Podman Compose without shells or embedded secrets."""

    def __init__(self, settings: StudySettings) -> None:
        self.settings = settings

    def command_prefix(self) -> tuple[str, ...]:
        requested = self.settings.compose_runtime
        if requested:
            parts = tuple(requested.split())
            if parts not in {("docker", "compose"), ("podman", "compose"), ("podman-compose",)}:
                raise ServiceConfigurationError(
                    "SCBENCH_COMPOSE_RUNTIME must be 'docker compose', 'podman compose', or 'podman-compose'"
                )
            if shutil.which(parts[0]) is None:
                raise PrerequisiteUnavailable(f"compose runtime executable is unavailable: {parts[0]}")
            return parts
        if shutil.which("docker"):
            probe = subprocess.run(
                ("docker", "compose", "version"), capture_output=True, text=True, check=False
            )
            if probe.returncode == 0:
                return ("docker", "compose")
        if shutil.which("podman"):
            probe = subprocess.run(
                ("podman", "compose", "version"), capture_output=True, text=True, check=False
            )
            if probe.returncode == 0:
                return ("podman", "compose")
        if shutil.which("podman-compose"):
            return ("podman-compose",)
        raise PrerequisiteUnavailable(
            "no supported Compose runtime is available (docker compose, podman compose, or podman-compose)"
        )

    def _run(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if not self.settings.compose_file.is_file():
            raise ServiceConfigurationError(f"Compose file does not exist: {self.settings.compose_file}")
        command = (
            *self.command_prefix(),
            "-f",
            str(self.settings.compose_file),
            "-p",
            self.settings.compose_project_name,
            *arguments,
        )
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "compose command failed"
            raise RuntimeError(detail)
        return result

    def start(self, *, s3: bool = False) -> str:
        args = ["--profile", "s3", "up", "-d", "--wait"] if s3 else ["up", "-d", "--wait"]
        return self._run(args).stdout.strip() or "study services started and healthy"

    def stop(self) -> str:
        return self._run(("down",)).stdout.strip() or "study services stopped"

    def status(self) -> str:
        return self._run(("ps",)).stdout.strip()


def open_authenticated_tls_socket(settings: StudySettings) -> socket.socket:
    """Open one mTLS worker connection and verify the configured URI SAN."""

    if not settings.worker_configured:
        raise PrerequisiteUnavailable(
            "authenticated Linux worker is not configured; set SCBENCH_WORKER_HOST/PORT/SERVER_NAME, TLS file references, and identities"
        )
    assert settings.worker_host is not None
    assert settings.worker_port is not None
    assert settings.worker_server_name is not None
    assert settings.worker_ca_file is not None
    assert settings.worker_certificate_file is not None
    assert settings.worker_key_file is not None
    assert settings.worker_identity is not None
    for path in (
        settings.worker_ca_file,
        settings.worker_certificate_file,
        settings.worker_key_file,
    ):
        if not path.is_file():
            raise PrerequisiteUnavailable(f"worker TLS file is unavailable: {path}")
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=settings.worker_ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(settings.worker_certificate_file, settings.worker_key_file)
    raw = socket.create_connection((settings.worker_host, settings.worker_port), timeout=10)
    try:
        secured = context.wrap_socket(raw, server_hostname=settings.worker_server_name)
        certificate = secured.getpeercert()
        uri_identities = {
            value for kind, value in certificate.get("subjectAltName", ()) if kind == "URI"
        }
        if uri_identities != {settings.worker_identity}:
            raise ssl.SSLCertVerificationError(
                "worker certificate URI identity differs from SCBENCH_WORKER_IDENTITY"
            )
        secured.settimeout(600)
        return secured
    except Exception:
        raw.close()
        raise
