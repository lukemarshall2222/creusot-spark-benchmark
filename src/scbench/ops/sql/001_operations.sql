-- Mutable scheduler state. This schema is intentionally outside Results Store.

CREATE SCHEMA IF NOT EXISTS operations AUTHORIZATION scbench_operations;
ALTER SCHEMA operations OWNER TO scbench_operations;
REVOKE ALL ON SCHEMA operations FROM PUBLIC, scbench_app;
GRANT USAGE ON SCHEMA operations TO scbench_operations;

CREATE TABLE IF NOT EXISTS operations.run_queue (
    execution_id uuid PRIMARY KEY,
    idempotency_key text NOT NULL UNIQUE,
    request_payload jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('queued', 'leased', 'running', 'finalizing', 'terminal')),
    priority integer NOT NULL DEFAULT 0,
    available_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    terminal_record_id uuid
);
ALTER TABLE operations.run_queue OWNER TO scbench_operations;

CREATE TABLE IF NOT EXISTS operations.execution_journal (
    journal_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    execution_id uuid NOT NULL REFERENCES operations.run_queue(execution_id) ON DELETE CASCADE,
    event_kind text NOT NULL,
    event_payload jsonb NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    UNIQUE (execution_id, event_kind, occurred_at)
);
ALTER TABLE operations.execution_journal OWNER TO scbench_operations;

CREATE TABLE IF NOT EXISTS operations.worker_leases (
    execution_id uuid PRIMARY KEY REFERENCES operations.run_queue(execution_id) ON DELETE CASCADE,
    worker_id text NOT NULL,
    lease_token uuid NOT NULL UNIQUE,
    acquired_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    expires_at timestamptz NOT NULL,
    heartbeat_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    CHECK (expires_at > acquired_at)
);
ALTER TABLE operations.worker_leases OWNER TO scbench_operations;

-- Durable immutable dispatch identity and monotonic worker status. The canonical
-- plan is stored before submit acknowledgement, so recovery never reconstructs it.
CREATE TABLE IF NOT EXISTS operations.worker_dispatch (
    worker_execution_id uuid PRIMARY KEY,
    execution_id uuid NOT NULL UNIQUE REFERENCES operations.run_queue(execution_id) ON DELETE CASCADE,
    plan_hash text NOT NULL CHECK (plan_hash ~ '^[0-9a-f]{64}$'),
    canonical_plan_bytes bytea NOT NULL,
    assigned_worker_identity text NOT NULL CHECK (assigned_worker_identity <> ''),
    state text NOT NULL CHECK (state IN (
        'persisted','accepted','preflight','running','cancelling',
        'succeeded','failed','cancelled','refused'
    )),
    lease_expires_at timestamptz NOT NULL,
    heartbeat_sequence bigint NOT NULL DEFAULT 0 CHECK (heartbeat_sequence >= 0),
    heartbeat_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    cancellation_requested boolean NOT NULL DEFAULT false,
    terminal_evidence_digest text CHECK (
        terminal_evidence_digest IS NULL OR terminal_evidence_digest ~ '^[0-9a-f]{64}$'
    ),
    reconciliation_state text NOT NULL DEFAULT 'not-required' CHECK (reconciliation_state IN (
        'not-required','required','querying','resumed','terminal','absent','conflict'
    )),
    reconciliation_reason text,
    reconciliation_started_at timestamptz,
    reconciliation_resolved_at timestamptz,
    CHECK (
        (state IN ('succeeded','failed','cancelled','refused')) =
        (terminal_evidence_digest IS NOT NULL)
    )
);
ALTER TABLE operations.worker_dispatch OWNER TO scbench_operations;

CREATE OR REPLACE FUNCTION operations.enforce_worker_dispatch_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, operations, pg_temp
AS $$
DECLARE
    old_rank integer;
    new_rank integer;
