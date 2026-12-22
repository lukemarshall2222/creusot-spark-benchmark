-- Public operation models use UTC timestamps at millisecond precision.
-- Normalize existing mutable scheduler rows and enforce that precision for all
-- database-generated timestamps.

UPDATE operations.run_queue
SET available_at = date_trunc('milliseconds', available_at),
    created_at = date_trunc('milliseconds', created_at),
    updated_at = date_trunc('milliseconds', updated_at);
ALTER TABLE operations.run_queue
    ALTER COLUMN available_at SET DEFAULT date_trunc('milliseconds', clock_timestamp()),
    ALTER COLUMN created_at SET DEFAULT date_trunc('milliseconds', clock_timestamp()),
    ALTER COLUMN updated_at SET DEFAULT date_trunc('milliseconds', clock_timestamp());

UPDATE operations.execution_journal
SET occurred_at = date_trunc('milliseconds', occurred_at);
ALTER TABLE operations.execution_journal
    ALTER COLUMN occurred_at SET DEFAULT date_trunc('milliseconds', clock_timestamp());

UPDATE operations.worker_leases
SET acquired_at = date_trunc('milliseconds', acquired_at),
    expires_at = date_trunc('milliseconds', expires_at),
    heartbeat_at = date_trunc('milliseconds', heartbeat_at);
ALTER TABLE operations.worker_leases
    ALTER COLUMN acquired_at SET DEFAULT date_trunc('milliseconds', clock_timestamp()),
    ALTER COLUMN heartbeat_at SET DEFAULT date_trunc('milliseconds', clock_timestamp());

UPDATE operations.worker_dispatch
SET lease_expires_at = date_trunc('milliseconds', lease_expires_at),
    heartbeat_at = date_trunc('milliseconds', heartbeat_at),
    reconciliation_started_at = date_trunc('milliseconds', reconciliation_started_at),
    reconciliation_resolved_at = date_trunc('milliseconds', reconciliation_resolved_at);
ALTER TABLE operations.worker_dispatch
    ALTER COLUMN heartbeat_at SET DEFAULT date_trunc('milliseconds', clock_timestamp());

UPDATE operations.host_reservations
SET reserved_from = date_trunc('milliseconds', reserved_from),
    reserved_until = date_trunc('milliseconds', reserved_until);

UPDATE operations.performance_series_reservations
SET created_at = date_trunc('milliseconds', created_at);
ALTER TABLE operations.performance_series_reservations
    ALTER COLUMN created_at SET DEFAULT date_trunc('milliseconds', clock_timestamp());

UPDATE operations.metric_derivation_queue
SET created_at = date_trunc('milliseconds', created_at);
ALTER TABLE operations.metric_derivation_queue
    ALTER COLUMN created_at SET DEFAULT date_trunc('milliseconds', clock_timestamp());
