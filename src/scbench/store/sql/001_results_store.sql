-- PostgreSQL 18 append-only Results Store.
-- Hash layout is shared with scbench.store.client.envelope_preimage.

DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'scbench_store_owner') THEN
        CREATE ROLE scbench_store_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'scbench_app') THEN
        CREATE ROLE scbench_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'scbench_operations') THEN
        CREATE ROLE scbench_operations NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$roles$;

CREATE SCHEMA IF NOT EXISTS results_store AUTHORIZATION scbench_store_owner;
ALTER SCHEMA results_store OWNER TO scbench_store_owner;
REVOKE ALL ON SCHEMA results_store FROM PUBLIC;
GRANT USAGE ON SCHEMA results_store TO scbench_app;

CREATE TABLE IF NOT EXISTS results_store.record_types (
    record_type text PRIMARY KEY
);
ALTER TABLE results_store.record_types OWNER TO scbench_store_owner;

INSERT INTO results_store.record_types(record_type) VALUES
    ('run-record'),
    ('mutation-run-record'),
    ('refused-run-record'),
    ('performance-record'),
    ('sign-off'),
    ('frozen-specification'),
    ('expressibility-judgment'),
    ('participant-metadata'),
    ('assignment-record'),
    ('order-deviation'),
    ('task-start-event'),
    ('specification-review-alert'),
    ('change-request-record'),
    ('derived-metric-record'),
    ('correction-record'),
    ('audit-record'),
    ('integrity-checkpoint'),
    ('integrity-result'),
    ('configuration-lock'),
    ('task-version')
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS results_store.write_counter (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    next_sequence bigint NOT NULL CHECK (next_sequence >= 1)
);
ALTER TABLE results_store.write_counter OWNER TO scbench_store_owner;
INSERT INTO results_store.write_counter(singleton, next_sequence)
VALUES (true, 1)
ON CONFLICT (singleton) DO NOTHING;

CREATE TABLE IF NOT EXISTS results_store.records (
    record_id uuid PRIMARY KEY,
    record_type text NOT NULL REFERENCES results_store.record_types(record_type),
    schema_version text NOT NULL CHECK (length(schema_version) > 0),
    write_sequence bigint NOT NULL UNIQUE CHECK (write_sequence >= 1),
    write_timestamp_utc timestamptz NOT NULL,
    canonical_payload_bytes bytea NOT NULL,
    payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    query_payload jsonb,
    idempotency_key text NOT NULL CHECK (length(idempotency_key) > 0),
    UNIQUE (record_type, idempotency_key)
);
ALTER TABLE results_store.records OWNER TO scbench_store_owner;

CREATE OR REPLACE FUNCTION results_store.reject_immutable_table_change()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, results_store, pg_temp
AS $function$
BEGIN
    RAISE EXCEPTION 'Results Store records are immutable; append a Correction_Record instead'
        USING ERRCODE = '55000';
END
$function$;
ALTER FUNCTION results_store.reject_immutable_table_change() OWNER TO scbench_store_owner;

DROP TRIGGER IF EXISTS records_reject_update_delete ON results_store.records;
CREATE TRIGGER records_reject_update_delete
BEFORE UPDATE OR DELETE ON results_store.records
FOR EACH STATEMENT EXECUTE FUNCTION results_store.reject_immutable_table_change();

DROP TRIGGER IF EXISTS records_reject_truncate ON results_store.records;
CREATE TRIGGER records_reject_truncate
BEFORE TRUNCATE ON results_store.records
FOR EACH STATEMENT EXECUTE FUNCTION results_store.reject_immutable_table_change();

CREATE OR REPLACE VIEW results_store.records_readonly
WITH (security_barrier = true)
AS
SELECT
    record_id,
    record_type,
    schema_version,
    write_sequence,
    write_timestamp_utc,
    canonical_payload_bytes,
    payload_hash,
    content_hash,
    query_payload
FROM results_store.records;
ALTER VIEW results_store.records_readonly OWNER TO scbench_store_owner;