BEGIN
    IF OLD.worker_execution_id <> NEW.worker_execution_id
       OR OLD.execution_id <> NEW.execution_id
       OR OLD.plan_hash <> NEW.plan_hash
       OR OLD.canonical_plan_bytes <> NEW.canonical_plan_bytes
       OR OLD.assigned_worker_identity <> NEW.assigned_worker_identity THEN
        RAISE EXCEPTION 'immutable worker dispatch identity cannot change';
    END IF;
    IF OLD.state IN ('succeeded','failed','cancelled','refused') THEN
        RAISE EXCEPTION 'terminal worker dispatch state is immutable';
    END IF;
    old_rank := CASE OLD.state WHEN 'persisted' THEN 0 WHEN 'accepted' THEN 1
        WHEN 'preflight' THEN 2 WHEN 'running' THEN 3 WHEN 'cancelling' THEN 4 ELSE 5 END;
    new_rank := CASE NEW.state WHEN 'persisted' THEN 0 WHEN 'accepted' THEN 1
        WHEN 'preflight' THEN 2 WHEN 'running' THEN 3 WHEN 'cancelling' THEN 4 ELSE 5 END;
    IF new_rank < old_rank THEN
        RAISE EXCEPTION 'worker dispatch state cannot move backwards';
    END IF;
    IF NEW.heartbeat_sequence < OLD.heartbeat_sequence THEN
        RAISE EXCEPTION 'worker heartbeat sequence cannot move backwards';
    END IF;
    IF OLD.reconciliation_state IN ('absent','conflict','terminal')
       AND NEW.reconciliation_state <> OLD.reconciliation_state THEN
        RAISE EXCEPTION 'resolved reconciliation state is immutable';
    END IF;
    IF NEW.reconciliation_state = 'absent' AND NEW.reconciliation_resolved_at IS NULL THEN
        RAISE EXCEPTION 'replacement-safe absence requires reconciliation resolution time';
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS worker_dispatch_transition ON operations.worker_dispatch;
CREATE TRIGGER worker_dispatch_transition
BEFORE UPDATE ON operations.worker_dispatch
FOR EACH ROW EXECUTE FUNCTION operations.enforce_worker_dispatch_transition();

CREATE TABLE IF NOT EXISTS operations.host_reservations (
    reservation_id uuid PRIMARY KEY,
    execution_id uuid NOT NULL REFERENCES operations.run_queue(execution_id) ON DELETE CASCADE,
    hardware_id text NOT NULL,
    reserved_from timestamptz NOT NULL,
    reserved_until timestamptz NOT NULL,
    exclusive boolean NOT NULL DEFAULT false,
    CHECK (reserved_until > reserved_from),
    UNIQUE (execution_id, hardware_id)
);
ALTER TABLE operations.host_reservations OWNER TO scbench_operations;

CREATE INDEX IF NOT EXISTS run_queue_claim_index
ON operations.run_queue(state, priority DESC, available_at, created_at);
CREATE INDEX IF NOT EXISTS execution_journal_execution_index
ON operations.execution_journal(execution_id, journal_id);
CREATE INDEX IF NOT EXISTS host_reservations_overlap_index
ON operations.host_reservations(hardware_id, reserved_from, reserved_until);

-- One immutable-in-operations host/cpuset pin per scientific measurement series.
CREATE TABLE IF NOT EXISTS operations.performance_series_reservations (
    reservation_id uuid PRIMARY KEY,
    task_id text NOT NULL,
    task_version text NOT NULL,
    hardware_id text NOT NULL,
    cpuset integer[],
    created_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    UNIQUE (task_id, task_version)
);
ALTER TABLE operations.performance_series_reservations OWNER TO scbench_operations;

CREATE TABLE IF NOT EXISTS operations.metric_derivation_queue (
    job_id uuid PRIMARY KEY,
    idempotency_key text NOT NULL UNIQUE,
    trigger text NOT NULL,
    source_record_id uuid NOT NULL,
    correction_record_id uuid,
    configuration_version text,
    configuration_hash text,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'completed', 'failed')),
    created_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp()
);
ALTER TABLE operations.metric_derivation_queue OWNER TO scbench_operations;
CREATE INDEX IF NOT EXISTS metric_derivation_claim_index
ON operations.metric_derivation_queue(state, created_at, job_id);

GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE
ON ALL TABLES IN SCHEMA operations TO scbench_operations;
GRANT USAGE, SELECT, UPDATE
ON ALL SEQUENCES IN SCHEMA operations TO scbench_operations;
REVOKE ALL ON ALL TABLES IN SCHEMA operations FROM PUBLIC, scbench_app;

-- Operations workers have no immutable-table or append-procedure privileges.
REVOKE ALL ON ALL TABLES IN SCHEMA results_store FROM scbench_operations;
REVOKE EXECUTE ON PROCEDURE results_store.append_record(
    text, text, bytea, text, jsonb, text, uuid
) FROM scbench_operations;

ALTER DEFAULT PRIVILEGES FOR ROLE scbench_operations IN SCHEMA operations
REVOKE ALL ON TABLES FROM PUBLIC, scbench_app;
