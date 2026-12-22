# Durable study services

The concrete factory is:

```text
SCBENCH_APPLICATION_FACTORY=scbench.study.app:create_services
```

`create_services()` validates configuration and builds lazy clients. It does not connect, migrate, create directories, start containers, or launch a worker. `scbench study init` is the explicit connection and migration boundary.

## Required factory environment

- `SCBENCH_POSTGRES_DSN`: runtime libpq DSN. The factory opens separate connections and assumes `scbench_app` or `scbench_operations` after connection.
- `SCBENCH_ARCHIVE_ROOT`: absolute durable filesystem archive path.
- `SCBENCH_STATE_ROOT`: absolute operator state path for backups and gate smoke outputs.
- `SCBENCH_EXPORT_ROOT`: absolute export path. Defaults under the state root.

Migration, backup, and restore additionally require `SCBENCH_POSTGRES_ADMIN_DSN`. Inject passwords through the process environment, a libpq passfile, or an operator secret manager. The factory never prints or serializes either DSN.

The optional worker contract is all-or-none: host, port, TLS server name, CA file, controller certificate/key file references, expected worker URI identity, and controller URI identity. The exact variable names are in `.env.example`. A partial worker configuration fails validation. An absent worker remains an explicit Wire Up blocker and is never replaced by an in-process worker.

## Compose

Set `SCBENCH_POSTGRES_PASSWORD_FILE` to an operator-owned file and set `SCBENCH_ARCHIVE_ROOT` to an absolute durable host path. Prefer digest-qualified image values in long-lived environments.

```console
scbench study start
scbench study init
scbench study status
scbench study stop
```

`stop` preserves the PostgreSQL volume and filesystem archive. `--s3` enables the optional S3-compatible profile and its separate secret-file references.

## Backup and restore

```console
scbench study backup /absolute/backup/path
SCBENCH_RESTORE_POSTGRES_DSN=... \
SCBENCH_RESTORE_ARCHIVE_ROOT=/absolute/clean/archive \
  scbench study restore /absolute/backup/path
```

Restore verifies the backup manifest before changing the target, requires clean PostgreSQL/archive endpoints, reapplies role-isolation migrations, compares immutable record IDs and hashes, write sequences, Correction IDs, every archive file, and then runs integrity checks. A mismatch fails the command.

## Wire Up checkpoint

`scbench study wireup-check` runs independent checks even when another prerequisite is unavailable. The gate can pass only with PostgreSQL 18, an authenticated real Linux worker capability endpoint, and explicit clean restore endpoints. Its stable and content-hashed records are written under `study/wireup/`. The harmless capability query does not invoke GNATprove or Creusot and cannot count as real-tool evidence.