CREATE OR REPLACE VIEW results_store.scientific_records_readonly
WITH (security_barrier = true)
AS
SELECT *
FROM results_store.records_readonly
WHERE record_type NOT IN ('audit-record', 'integrity-checkpoint', 'integrity-result');
ALTER VIEW results_store.scientific_records_readonly OWNER TO scbench_store_owner;

GRANT SELECT ON results_store.records_readonly, results_store.scientific_records_readonly TO scbench_app;
REVOKE ALL ON results_store.records, results_store.write_counter, results_store.record_types FROM PUBLIC;
REVOKE ALL ON results_store.records, results_store.write_counter, results_store.record_types FROM scbench_app;

CREATE OR REPLACE PROCEDURE results_store.append_record(
    IN p_record_type text,
    IN p_schema_version text,
    IN p_canonical_payload_bytes bytea,
    IN p_payload_hash text,
    IN p_query_payload jsonb,
    IN p_idempotency_key text,
    IN p_application_record_id uuid,
    OUT o_record_id uuid,
    OUT o_record_type text,
    OUT o_schema_version text,
    OUT o_write_sequence bigint,
    OUT o_write_timestamp_utc timestamptz,
    OUT o_canonical_payload_bytes bytea,
    OUT o_payload_hash text,
    OUT o_content_hash text,
    OUT o_query_payload jsonb
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, results_store, pg_temp
AS $procedure$
DECLARE
    v_next_sequence bigint;
    v_payload_hash text;
    v_epoch_milliseconds bigint;
    v_envelope_bytes bytea;
    v_existing results_store.records%ROWTYPE;
BEGIN
    IF p_record_type IS NULL OR NOT EXISTS (
        SELECT 1 FROM results_store.record_types AS allowed
        WHERE allowed.record_type = p_record_type
    ) THEN
        RAISE EXCEPTION 'unknown Results Store record type %', p_record_type
            USING ERRCODE = '22023';
    END IF;
    IF p_schema_version IS NULL OR length(p_schema_version) = 0 THEN
        RAISE EXCEPTION 'schema_version cannot be empty' USING ERRCODE = '22023';
    END IF;
    IF p_idempotency_key IS NULL OR length(p_idempotency_key) = 0 THEN
        RAISE EXCEPTION 'idempotency_key cannot be empty' USING ERRCODE = '22023';
    END IF;

    v_payload_hash := encode(
        pg_catalog.sha256(
            pg_catalog.convert_to('record-payload-v1', 'UTF8')
            || pg_catalog.decode('00', 'hex')
            || p_canonical_payload_bytes
        ),
        'hex'
    );
    IF v_payload_hash <> p_payload_hash THEN
        RAISE EXCEPTION 'payload hash does not match canonical payload bytes'
            USING ERRCODE = '22000';
    END IF;
    IF p_query_payload IS NOT NULL AND
       pg_catalog.convert_from(p_canonical_payload_bytes, 'UTF8')::jsonb <> p_query_payload THEN
        RAISE EXCEPTION 'query payload does not decode from canonical payload bytes'
            USING ERRCODE = '22000';
    END IF;

    -- This row lock serializes all appends. Counter changes roll back with inserts.
    SELECT next_sequence INTO v_next_sequence
    FROM results_store.write_counter
    WHERE singleton = true
    FOR UPDATE;

    SELECT * INTO v_existing
    FROM results_store.records
    WHERE record_type = p_record_type AND idempotency_key = p_idempotency_key;
    IF FOUND THEN
        IF v_existing.schema_version <> p_schema_version
           OR v_existing.payload_hash <> p_payload_hash
           OR v_existing.canonical_payload_bytes <> p_canonical_payload_bytes THEN
            RAISE EXCEPTION 'idempotency key already identifies different content'
                USING ERRCODE = '23505';
        END IF;
        o_record_id := v_existing.record_id;
        o_record_type := v_existing.record_type;
        o_schema_version := v_existing.schema_version;
        o_write_sequence := v_existing.write_sequence;
        o_write_timestamp_utc := v_existing.write_timestamp_utc;
        o_canonical_payload_bytes := v_existing.canonical_payload_bytes;
        o_payload_hash := v_existing.payload_hash;
        o_content_hash := v_existing.content_hash;
        o_query_payload := v_existing.query_payload;
        RETURN;
    END IF;

    o_write_sequence := v_next_sequence;
    o_write_timestamp_utc := pg_catalog.date_trunc('milliseconds', pg_catalog.clock_timestamp());
    IF pg_catalog.current_setting('server_version_num')::integer >= 180000 THEN
        EXECUTE 'SELECT pg_catalog.uuidv7()' INTO o_record_id;
    ELSE
        IF p_application_record_id IS NULL OR
           pg_catalog.substring(pg_catalog.replace(p_application_record_id::text, '-', ''), 13, 1) <> '7' THEN
            RAISE EXCEPTION 'PostgreSQL before 18 requires an application-provided UUIDv7'
                USING ERRCODE = '22023';
        END IF;
        o_record_id := p_application_record_id;
    END IF;

    o_record_type := p_record_type;
    o_schema_version := p_schema_version;
    o_canonical_payload_bytes := p_canonical_payload_bytes;
    o_payload_hash := p_payload_hash;
    o_query_payload := p_query_payload;
    v_epoch_milliseconds := pg_catalog.floor(
        extract(epoch FROM o_write_timestamp_utc) * 1000
    )::bigint;
    v_envelope_bytes :=
        pg_catalog.convert_to('record-envelope-v1', 'UTF8') || pg_catalog.decode('00', 'hex')
        || pg_catalog.int4send(pg_catalog.octet_length(pg_catalog.uuid_send(o_record_id)))
        || pg_catalog.uuid_send(o_record_id)
        || pg_catalog.int4send(pg_catalog.octet_length(pg_catalog.convert_to(o_record_type, 'UTF8')))
        || pg_catalog.convert_to(o_record_type, 'UTF8')
        || pg_catalog.int4send(pg_catalog.octet_length(pg_catalog.convert_to(o_schema_version, 'UTF8')))
        || pg_catalog.convert_to(o_schema_version, 'UTF8')
        || pg_catalog.int8send(o_write_sequence)
        || pg_catalog.int8send(v_epoch_milliseconds)
        || pg_catalog.decode(o_payload_hash, 'hex');
    o_content_hash := pg_catalog.encode(pg_catalog.sha256(v_envelope_bytes), 'hex');

    INSERT INTO results_store.records(
        record_id, record_type, schema_version, write_sequence,
        write_timestamp_utc, canonical_payload_bytes, payload_hash,
        content_hash, query_payload, idempotency_key
    ) VALUES (
        o_record_id, o_record_type, o_schema_version, o_write_sequence,
        o_write_timestamp_utc, o_canonical_payload_bytes, o_payload_hash,
        o_content_hash, o_query_payload, p_idempotency_key
    );
    UPDATE results_store.write_counter
    SET next_sequence = v_next_sequence + 1
    WHERE singleton = true;
END
$procedure$;

ALTER PROCEDURE results_store.append_record(
    text, text, bytea, text, jsonb, text, uuid
) OWNER TO scbench_store_owner;
REVOKE ALL ON PROCEDURE results_store.append_record(
    text, text, bytea, text, jsonb, text, uuid
) FROM PUBLIC;
GRANT EXECUTE ON PROCEDURE results_store.append_record(
    text, text, bytea, text, jsonb, text, uuid
) TO scbench_app;

-- The application role can read views and invoke append_record, but cannot alter
-- immutable tables directly. Future objects inherit the same deny-by-default rule.
ALTER DEFAULT PRIVILEGES FOR ROLE scbench_store_owner IN SCHEMA results_store
REVOKE ALL ON TABLES FROM PUBLIC, scbench_app, scbench_operations;
