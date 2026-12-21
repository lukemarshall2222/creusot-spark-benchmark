from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from scbench.store import PostgreSQLResultsStore, RecordType

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def postgres18_dsn() -> str:
    dsn = os.environ.get("SCBENCH_POSTGRES18_DSN")
    if not dsn:
        pytest.skip(
            "SCBENCH_POSTGRES18_DSN is not set; no explicitly disposable PostgreSQL 18 instance is available"
        )
    with psycopg.connect(dsn, autocommit=True) as connection:
        version = connection.info.server_version
        if version < 180000:
            pytest.skip(f"PostgreSQL 18 or later is required, found server_version={version}")
        existing = connection.execute(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name IN ('results_store', 'operations')"
        ).fetchall()
        if existing:
            pytest.skip(
                "the configured database is not disposable/empty: Task 4 schemas already exist"
            )
        root = Path(__file__).parents[2]
        connection.execute(
            (root / "src/scbench/store/sql/001_results_store.sql").read_text(
                encoding="utf-8"
            )
        )
        connection.execute(
            (root / "src/scbench/ops/sql/001_operations.sql").read_text(
                encoding="utf-8"
            )
        )
    try:
        yield dsn
    finally:
        with psycopg.connect(dsn, autocommit=True) as connection:
            connection.execute("DROP SCHEMA IF EXISTS operations CASCADE")
            connection.execute("DROP SCHEMA IF EXISTS results_store CASCADE")


def _app_connection(dsn: str, *, autocommit: bool = False) -> psycopg.Connection:
    connection = psycopg.connect(dsn, autocommit=autocommit)
    connection.execute("SET ROLE scbench_app")
    return connection


def test_privileges_fixed_search_path_public_revoke_and_role_isolation(
    postgres18_dsn: str,
) -> None:
    with psycopg.connect(postgres18_dsn, autocommit=True) as admin:
        assert not admin.execute(
            "SELECT has_function_privilege('public', "
            "'results_store.append_record(text,text,bytea,text,jsonb,text,uuid)', 'EXECUTE')"
        ).fetchone()[0]
        settings = admin.execute(
            "SELECT proconfig FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname='results_store' AND p.proname='append_record'"
        ).fetchone()[0]
        assert settings == ["search_path=pg_catalog, results_store, pg_temp"]

    with _app_connection(postgres18_dsn, autocommit=True) as app:
        store = PostgreSQLResultsStore(app)
        record = store.append(
            RecordType.RUN,
            "integration-v1",
            {"status": "complete"},
            idempotency_key="privilege-run",
        )
        for statement in (
            "UPDATE results_store.records SET schema_version='changed'",
            "DELETE FROM results_store.records",
            "TRUNCATE results_store.records",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                app.execute(statement)
        app.execute("SET search_path = pg_temp, public")
        second = store.append(
            RecordType.RUN,
            "integration-v1",
            {"status": "second"},
            idempotency_key="search-path-run",
        )
        assert second.write_sequence == record.write_sequence + 1

    with psycopg.connect(postgres18_dsn, autocommit=True) as operations:
        operations.execute("SET ROLE scbench_operations")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            operations.execute("SELECT * FROM results_store.records")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            operations.execute(
                "CALL results_store.append_record(NULL,NULL,NULL,NULL,NULL,NULL,NULL," + ",".join(["NULL"] * 9) + ")"
            )
        operations.execute(
            "INSERT INTO operations.run_queue "
            "(execution_id,idempotency_key,request_payload,state) VALUES (%s,%s,%s,'queued')",
            (uuid4(), "operations-only", Jsonb({"request": "run"})),
        )


def test_concurrent_appends_serialize_with_contiguous_sequences(
    postgres18_dsn: str,
) -> None:
    def append(index: int) -> int:
        with _app_connection(postgres18_dsn) as connection:
            record = PostgreSQLResultsStore(connection).append(
                RecordType.RUN,
                "integration-v1",
                {"index": index},
                idempotency_key=f"concurrent-{index}",
            )
            connection.commit()
            return record.write_sequence

    with ThreadPoolExecutor(max_workers=8) as executor:
        sequences = list(executor.map(append, range(16)))

    ordered = sorted(sequences)
    assert ordered == list(range(ordered[0], ordered[0] + 16))


def test_rollback_is_gapless_and_idempotency_preserves_payload_bytes(
    postgres18_dsn: str,
) -> None:
    rolled_back_sequence: int
    connection = _app_connection(postgres18_dsn)
    try:
        rolled_back = PostgreSQLResultsStore(connection).append(
            RecordType.RUN,
            "integration-v1",
            {"rolled_back": True},
            idempotency_key="rolled-back",
        )
        rolled_back_sequence = rolled_back.write_sequence
        connection.rollback()
    finally:
        connection.close()

    with _app_connection(postgres18_dsn) as committed_connection:
        store = PostgreSQLResultsStore(committed_connection)
        payload = {"unicode": "λ", "bytes-matter": [1, 2, 3]}
        committed = store.append(
            RecordType.RUN,
            "integration-v1",
            payload,
            idempotency_key="byte-retrieval",
        )
        retry = store.append(
            RecordType.RUN,
            "integration-v1",
            payload,
            idempotency_key="byte-retrieval",
        )
        committed_connection.commit()

        assert committed.write_sequence == rolled_back_sequence
        assert retry == committed
        fetched = store.get(committed.record_id)
        assert fetched.canonical_payload_bytes == committed.canonical_payload_bytes
        assert fetched.canonical_payload_bytes == b'{"bytes-matter":[1,2,3],"unicode":"\xce\xbb"}'
