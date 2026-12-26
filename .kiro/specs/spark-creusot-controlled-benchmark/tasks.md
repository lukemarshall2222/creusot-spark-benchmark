# Implementation Plan: SPARK/Creusot Controlled Benchmark Harness

## Overview

The harness is the Python package `scbench` under `src/`. It targets Python 3.14, with 3.13 as the minimum, and follows the design: Pydantic v2 models and generated JSON Schemas, a Typer CLI, PostgreSQL 18 or later for the append-only Results_Store plus a separate mutable `operations` schema, a content-addressed artifact archive with Parquet detail objects, rootless Podman with staged containers, Polars/PyArrow with Plotly and Jinja2 for reports, and pytest with Hypothesis for tests.

The tool-neutral core comes first. A fake adapter and a fake container runtime let most of the system be built and tested without real tool images. The real GNATprove and Creusot adapters, their golden fixtures and the pinned-container tests come last.

Open Questions stay open. Configuration fields that depend on them carry `status: proposed | approved`, and study Runs refuse proposed values (task 2.4). The two design-level questions (scored proof-certificate mode and query-mutation control replay) are configuration policies of the same kind. No task picks an answer; where behavior depends on one, the task reads the configured policy.

All tasks are required, including every test task.

## Tasks

- [x] 1. Set up the project skeleton and common value types
  - [x] 1.1 Create the Python project skeleton
    - Create `pyproject.toml` requiring Python 3.13 or later (3.14 recommended), with Pydantic v2, Typer, psycopg 3, ruamel.yaml, Polars, PyArrow, Plotly, Jinja2, pytest and Hypothesis, and DuckDB as an optional extra
    - Create the `src/scbench` package and a `tests/` tree with `unit`, `property`, `golden`, `integration` and `e2e` folders
    - Register a Hypothesis profile with `max_examples >= 100` in `tests/conftest.py`, and pytest markers `postgres`, `containers` and `linux_host` for suites that need a database, the pinned images or a scored Linux host
    - Add a Typer app `scbench` with a `version` command that reports the System version as the package version plus the full git commit
    - _Requirements: 23.1_

  - [x] 1.2 Implement common value types and closed enums in `scbench/core/`
    - `Hash`, `UtcInstant` (UTC, millisecond precision), `DurationMs` (integer milliseconds), and tagged CPU-time and wall-clock values
    - `Unavailable[T]` with the states value, unavailable and not_applicable, each non-value state carrying a reason code
    - `SourceLocation`, `EvidenceRef`, `VersionedRuleRef`, and `DetailObjectRef` (role, row count, schema version, byte size, hash)
    - Closed enums for Tool, Experimental_Condition, Property_Level, Track, Integer_Semantics, Termination_Scope, permissions, seed source, port direction, Run_Status, Task_Outcome, Goal_Outcome, Goal_Category, Attempt_Result, Line_Class, Arm, Expressibility, Proof_Cache state, the interactive label (fully automatic, interactive, undetermined), Mutation kind (including `control`), and the 16 Exclusion_Flag reason codes
    - A base model that rejects unknown fields
    - _Requirements: 1.3, 15.8, 17.1, 19.4, 20.2, 22.1, 35.1, 45.5_

  - [x] 1.3 Implement canonical JSON and domain-separated hashing in `scbench/core/canonical.py`
    - RFC 8785-style serialization: sorted object keys, list order kept, a helper that sorts set-like collections, rejection of NaN and infinity
    - Encode every decimal and every integer outside `[-(2^53-1), 2^53-1]` as a schema-tagged decimal string, never as a JSON number
    - One function produces the canonical payload bytes that the Results_Store stores verbatim; `content_hash(domain, payload_bytes)` computes SHA-256 over `domain || NUL || bytes` and returns lowercase hex
    - _Requirements: 1.4, 13.2, 31.2_

  - [x] 1.4 Write unit tests for value types and canonicalization
    - Unicode strings, reordered maps, integers at and beyond the safe range, decimals, non-finite rejection, and that unavailable, not applicable and zero stay distinct after serialization
    - _Requirements: 1.4, 13.2, 45.5_

- [x] 2. Implement the Experiment_Configuration loader, lock document and hash
  - [x] 2.1 Implement the strict YAML loader in `scbench/config/loader.py`
    - Reject duplicate keys, unknown keys, anchors and aliases, implicit timestamps and non-finite numbers
    - Reject large integers and decimals written as plain numbers where the schema requires decimal strings
    - Report every error with its document path in one result
    - _Requirements: 8.3_

  - [x] 2.2 Define the Experiment_Configuration schema models in `scbench/config/models.py`
    - Tools with platform-specific Container_Image manifest digests and optional index digests, adapters, and Hardware_Classes (CPU architecture and model, cores, memory, kernel, OCI runtime, bare metal or VM type, frequency governor, turbo/boost state, SMT state, optional cpuset)
    - Per-Task Prover_Settings entries per Tool and Experimental_Condition, Prover_Strategy_Alignment, the ordered list of allowed Controlled strategy modes per Tool, out-of-the-box defaults with sources (including the Why3find calibration policy), the Shared_Solver_Set with expected executable and runtime-closure identities, the launcher policy, and Solver_Driver references
    - Proof_Affecting_Switches with read locations, Proof_Cache_Locations with proof-state classes, the proof-certificate mode policy (Why3find `-u` or `-f`, GNATprove session and manifest hints), Test_Configurations, run-level budgets, normal completion exit statuses, and Expected_Artifact_Lists
    - The build-code policy (crate allowlist, vendored-crate hashes, procedural-macro allowlist, Ada project restrictions) and the tracer selection with its approved privileges
    - Vocabularies and versioned rule references: goal outcome mapping, Goal_Category_Mapping, goal counting stage, Classification_Rules, Escape_Hatch_Catalog, Encoding_Counting_Rules, interactive-proof rules, Borrow_Attribution_Rules, AoRTE_Goal_Sets, specification extraction rules, goal-matching rules
    - Participants and Pilot membership, Counterbalancing_Design, training-hour tolerance, effort-clock settings, Mutation settings including the control-replay policy, Repair time budget, performance settings including the qualifying Experimental_Condition and Property_Level, and statistics, export and reproduction-tolerance settings
    - An `Approvable[T]` wrapper carrying `status: proposed | approved` on every field that depends on an Open Question or a design-level question
    - Generate the JSON Schema from the models and store it under a schema version
    - _Requirements: 5.4, 6.2, 6.4, 7.8, 9.4, 10.10, 12.7, 16.8, 43.2_

  - [x] 2.3 Implement expansion, the canonical lock document and the configuration hash in `scbench/config/lock.py`
    - Expand every default and referenced policy into explicit values; convert durations to integer milliseconds; sort set-like collections; keep order where it affects behavior, such as solver strategy
    - Serialize with the canonicalizer of task 1.3, so large integers and decimals in the lock are strings
    - Compute the hash as SHA-256 over `"experiment-configuration-v1\0" || canonical JSON`
    - Store source YAML, lock document, schema version, configuration version and hash through a registry storage interface, with an in-memory implementation for now
    - _Requirements: 8.1, 8.3_

  - [x] 2.4 Implement the approval check for proposed values in `scbench/config/approval.py`
    - Given a run kind and the configuration fields its settings depend on, list every field whose status is `proposed`
    - Return a pre-start failure for study Runs that names each proposed field; allow Pilot Runs and mark them for the pilot flag
    - _Requirements: 8.6, 38.1, 38.2_

  - [x] 2.5 Write unit tests for the loader, lock and approval check
    - Duplicate and unknown keys, aliases, timestamps and large numbers; expansion is idempotent; the hash is stable under key reordering; proposed-field detection
    - _Requirements: 8.1, 8.3_

- [x] 3. Implement the corpus registry and Task validation
  - [x] 3.1 Define the Task definition and TaskVersion models in `scbench/corpus/models.py`
    - Every field of Requirement 1 criteria 1 and 6, Track 2 and Track 7 feature tags, Track 7 concurrency properties with IDs, the Workload with expected outputs, and the Unverified_Baseline reference with its language
    - Test_Vectors with Test_Vector ID, typed JSON or content-addressed binary input, and exactly one of expected output or expected error kind
    - _Requirements: 1.1, 1.6, 2.5, 2.6, 3.1, 43.9_

  - [x] 3.2 Implement Task validation that collects every error in `scbench/corpus/validation.py`
    - Missing or empty fields, invalid enum values, Track-specific rules, Test_Vector rules, vocabulary membership, and Prover_Settings references that must resolve in the current configuration version
    - Return all independently detectable errors together
    - _Requirements: 1.2, 1.3, 1.10, 2.1, 2.2, 2.7, 3.2, 3.5_

  - [x] 3.3 Implement Task registration, content hashing and versioning in `scbench/corpus/registry.py`
    - Compute the semantic content hash over every field of Requirement 1 criteria 1 and 6, and store the Task version in one transaction
    - Store a new version when content differs; reject a reused version identifier with a different hash; handle unchanged content under a new identifier by the configured policy
    - Add `resolve_task_version(task_id, version)`, which returns exactly one stored Task version of Track 1, 2, 3, 4 or 7; Run, Base_Run, Mutation_Run and Change_Request references use it
    - _Requirements: 1.4, 1.5, 1.7, 1.8, 1.9, 3.3_

  - [x] 3.4 Write property test for Task registration
    - **Property 1: Task registration is atomic and complete**
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.6, 1.9, 1.10, 2.1, 2.2, 2.5, 2.6, 2.7, 3.1, 3.2, 3.5**

  - [x] 3.5 Write property test for Task content hashing
    - **Property 2: Task content addressing is deterministic and sensitive**
    - **Validates: Requirements 1.4, 1.5, 3.3**

  - [x] 3.6 Write property test for Task version retrieval
    - **Property 3: Stored Task versions remain retrievable unchanged**
    - **Validates: Requirements 1.5, 1.7, 1.8**

- [x] 4. Implement the append-only Results_Store and the operations schema
  - [x] 4.1 Create the PostgreSQL 18 schema and append procedure under `scbench/store/sql/`
    - Migrations for immutable record tables that store the canonical payload bytes verbatim (`bytea`), the payload hash and an optional `jsonb` copy for queries, plus a singleton counter row and read-only views
    - A security-definer `append_record` procedure with a fixed `search_path` (trusted schemas, then `pg_temp`) and PUBLIC execute revoked
    - The procedure locks the counter and assigns a UUIDv7 record ID (built-in `uuidv7()`, or an application-generated value when configured for an older server), the next write sequence without gaps, and the server UTC timestamp
    - The procedure computes the envelope content hash over the documented fixed binary layout of record ID, record type, schema version, write sequence, write timestamp and payload hash, so no JSON canonicalization runs in SQL; it enforces a unique `(record_type, idempotency_key)`
    - An application role with no UPDATE, DELETE or TRUNCATE rights on immutable tables
    - Record types for every type in Requirement 13 criterion 1, plus audit records and integrity checkpoints
    - _Requirements: 13.1, 13.2, 13.3_

  - [x] 4.2 Create the mutable `operations` schema in `scbench/ops/`
    - Tables for the run queue, execution journal, worker leases and host reservations, owned by a separate role with no rights on immutable tables
    - Operations rows never consume Results_Store write sequences and are never exported; only terminal records and required audit records cross into the Results_Store
    - _Requirements: 10.4, 10.7, 43.5_

  - [x] 4.3 Implement the Results_Store client in `scbench/store/client.py`
    - `RecordEnvelope[T]` model; the application validates the payload, produces canonical payload bytes and the payload hash, and calls `append_record`
    - Recompute the payload hash and the envelope hash after insert; retry idempotently by key
    - Reject modify, overwrite and delete requests with an immutability error, and append an audit record with requester, record ID, operation and UTC time that analysts can read
    - An in-memory implementation with the same interface and the same hash layout for unit and property tests
    - Switch the configuration and Task registries from in-memory storage to the Results_Store
    - _Requirements: 13.1, 13.2, 13.3, 13.8_

  - [x] 4.4 Implement Correction_Records and effective views in `scbench/store/corrections.py`
    - Validation: the target exists, the field exists, the field is not an envelope field or the Experimental_Condition, reason and corrector are present, the original-value hash is current, and any added Exclusion_Flag code is in the closed enum
    - Fold Corrections in ascending write sequence so the highest wins per field; effective views carry the original record ID, the original values and every Correction ID; corrections to Correction_Records are disabled by default
    - Log rejected Corrections as audit records
    - _Requirements: 4.7, 13.4, 13.5, 13.9, 35.6, 35.8_

  - [x] 4.5 Implement the integrity check in `scbench/store/integrity.py`
    - Recompute each payload hash from the stored payload bytes and each envelope hash from the fixed layout; report the count checked and each mismatch
    - Report write-sequence gaps from 1 to the highest number, and Correction_Records and derived metric records that reference absent records
    - Append checkpoint records with the highest sequence and its hash, in a form that can be signed and published; append the integrity result as a record and never repair in place
    - _Requirements: 13.6, 13.10_

  - [x] 4.6 Write property test for append-only behavior
    - Hypothesis rule-based state machine comparing the store with the in-memory model
    - **Property 11: Append-only writes preserve every prior record**
    - **Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.7**

  - [x] 4.7 Write property test for record envelopes
    - **Property 12: Record envelopes have unique contiguous identities and valid hashes**
    - **Validates: Requirements 13.2, 13.6, 13.10**

  - [x] 4.8 Write property test for Correction folding
    - **Property 13: Correction folding is deterministic and non-destructive**
    - **Validates: Requirements 4.7, 13.4, 13.5, 13.9, 35.6, 45.7, 48.10**

  - [x] 4.9 Write integration tests against a disposable PostgreSQL instance
    - Marked `postgres`. The application role cannot update, delete or truncate; the procedure's `search_path` cannot be redirected; PUBLIC cannot execute it; the operations role cannot touch immutable tables
    - Concurrent appends serialize; a rolled-back append leaves no sequence gap; idempotency keys prevent duplicates; stored payload bytes come back byte-for-byte
    - _Requirements: 13.2, 13.3, 13.8_

- [x] 5. Implement the raw artifact archive and the detail objects
  - [x] 5.1 Implement the content-addressed filesystem archive in `scbench/archive/fs.py`
    - Stream each file to a temporary object while computing SHA-256 and byte count; create `objects/sha256/ab/cd/<hash>` atomically and never overwrite
    - Normalize paths under the staging root; reject absolute paths, `..`, links that escape the root, devices and sockets
    - Reject modify and delete requests and append an audit record with the requester and archive reference
    - _Requirements: 14.5, 14.7_

  - [x] 5.2 Implement the ArtifactManifest and the Expected_Artifact_List check in `scbench/archive/manifest.py`
    - Manifest entries with logical kind, run-relative path, media type, size, hash, producer process and stage, root-goal and Solver association, and expected or observed state
    - Missing-artifact entries identified by kind and, for Solver_Inputs, by root goal, attempt node and Solver; failed writes recorded as missing, never as empty files
    - Archive every tracked file of the Solution commit with the full commit hash but without Git author and committer identity fields; keep the committer timestamp in the Run evidence
    - Extend the integrity check to rehash every archived object and report changed or absent files
    - _Requirements: 14.1, 14.4, 14.5, 14.6, 14.8, 24.4_

  - [x] 5.3 Implement Parquet detail objects in `scbench/archive/detail.py`
    - A deterministic, schema-versioned writer for root-goal, attempt-tree, Solver_Attempt and Solver_Input tables: fixed column order, rows sorted by stable keys, and fixed compression and writer settings so equal content gives equal bytes
    - Store each object in the archive and return a `DetailObjectRef` for the Run_Record payload, so the payload hash covers it; a reader returns Polars frames
    - Extend the integrity check to rehash detail objects and validate their schema versions
    - _Requirements: 13.2, 14.5, 15.1, 17.1, 18.1_

  - [x] 5.4 Implement the S3-compatible archive backend in `scbench/archive/s3.py`
    - Same interface as the filesystem backend, with conditional create and object-lock retention, selected by configuration
    - _Requirements: 14.5, 14.7_

  - [x] 5.5 Write property test for artifact manifests
    - **Property 16: Artifact manifests are exact and content-addressed**
    - **Validates: Requirements 14.4, 14.5, 14.6, 14.8**

  - [x] 5.6 Write fault-injection tests for the archive backends and detail objects
    - Short writes, duplicate uploads, permission errors, missing objects, bit corruption and manifest corruption
    - Detail objects written twice from the same content have identical bytes; a corrupted detail object fails the integrity check
    - _Requirements: 14.5, 14.6, 14.8_

- [x] 6. Checkpoint - Ensure store, operations schema and archive tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Implement the adapter protocol and the fake adapter
  - [x] 7.1 Define the normalized evidence models in `scbench/adapters/evidence.py`
    - `NormalizedRun` with root goals, each owning an attempt tree of Solver_Attempts, transformation nodes and post-split subgoals, plus flow and initialization checks
    - Solver_Attempts with raw and normalized result, the declared limit (value, measure, scope), the effective limit, a calibration-data hash or not applicable, time and resource values, and the archived Solver_Input reference
    - Resolved Solver identities with runtime closures, Proof_Cache evidence, effective-settings evidence and process-telemetry summaries
    - Construct spans, resolved specification elements with dependency edges, Escape_Hatch candidates, Tool-reported justifications and trusted items, transformations and proof-assistant scripts
    - Every value carries artifact references and the parser or rule version that produced it
    - _Requirements: 15.1, 15.7, 16.7, 17.1, 19.4, 21.1, 22.3_

  - [x] 7.2 Define the adapter protocol and manifest registry in `scbench/adapters/protocol.py` and `scbench/adapters/registry.py`
    - `ToolAdapter` protocol with the methods listed in the design, including `resolve_runtime_closure`, `plan_controlled_strategy` and `plan_solver_sweep`
    - `AdapterManifest` model: Tool and version match, package hash, command and probe templates, artifact definitions, normal exit statuses, Proof_Affecting_Switch sources and precedence, cache and proof-state locations, parser and rule references, source-file scope, stage layout, fixture-suite hash
    - Registration requires a fixture-suite hash; a Run request for a Tool version without a registered manifest fails a pre-start check
    - `CapabilityReport` covering controlled strategy modes, stage separation, Tool-native sweep, direct-execution equivalence, name-resolved specification extraction, Tool-reported justifications and tracer support; a version that lacks a capability a scored Run needs is limited to Pilot Runs
    - _Requirements: 10.10, 14.2, 14.3, 20.4, 21.4_

  - [x] 7.3 Implement the fake adapter and fake probes in `scbench/adapters/fake/`
    - Scenario-driven raw artifacts: fully proved, partially proved, zero root goals, timeout, tool error, cache hit, result-dependent split trees under a fixed root-goal set, flow failure, missing artifact, malformed output, unknown status, calibration-scaled limits, a Tool-reported justification that matches no catalog entry
    - A small toy source language with contract, invariant, assertion, lemma, trusted-region, external-specification and transformation markers, plus name resolution so resolved specification extraction and an unresolved specification dependency can be tested
    - Fake image, version, host-attribute, runtime-closure and Solver-binary probes; a fake launch shim; a source mutation generator for the toy language; fake implementations of both Controlled strategy modes
    - _Requirements: 15.5, 15.6, 16.4, 16.6_

- [x] 8. Implement Run models, Assigned_Settings and pre-start checks
  - [x] 8.1 Define Run request, settings and record models in `scbench/run/models.py`
    - `RunRequest` with requester, run kind (normal, Cold_Run, Solver_Sweep, Mutation, control replay, Reproduction, post-change verification) and Base_Run, Mutation or Reproduction references; supplied settings are captured only so that a check can refuse them
    - `AssignedSettings` with the Controlled strategy mode, the proof-certificate mode, the source of each value and a settings hash
    - `ExecutionPlan` with the platform-specific image manifest digest, stages and their mounts, cpuset, tracer and a plan hash
    - `RunRecord` with detail-object references and `eligibility_snapshot_at_finalization`, documented as non-authoritative; `RefusedRunRecord`; `EnvironmentRecord`; `CheckResult` with passed, failed and not_evaluated
    - _Requirements: 4.1, 8.3, 10.4, 10.7, 23.1, 35.6_

  - [x] 8.2 Implement Assigned_Settings resolution in `scbench/run/settings.py`
    - Reproduction: values from the corrected original Run_Record; Mutation_Run: Base_Run values changed only as the Mutation requires; other Runs: the referenced configuration entry plus the pinned default for each undeclared Proof_Affecting_Switch
    - Report a missing entry, or a component with neither a value nor a not-applicable declaration
    - _Requirements: 8.1, 8.6, 17.6_

  - [x] 8.3 Implement the pre-start check engine in `scbench/run/prestart.py`
    - A check registry that check modules add to through a decorator, a dependency graph, evaluation of every reachable check, and not_evaluated results that name the failed prerequisite
    - On any failure, append exactly one Refused_Run_Record with the full request, the UTC refusal time, the configuration version and hash, every failure and every blocked check, and start no process
    - _Requirements: 8.3, 10.7_

  - [x] 8.4 Implement request, corpus and configuration checks in `scbench/run/checks/request.py`
    - Missing request fields; an Experimental_Condition that is absent, repeated or invalid; unknown Task version, Tool, Property_Level or Participant; missing run-level budget; absent or ambiguous commit hash
    - Supplied settings that differ from Assigned_Settings; Proof_Affecting_Switches set inside the Solution at configured locations (through `inspect_solution`), with file and line
    - Missing Test_Configuration; missing Goal_Category_Mapping; proposed configuration values (task 2.4)
    - _Requirements: 4.2, 8.2, 8.7, 10.3, 10.9, 10.10, 12.7, 16.8_

  - [x] 8.5 Implement condition-specific settings checks in `scbench/run/checks/conditions.py`
    - Controlled_Condition: entries for both Tools, nonempty and equal Solver lists inside the Shared_Solver_Set, equal time limits in value, measure and scope, matching step or resource limits, and a complete Prover_Strategy_Alignment
    - Out_Of_The_Box_Condition: the entry equals the declared defaults, and every default, bundled Solver and source is declared
    - A Mutation_Run's condition equals its Base_Run's condition
    - _Requirements: 4.6, 5.4, 5.5, 5.6, 6.4, 6.5, 6.6_

  - [x] 8.6 Implement the build-code policy check in `scbench/run/checks/build_policy.py`
    - Through `inspect_solution`, refuse build scripts such as `build.rs`, procedural macros outside the allowlist, dependencies outside the source snapshot or the crate allowlist, and a missing or mismatched lockfile or vendored-crate hash
    - Refuse Ada project and build configuration that can run external commands or imports unpinned projects
    - Report each violation with file and line
    - _Requirements: 8.7, 10.2, 10.10_

  - [x] 8.7 Implement the Git identity policy in `scbench/repo/identity.py`
    - A `scbench repo-check` command for the Solution repositories' server-side receive hook that rejects commits whose author or committer identity is not the pseudonym assigned to the repository's Participant
    - A pre-start check that refuses a Run whose commit carries a non-pseudonymous identity
    - Read the committer timestamp of a commit for Effort_Proxies without storing the identity fields
    - _Requirements: 24.4, 36.2_

  - [x] 8.8 Write property test for Mutation conditions
    - **Property 7: Mutation conditions equal Base Run conditions**
    - **Validates: Requirements 4.6**

  - [x] 8.9 Write property test for Assigned_Settings
    - **Property 8: Assigned Settings are determined only by Run kind and immutable inputs**
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.6**

  - [x] 8.10 Write unit tests for every refusal reason
    - One test per refusal reason, including build-code and Git identity violations, plus combined failures that check complete diagnostics and blocked-check reporting
    - _Requirements: 4.2, 5.5, 5.6, 6.5, 6.6, 8.2, 8.7, 10.3, 10.7, 10.9, 10.10_

- [x] 9. Implement the controlled Solver identity service
  - [x] 9.1 Implement Solver binary and runtime-closure resolution in `scbench/solvers/resolve.py`
    - For each Tool, resolve every Shared_Solver_Set Solver through `probe_solvers` with that Tool's Controlled settings for the Task, including the Tool that the Run does not execute
    - Follow symbolic links inside the container namespace; report not configured, file missing, not executable, or no version string, with the configured path
    - Run the version query with the configured timeout and hash the executable bytes
    - Through `resolve_runtime_closure`, hash the dynamic libraries the image's loader selects and, for launcher-based Solvers, the interpreter, launcher, runtime directories and declared package files; compute a deterministic closure hash and apply the configured launcher policy
    - _Requirements: 7.1, 7.2, 7.4_

  - [x] 9.2 Implement Solver_Driver bundle hashing in `scbench/solvers/drivers.py`
    - Resolve the driver that each Tool's Why3 version uses; hash the recursive import closure deterministically, visiting each file once and handling cycles
    - Record an unresolved driver as missing
    - _Requirements: 7.7, 7.9_

  - [x] 9.3 Implement the Solver identity check as a pre-start check in `scbench/solvers/identity.py`
    - Select the expected identity: the reproduced record, the alternative binary for a Solver version change Mutation, otherwise the configuration
    - Refuse on an empty Shared_Solver_Set, a missing expected identity, names, versions, executable hashes or closure hashes that differ between the Tools or from the expected identity, or a closure that cannot be resolved; list path, version and hashes per Tool
    - On success, keep the platform manifest digest, path, version, executable hash, closure hash, driver name and driver hash per Solver and Tool for the Run_Record
    - _Requirements: 7.3, 7.5, 7.6, 7.8_

  - [x] 9.4 Write property test for Solver identity acceptance
    - **Property 9: Controlled solver identity acceptance is exact**
    - **Validates: Requirements 7.3, 7.5, 7.6, 7.8**

  - [x] 9.5 Write property test for driver bundle hashing
    - **Property 10: Solver driver bundle hashes cover their complete import closure**
    - **Validates: Requirements 7.7, 18.5, 18.8**

- [x] 10. Implement Controlled strategy execution
  - [x] 10.1 Implement the Controlled strategy mode registry in `scbench/strategy/modes.py`
    - Register each adapter's `ControlledStrategyMode` with its name, command template, effective-limit evidence kind and capability-fixture hash
    - Select the first mode whose capability fixture passed, in the order the configuration approves, and record the selected mode and fixture hash in the Assigned_Settings
    - A pre-start check that refuses a Controlled Run when no mode is proven for a Tool, naming each failed fixture; never fall back to the Tool's stock command
    - _Requirements: 5.4, 5.5, 5.6_

  - [x] 10.2 Implement declared and effective limit evaluation in `scbench/strategy/limits.py`
    - Per Solver_Attempt, compare the declared limit (value, measure, scope) with the effective limit passed to the Solver, using the recorded calibration data
    - Controlled_Condition: any unapproved scaling or difference produces invalid-settings evidence with the Solver, declared limit and effective limit
    - Out_Of_The_Box_Condition: derive the expected effective limits from the declared defaults plus the recorded calibration velocity and reference limits, and report each difference; record the calibration file hash
    - _Requirements: 5.2, 5.3, 5.8, 6.3_

  - [x] 10.3 Write unit tests for strategy selection and limit evaluation
    - With the fake adapter's two modes: selection order, refusal when no fixture passed, calibration-scaled limits accepted out of the box and flagged under the Controlled_Condition
    - _Requirements: 5.5, 5.8, 6.3_

- [x] 11. Implement the execution engine, process observation, proof-state control, Test_Vector runner and run orchestrator
  - [x] 11.1 Implement the staged OCI execution engine in `scbench/execution/engine.py`
    - A rootless Podman backend called with argv arrays and an environment allowlist, and a fake runtime with the same interface for tests
    - Pull images by platform-specific manifest digest; materialize the exact commit into a content-hashed read-only tree and verify it; create empty output, home, XDG and declared cache mounts; no network unless the plan allows it; apply the configured cpuset
    - Run each stage in its own container with disjoint mounts: the front-end stage writes only translation output; the proving stage reads source and translation output read-only and is the only writer of proof results, sessions, certificates and Solver_Inputs; the test stage cannot write proof evidence. For a Tool whose adapter declares a single complete invocation, apply the separate child-phase mounts its capability declares
    - Stop the whole cgroup on budget expiry or abnormal exit; record start and end timestamps in UTC with millisecond resolution
    - _Requirements: 9.1, 10.2, 10.5, 10.6, 10.8, 14.1_

  - [x] 11.2 Implement platform and environment probes, their pre-start checks and the Environment_Record in `scbench/execution/probes.py`
    - Image digest availability and match; Tool, Why3, Why3find, compiler and Solver version strings reported inside the image
    - Host attributes against the Hardware_Class, including CPU architecture, bare metal or VM type, frequency governor, turbo/boost state, SMT state and effective CPU affinity; refuse macOS hosts, Podman machine VMs and emulated architectures for scored Runs, and allow them only for development and Pilot capability Runs
    - Hardware_ID; counts of other Runs and Performance_Records on the same Hardware_ID during the Run and their peak concurrency
    - Build the Environment_Record from in-container reports, keeping value, missing and not applicable distinct
    - _Requirements: 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 23.1, 23.2, 23.3, 23.4_

  - [x] 11.3 Implement process observation in `scbench/execution/observe.py`
    - Run-total CPU and memory from the delegated cgroup v2 subtree
    - Two tracer implementations: an event tracer inside the container's PID namespace, and the pinned launch shim that `execve`s the resolved Solver without changing argv, environment, limits, working directory or file descriptors, recording both shim and final executable hashes
    - Select the tracer from configuration; run its overhead calibration fixture; refuse the Run when the tracer, its approved privileges or the delegated cgroup controllers are unavailable; allow `ptrace` only for Runs whose timing is not reported
    - Derive effective parallelism from launch and exit events, and record the tracer kind, version, privileges, calibration result and the source of every timing and parallelism value
    - _Requirements: 8.5, 8.8, 19.2, 19.3, 19.4_

  - [x] 11.4 Implement the Proof_Cache and proof-state controller in `scbench/execution/cache.py`
    - Classify each declared location as cache, proof certificate, session, manifest, interactive proof or source
    - Cold plan for Cold_Runs, Solver_Sweeps, Mutation_Runs, Reproductions and post-change verification: empty home and XDG, empty mounts over external caches, no network cache, version-specific bypass options (for Why3find an empty `.why3find` plus `--no-cache`), and committed proof state kept read-only; record the proof-certificate mode used from the Assigned_Settings
    - A pre-start check that refuses when a location cannot be inspected, or cannot be shadowed without changing Solution content
    - Inspect the start state, classify each root goal as reused, computed or undetermined, and set the Run's Proof_Cache state
    - _Requirements: 11.1, 11.2, 11.4, 11.5_

  - [x] 11.5 Implement the Test_Vector runner in `scbench/execution/test_vectors.py`
    - Build the test executable in the test container through `plan_tests` with the Tool's Test_Configuration; record compiler version, flags and whether runtime checks were enabled
    - Run after verification as a separately timed phase, whatever the Task_Outcome; run every Test_Vector with the per-vector limit and comparison rules; record pass, fail (with reason and observed value) or not executed; continue after a failure
    - On tool-error, run-timeout or compile failure, record every vector as not executed with the reason and archive compiler output
    - _Requirements: 3.4, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6_

  - [x] 11.6 Implement the run orchestrator in `scbench/run/orchestrator.py`
    - The lifecycle states from the design; the run queue and execution journal in the `operations` schema, persisted before launch; `execution_id` as the idempotency key; recovery after restart that finalizes one tool-error Run_Record with interruption evidence
    - Build the ExecutionPlan through `plan_controlled_strategy` for Controlled Runs and through `plan_verification` otherwise, with the Assigned_Settings, so the Solver list, limits and defaults are applied as configured
    - Set Run_Status from the configured normal completion statuses; archive every existing Raw_Artifact and the Solution files on every ending
    - A pipeline stage registry (collect, archive, normalize, gate, record), wired for now to the fake adapter's normalization; later tasks register their stages here
    - Write exactly one Run_Record with Task ID, Task version and content hash, Experimental_Condition, Property_Level, requester, budget, detail-object references and the eligibility snapshot
    - _Requirements: 1.7, 4.1, 5.1, 5.2, 5.3, 6.1, 10.1, 10.4, 10.5, 10.7, 10.8, 14.1, 14.2, 14.3_

  - [x] 11.7 Write property test for Test_Vector result keys
    - **Property 4: Test result keys equal the Task's Test Vector keys**
    - **Validates: Requirements 3.4, 12.2**

  - [x] 11.8 Write property test for terminal records
    - Hypothesis rule-based state machine over retry, restart, refusal, completion, timeout and error events
    - **Property 14: One execution produces one terminal record**
    - **Validates: Requirements 10.4, 10.7**

  - [x] 11.9 Write property test for Proof_Cache state
    - **Property 15: Proof Cache state follows evidence precedence**
    - **Validates: Requirements 11.1, 11.3, 11.4, 11.6**

  - [x] 11.10 Write integration tests for the run pipeline with the fake runtime
    - Signal, non-normal exit, budget expiry with partial artifacts, cache-isolation refusal, and Test_Vector continuation after a failure
    - A proof result forged by code running in the front-end stage is never collected; the launch shim passes argv and environment through unchanged
    - _Requirements: 10.2, 10.5, 10.8, 11.5, 12.3, 12.6, 14.1_

- [x] 12. Checkpoint - Ensure the run pipeline passes with the fake adapter
  - Ensure all tests pass, ask the user if questions arise.

- [x] 13. Implement collectors and normalizers in `scbench/collect/`
  - [x] 13.1 Implement root-goal and check normalization in `goals.py`
    - Root goal records with identifier, source location (column or missing), Goal_Category, and a Goal_Outcome derived from the root's attempt tree through the versioned goal outcome mapping
    - Flow and initialization checks with passed or failed
    - collection-failed evidence for unreadable result artifacts, goals or checks without a status, unmapped statuses and zero root goals; unknown values are never mapped to the nearest known value
    - Record the mapping version in the Run_Record
    - _Requirements: 15.1, 15.5, 15.6, 15.7, 15.8_

  - [x] 13.2 Implement goal identity in `goal_identity.py`
    - `RootGoalKey`, `RootGoalId` (UUIDv5) and `AttemptNodeKey` as in the design, with repository-relative normalized paths and adapter-native stable IDs where available
    - A normalized pre-transformation root fingerprint that alpha-normalizes generated identifiers and keeps operators, constants, quantifier shape and hypotheses; sibling indices from a stable sort over normalized subgoal fingerprints
    - A determinism diagnostic and collection-failed only when identical inputs give a different root-goal set; a different result-dependent split tree under the same roots is recorded as data
    - _Requirements: 15.1, 15.2, 16.7_

  - [x] 13.3 Implement the Task_Outcome classifier in `outcome.py`
    - No Task_Outcome for tool-error, run-timeout, collection-failed or zero root goals; fully verified when every root goal is proved through its attempt tree and every SPARK flow and initialization check passed; otherwise partially verified
    - Keep every Goal_Outcome already recorded
    - _Requirements: 15.3, 15.4, 15.6, 15.9_

  - [x] 13.4 Implement goal counts, categories and split counts in `counts.py`
    - The Proof_Goal total over root goals of every Goal_Outcome, with flow checks excluded; per-category counts with zeros, and not applicable for SPARK-only categories in Creusot Runs; uncategorized for missing, unmatched or conflicting labels, with the label recorded
    - A separate flow and initialization check count; goal splitting applied (yes, no or undetermined); the pre-split root count, the post-split leaf count and the configured counting stage (default root goals); unavailable counts when mapping fails
    - Record the Tool's AoRTE_Goal_Set in the Run_Record of AoRTE Runs
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.9, 28.3_

  - [x] 13.5 Implement Solver_Attempt normalization and attribution in `attempts.py`
    - Per attempt: attempt-tree node, root goal identifier, Solver, raw and normalized Attempt_Result, a link to its time, and the step or resource count or unavailable
    - Per proved root goal: every proving Solver, or the non-Solver means that the Tool reports, or unavailable attribution with the reason; record whether the Run is a Solver_Sweep
    - _Requirements: 17.1, 17.2, 17.7, 17.8_

  - [x] 13.6 Implement the timing collector in `timing.py`
    - Front_End time, Why3 goal generation time, total Solver CPU time with the part spent in limited or stopped Solvers, total CPU time and wall-clock time, excluding pre-start checks and Test_Vector phases
    - Each value in milliseconds with resolution, source (cgroup, Tool report or tracer) and clock type; combined phases recorded with their phase list; unavailable values with reasons; a comparability predicate on phases and clock types
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7_

  - [x] 13.7 Implement effective-settings verification in `effective_settings.py`
    - Compare the Solvers called, the effective limits (through task 10.2), the Proof_Affecting_Switches and the effective parallelism with the Assigned_Settings and, for out-of-the-box Runs, with the declared defaults
    - Check each traced Solver launch against the checked executable hash and closure hash; record the launch shim separately and never treat it as a Solver wrapper
    - Record undetermined settings as missing, and emit structured evidence for the gates of task 16.2
    - _Requirements: 5.7, 5.8, 5.9, 6.3, 8.4, 8.5, 8.8_

  - [x] 13.8 Implement encoding metrics in `encoding.py` and `smtlib.py`
    - Link each archived Solver_Input to its Solver_Attempt, attempt-tree node, root goal and Solver identity; inputs are the files the Tool actually sent
    - An SMT-LIB 2 S-expression parser and Encoding_Counting_Rules per Solver_Input_Language for assertions, quantified formulas and declared symbols; byte size as sent
    - Unavailable counts for unsupported or nonconforming inputs without an Exclusion_Flag; missing inputs recorded under Requirement 14 criterion 6; root goals without attempts counted separately
    - The cross-Tool pairing predicate and unpaired reporting
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7, 18.8_

  - [x] 13.9 Wire the collectors into the orchestrator's normalize stage
    - Run the collectors in order, write the root-goal, attempt-tree, Solver_Attempt and Solver_Input tables as Parquet detail objects (task 5.3), and reference them from the Run_Record
    - _Requirements: 15.1, 16.1, 17.1, 18.1_

  - [x] 13.10 Write property test for Task_Outcome classification
    - **Property 17: Task Outcome classification is total and mutually exclusive over classifiable Runs**
    - **Validates: Requirements 15.3, 15.4, 15.6, 15.9**

  - [x] 13.11 Write property test for goal identity
    - Generators vary raw output order and split-tree shape under a fixed root-goal set
    - **Property 18: Goal identity is deterministic for unchanged verification inputs**
    - **Validates: Requirements 15.1, 15.2**

  - [x] 13.12 Write property test for goal categories
    - **Property 19: Goal categories form a complete partition**
    - **Validates: Requirements 16.1, 16.2, 16.3, 16.4**

  - [x] 13.13 Write property test for Solver attribution
    - **Property 21: Solver attribution includes every successful prover**
    - **Validates: Requirements 17.1, 17.2, 17.8**

  - [x] 13.14 Write property test for encoding counts
    - Generate SMT-LIB scripts, print and reparse them
    - **Property 22: Encoding counts follow the registered parser and pairability predicate**
    - **Validates: Requirements 18.2, 18.3, 18.4, 18.5, 18.8**

  - [x] 13.15 Write property test for missing Solver_Inputs
    - **Property 23: Missing Solver Inputs have one unambiguous interpretation**
    - **Validates: Requirements 18.6, 18.7**

  - [x] 13.16 Write property test for timing totals
    - **Property 24: Timing totals and comparability are consistent**
    - **Validates: Requirements 19.2, 19.3, 19.4, 19.5, 19.6, 19.7**

  - [x] 13.17 Write unit tests for collection failures and effective settings
    - Each collection-failed cause; varying split trees under a fixed root set are not failures; calibration-scaled limits; a traced launch whose closure hash does not match
    - _Requirements: 5.8, 6.3, 15.2, 15.5, 15.6, 16.6_

- [x] 14. Implement source analysis in `scbench/source/`
  - [x] 14.1 Implement specification extraction and hashing in `spec.py`
    - Call the adapter's name-resolved extraction and fail closed: when a selected element references an item that is neither selected nor declared as a specification dependency, record the Specification_Hash as missing with the reason
    - Refuse syntax-only extraction for scored Runs; allow it only for Pilot capability Runs
    - Canonicalize resolved token trees (drop comments and layout, keep token and clause order, sort elements by stable identity) and hash with the extraction-rule identity and version
    - Emit an element-level Merkle map and the added, removed and modified elements against a Frozen_Specification
    - _Requirements: 31.1, 31.2, 31.3, 31.4_

  - [x] 14.2 Implement line classification in `lines.py`
    - Lex the configured source-file set; identify blank and comment-only lines; project adapter construct spans onto lines
    - Assign one Line_Class per line by the precedence in the Classification_Rules, recording every match; count ambiguous and defaulted lines with file and line
    - Attribute lines as copied from the Frozen_Specification or Participant-written; record not applicable without a Frozen_Specification; record missing counts when rules are absent
    - Record the Track 4 executable-code line count and the Size_Flag
    - _Requirements: 2.3, 2.4, 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7, 20.8, 20.9, 20.10_

  - [x] 14.3 Implement the Escape_Hatch inventory in `escape_hatches.py`
    - Detect catalog kinds in every Solution file, including project and build configuration files, with kind, files and line ranges of the construct and of code it removes elsewhere
    - Per-kind counts including zeros; the catalog version; declaration matching by the configured rule (default same kind, same file, overlapping lines); defective and unmatched declaration entries; copied or Participant-written origin
    - collection-failed when the catalog has no entry for the Tool version or detection cannot finish
    - _Requirements: 21.1, 21.4, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10_

  - [x] 14.4 Implement the Tool-report cross-check in `escape_hatch_crosscheck.py`
    - Map each Tool-reported justification or trusted item to a catalog detection
    - Record an unmapped one as an undeclared Escape_Hatch of the reserved kind `uncataloged`, with location and raw evidence
    - Treat a report that gives only an aggregate count that cannot be mapped as incomplete detection under Requirement 21 criterion 8
    - _Requirements: 21.1, 21.6, 21.8, 34.1_

  - [x] 14.5 Implement interactive-proof detection in `interactive.py`
    - Classify each Why3 transformation as strategy-applied or Participant-applied with the versioned rules; unknown transformations count as Participant-applied and unclassified
    - Count transformations and proof-assistant script lines per root goal and per Run; set the label fully automatic, interactive or undetermined; collection-failed when rules or evidence are missing
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7_

  - [x] 14.6 Wire source analysis into the pre-start checks and the orchestrator
    - Compute the Specification_Hash before the Run starts and record it; run line classification, Escape_Hatch detection with the cross-check, and interactive-proof detection on every Run ending
    - _Requirements: 20.7, 21.1, 22.1, 31.1_

  - [x] 14.7 Write property test for specification hashing
    - Generators edit unselected code, comments and layout, and selected elements
    - **Property 28: Specification hashing ignores only nonselected edits**
    - **Validates: Requirements 31.1, 31.2, 31.3, 31.4**

  - [x] 14.8 Write property test for line classification
    - **Property 25: Line classification is a complete disjoint partition**
    - **Validates: Requirements 20.1, 20.5, 20.6, 20.7, 20.8, 20.9**

  - [x] 14.9 Write unit tests for source analysis edge cases
    - Fail-closed extraction on an undeclared dependency; an `uncataloged` justification; overlap declaration matching; defective declarations
    - _Requirements: 21.6, 21.7, 31.4, 34.1_

- [x] 15. Implement protocol services
  - [x] 15.1 Implement the Sign-off and Frozen_Specification service in `scbench/protocol/signoff.py`
    - Validate and store Sign_Offs; recompute every submitted hash from the named immutable commit and refuse on mismatch
    - Derive the status (rejected, then incomplete, then complete approving); freeze both Tool_Specifications on complete approval with a reference to the Sign_Off
    - The Frozen_Specification check: associate a Run with the newest earlier Frozen_Specification whose hash is equal, never change earlier associations, and produce invalid-specification evidence with the element diff when no hash is equal
    - Apply the configured policy for a different Tool or extraction-rule version (default: a new Sign_Off is required)
    - _Requirements: 30.1, 30.2, 30.3, 30.4, 30.8, 31.5, 31.6, 31.7, 31.8_

  - [x] 15.2 Implement Participant_Metadata in `scbench/protocol/participants.py`
    - Reject unknown fields without logging their values, missing required fields, invalid values and duplicate anonymized IDs
    - Compute the unequal-training condition from corrected training hours and the configured tolerance
    - _Requirements: 36.1, 36.2, 36.3, 36.4, 36.5, 36.6_

  - [x] 15.3 Implement assignments, the counterbalancing check and Order_Deviations in `scbench/protocol/assignment.py`
    - Validate and store Assignment_Records with unique consecutive positions, the seed or explicit none, and the configuration version
    - The unassigned-participant condition against the corrected assignment at request time
    - The counterbalancing report on finalization or a later correction, excluding Pilot Participants; a report that the check was not performed when no Counterbalancing_Design is declared
    - Order_Deviation records from the Verifier_Invocation stream
    - _Requirements: 37.1, 37.2, 37.3, 37.4, 37.5, 37.6_

  - [x] 15.4 Implement Pilot membership in `scbench/protocol/pilot.py`
    - Record whether a Run and a Participant belong to the Pilot from the recorded configuration version
    - Provide the membership predicate that the pilot gate and the Pilot_Report selection use
    - _Requirements: 38.1, 38.3, 38.5_

  - [x] 15.5 Implement the Expressibility and Coverage_Matrix service in `scbench/protocol/expressibility.py`
    - Validate and store Expressibility_Judgments; the latest judgment is the highest write sequence after Corrections
    - Build the Coverage_Matrix with unjudged and other-Tool-version markings; select the Full_Metric_Comparison and list excluded Task versions with their cell values and judgment IDs
    - Report not expressible outcomes and the separate counts, and exclude not expressible pairs from failure counts
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.6, 25.7, 25.8, 29.1, 29.2, 29.3, 29.4, 29.5, 29.6_

  - [x] 15.6 Write property test for Sign_Off status
    - **Property 30: Sign-Off status and freezing follow reviewer decisions**
    - **Validates: Requirements 30.3, 30.4, 30.5, 30.6, 30.8**

  - [x] 15.7 Write property test for Frozen_Specification association
    - **Property 29: Frozen Specification association selects the newest equal hash**
    - **Validates: Requirements 31.5, 31.6, 31.7, 31.8**

  - [x] 15.8 Write property test for participant policies
    - **Property 33: Participant, assignment, order, and Pilot policies are deterministic**
    - **Validates: Requirements 36.4, 36.6, 37.2, 37.3, 37.4, 38.1, 38.2, 38.4, 38.5**

  - [x] 15.9 Write property test for Expressibility judgments
    - **Property 32: Latest Expressibility Judgment controls coverage and exclusion**
    - **Validates: Requirements 25.4, 25.5, 25.7, 25.8, 29.1, 29.2, 29.3, 29.4, 29.5, 29.6**

- [x] 16. Implement the gate engine and headline eligibility in `scbench/gates/`
  - [x] 16.1 Implement the gate framework in `engine.py`
    - A Gate registry with a dependency graph; each Gate returns Exclusion_Flags with the closed reason code, the Gate, the raising criterion, evidence and record and artifact references
    - gate-incomplete when a Gate cannot finish and no criterion assigns a more specific code; rejection of unknown reason codes, including through Corrections
    - One `headline_eligible(run, at)` function that derives eligibility from the Run_Record plus every Correction stored before the determination time; the stored snapshot is informational only
    - _Requirements: 35.1, 35.2, 35.6, 35.7, 35.8_

  - [x] 16.2 Implement settings, environment, artifact and collection gates in `settings_gates.py`
    - invalid-settings, incomplete-environment, incomplete-artifacts and collection-failed from the evidence of tasks 5.2, 9.2, 11.2, 13.1, 13.7, 14.3 and 14.5, with one incomplete-environment flag per Run naming every missing field
    - _Requirements: 5.7, 5.8, 5.9, 6.3, 7.9, 8.4, 8.8, 14.6, 15.5, 15.6, 21.8, 22.7, 23.5_

  - [x] 16.3 Implement the test-vector gate in `test_gate.py`
    - tests-failed and tests-not-executed with the exact Test_Vector IDs as evidence, whatever the Task_Outcome
    - One Specification_Review_Alert per fully verified Run that fails a Test_Vector
    - _Requirements: 32.1, 32.2, 32.3_

  - [x] 16.4 Implement the interactive-proof and Escape_Hatch gates in `proof_gates.py`
    - forbidden-interactive-proof with the affected root goals as evidence
    - undeclared-escape-hatch for every undeclared detection, including `uncataloged` ones, and forbidden-escape-hatch for every detection when the Task forbids Escape_Hatches
    - _Requirements: 33.1, 34.1, 34.2_

  - [x] 16.5 Implement the protocol gates in `protocol_gates.py`
    - unscored (no complete approving Sign_Off at request time), invalid-specification (tasks 14.1 and 15.1), unequal-training, unassigned-participant, pilot and reproduction
    - _Requirements: 30.5, 30.6, 31.4, 31.5, 36.4, 37.2, 38.2, 48.11_

  - [x] 16.6 Wire the gates into the orchestrator's gate stage
    - Run every registered Gate after normalization, embed the flags in the Run_Record, and store the eligibility snapshot
    - Make every report, export, qualification check and metric selection call `headline_eligible`
    - _Requirements: 35.2, 35.3, 35.6_

  - [x] 16.7 Write property test for test outcomes and the test-vector gate
    - **Property 5: Test outcome and gate classification is exact**
    - **Validates: Requirements 12.3, 12.5, 12.6, 32.1, 32.2, 32.3**

  - [x] 16.8 Write property test for Escape_Hatch matching and gates
    - **Property 26: Escape-Hatch declaration matching and gates are exact**
    - **Validates: Requirements 21.5, 21.6, 21.7, 21.9, 21.10, 34.1, 34.2, 34.3, 34.4**

  - [x] 16.9 Write property test for interactive-proof labeling
    - **Property 27: Interactive-proof labeling is deterministic**
    - **Validates: Requirements 22.1, 22.3, 22.4, 22.5, 22.6, 22.7, 33.1, 33.2**

  - [x] 16.10 Write property test for headline eligibility
    - **Property 31: Exclusion reason codes and Headline Eligibility form a closed policy**
    - **Validates: Requirements 35.1, 35.2, 35.3, 35.4, 35.6, 35.7, 35.8**

- [x] 17. Implement metric derivation in `scbench/metrics/`
  - [x] 17.1 Implement the metric framework in `framework.py`
    - Pure metric functions over effective records, detail objects and a configuration lock; each output is a derived metric record with source record IDs, applied Correction IDs, configuration version and hash, function version, selection predicate, unit of observation and unavailable counts
    - Recalculation appends new derived metric records; zero denominators are unavailable; no NaN or infinity is stored
    - _Requirements: 13.7_

  - [x] 17.2 Implement Effort_Proxy derivation in `effort.py`
    - The Verifier_Invocation stream and task-start events; the Milestone_Run for each full dimension key of Requirement 24 criterion 3; invocation and iteration counts
    - Elapsed time from the configured start event to the committer timestamp of the Milestone_Run's commit; missing elapsed time with the compared timestamps when the order is invalid; not reached for keys without a Milestone_Run
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7_

  - [x] 17.3 Implement Track 2 borrow-reasoning metrics in `track2.py`
    - Apply the Borrow_Attribution_Rules to every root goal and Annotation_Line; record one attribution result per item, totals per Line_Class, and separate unattributed counts; unavailable counts when rules are missing
    - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5_

  - [x] 17.4 Implement Track 3 per-level results in `track3.py`
    - Separate results per Tool, Experimental_Condition and Property_Level, with Task_Outcome, counts per Goal_Category and Goal_Outcome, and times; rows split by Integer_Semantics; no eligible Run markers
    - _Requirements: 27.1, 27.4, 27.5, 27.6_

  - [x] 17.5 Implement Track 4 metrics in `track4.py`
    - Annotation_Density in total, per annotation Line_Class and per origin, with numerators and denominators
    - Proved fractions for the runtime-check category, each other AoRTE_Goal_Set category and the whole set, excluding flow checks; unavailable values for zero denominators or a missing AoRTE_Goal_Set
    - _Requirements: 28.1, 28.2, 28.4, 28.5_

  - [x] 17.6 Wire metric derivation into the orchestrator
    - Schedule derivations after each Run_Record append and after relevant Corrections, through the operations queue
    - _Requirements: 13.7, 24.3_

  - [x] 17.7 Write property test for Effort_Proxies
    - **Property 34: Effort Proxies select one milestone per complete dimension key**
    - **Validates: Requirements 24.2, 24.3, 24.4, 24.5, 24.6, 24.7**

  - [x] 17.8 Write property test for Track-specific formulas
    - **Property 35: Track-specific formulas preserve partitions and bounds**
    - **Validates: Requirements 26.1, 26.2, 26.4, 26.5, 26.6, 27.1, 27.4, 27.5, 28.1, 28.2, 28.4, 28.5**

- [x] 18. Checkpoint - Ensure collectors, source analysis, protocol services, gates and metrics pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 19. Implement Solver_Sweeps and attribution in `scbench/sweep/`
  - [x] 19.1 Implement Tool-native sweep planning and merging in `native.py`
    - Through `plan_solver_sweep`, plan one Tool invocation per Solver with the same declared limits, isolated cold proof state and preserved Solver_Inputs
    - Merge the invocations' results by root goal ID into one logical Solver_Sweep Run_Record that references every invocation's artifacts; never cancel or skip one Solver's attempt because another Solver proved the root goal
    - _Requirements: 17.3, 17.6, 17.7_

  - [x] 19.2 Implement the Direct Solver Executor in `direct.py`
    - Launch archived or materialized Solver_Inputs with the Solver_Driver's command template, the declared limits and the checked Solver identity, inside the pinned image
    - Allow it for Solver_Sweeps only when the adapter's direct-execution equivalence fixture passed; control replays and query-level Mutations (task 20) also use it
    - _Requirements: 17.3, 17.6, 39.7_

  - [x] 19.3 Implement Unique_Solver_Counts and sweep completeness in `unique.py`
    - Count, per Solver, the root goals only that Solver proved, and split the root goals no Solver proved into those proved without a Solver and those not proved
    - Report every count as unavailable, with each missing root-goal and Solver pair, when any pair lacks a non-interrupted attempt; report unavailable for Runs that are not Solver_Sweeps
    - _Requirements: 17.4, 17.5, 17.9_

  - [x] 19.4 Wire the Solver_Sweep run kind into the orchestrator
    - Accept Solver_Sweep requests as Cold_Runs, apply the same limits as the non-sweep Runs of the Task, Tool and Experimental_Condition, and record the sweep flag
    - _Requirements: 17.3, 17.6, 17.7_

  - [x] 19.5 Write property test for Solver_Sweep completeness
    - **Property 20: Solver Sweep completeness and Unique Solver Counts agree with the attempt matrix**
    - **Validates: Requirements 17.3, 17.4, 17.5, 17.9**

  - [x] 19.6 Write unit tests for sweep merging
    - Merging per-Solver invocations by root goal ID; refusal of the direct path without the equivalence capability; a missing pair makes all Unique_Solver_Counts unavailable
    - _Requirements: 17.3, 17.5, 17.9_

- [x] 20. Implement goal matching, Mutations, control replay and stability metrics
  - [x] 20.1 Implement the goal matcher in `scbench/matching/matcher.py`
    - Versioned, conservative matching of root goals: stable adapter ID, specification-clause anchor with enclosing item, category and root fingerprint, mutation source map, Change_Request diff line map, and a weighted match only when the best candidate is unique and beats the threshold by the configured margin
    - Return a `GoalMatchSet` with the method and score of each pair, unmatched goals on both sides and ambiguity reasons
    - _Requirements: 40.3, 40.6, 42.3_

  - [x] 20.2 Implement solver-query-level Mutations in `scbench/mutation/query.py`
    - SMT-LIB assertion shuffling within dependency-safe blocks of each check-sat scope and capture-safe symbol renaming that excludes reserved, built-in, quoted and driver-protected names, both seeded and deterministic from Base_Run, kind, seed and generator version
    - Solver reseed with the adapter's seed option, and Solver version change with the pinned alternative binary and its invocation template
    - Reparse each mutant and record it invalid with reason no-op when its hashes equal the Base inputs; record seed-change Mutations not applicable for Solvers without a seed; never edit solver input as text
    - _Requirements: 39.2, 39.3, 39.8, 39.9, 39.12_

  - [x] 20.3 Implement source-level Mutations in `scbench/mutation/source.py`
    - Identifier renaming and declaration reordering through `generate_source_mutation`, with a source map
    - Record the Mutation invalid when the mutant fails to compile with the Test_Configuration, fails a Test_Vector, or is a no-op
    - Apply the Frozen_Specification check to the Base_Run's commit and record both Specification_Hashes
    - _Requirements: 39.2, 39.3, 39.5, 39.6, 39.12_

  - [x] 20.4 Implement the control replay in `scbench/mutation/control.py`
    - Before any query-level Mutation of a Base_Run, replay every unmodified archived Solver_Input through the Direct Solver Executor with the same driver template, limits, environment and Solver identity that the mutants will use
    - Store the replay as a Mutation_Run of kind `control` with the Base_Run reference and full per-attempt evidence; exclude it from configured Mutation counts and from Stability_Rate denominators
    - Mark each root-goal and Solver pair whose control does not reproduce the Base attempt's proved result as not comparable for every query-level Mutation, and keep the Base and control outcomes for the report
    - _Requirements: 39.4, 39.7, 40.1, 40.3, 40.5_

  - [x] 20.5 Implement Mutation_Run planning and checks in `scbench/mutation/planner.py`
    - Refuse a Mutation of a Run that is not fully verified, not Headline_Eligible or not a Cold_Run; refuse a Mutation_Run whose condition, Property_Level, Tool version, Why3 version, Prover_Settings or Solver identities differ from the Base_Run except for the replaced Solver
    - Create the configured number of Mutations per kind for every Base_Run, counting invalid and not applicable ones, so both Tools get equal counts; record the fields of Requirement 39 criterion 4
    - _Requirements: 4.6, 11.6, 39.1, 39.4, 39.10, 39.11_

  - [x] 20.6 Implement stability metrics in `scbench/metrics/stability.py`
    - Stability_Rate per Base_Run and Mutation kind over valid Mutation_Runs only; query-level rates relative to the control replay, leaving out not comparable pairs
    - Per-goal proved fractions with matched root goals and the matching rule version; unmatched counts on both sides
    - Per-Solver seed time spreads (minimum, maximum, median, interquartile range, coefficient of variation) with the count of unproved attempts; unavailable values for zero denominators or fewer than 2 samples
    - _Requirements: 40.1, 40.2, 40.3, 40.4, 40.6, 40.7, 40.8_

  - [x] 20.7 Wire Mutation_Runs and control replays into the orchestrator
    - Accept Mutation requests, run the control replay first for query-level kinds, record outcomes and times for every Mutation_Run, and schedule the stability derivation
    - _Requirements: 39.4, 40.1_

  - [x] 20.8 Write property test for Mutation regeneration
    - **Property 36: Mutation regeneration is deterministic and nontrivial**
    - **Validates: Requirements 39.2, 39.3, 39.4, 39.8, 39.10, 39.12, 48.8, 48.9**

  - [x] 20.9 Write property test for stability metrics
    - **Property 37: Stability metrics are bounded and handle missing denominators**
    - **Validates: Requirements 40.2, 40.3, 40.4, 40.6, 40.7, 40.8**

  - [x] 20.10 Write property test for control-replay comparability
    - **Property 48: Query-mutation comparability follows control replay**
    - **Validates: Requirements 39.4, 39.7, 39.10, 40.1, 40.2, 40.3, 40.5, 40.7**

  - [x] 20.11 Write unit tests for goal matching
    - Exact, anchored, source-mapped and diff-mapped matches; ambiguous candidates stay unmatched; threshold and margin boundaries
    - _Requirements: 40.6, 42.3_

- [x] 21. Implement the Change-request coordinator and maintenance metrics in `scbench/maintenance/`
  - [x] 21.1 Implement Change_Request records in `records.py`
    - Validate and store Change_Request versions with series ID, source Task version, position, description, Neutral_Specification change or unchanged marker, and post-change Test_Vectors; reject missing fields and conflicting positions
    - _Requirements: 41.1, 41.6_

  - [x] 21.2 Implement the series coordinator in `coordinator.py`
    - Refuse to start a series for a Tool without a fully verified, Headline_Eligible Cold_Run of the starting commit under the series' condition and Property_Level
    - Take the previous repaired commit as the next pre-change commit; reject a post-change commit that is missing, is not a descendant of the pre-change commit, uses a different Change_Request version from the other Tool, or fails or skips an applicable Test_Vector
    - Schedule the post-change verification as a Cold_Run; label the Repair unscored when a changed Neutral_Specification has no complete approving Sign_Off
    - Store series progress as Change_Request records and derived metric records only, with no new record type; apply the configured stop-or-continue policy after an unrepaired Change_Request
    - _Requirements: 41.2, 41.3, 41.4, 41.5, 41.7, 41.8, 42.1, 42.2_

  - [x] 21.3 Implement goal deltas and diff classification in `deltas.py`
    - Match root goals with the goal matcher and count broken, new (proved and not proved) and removed goals, plus failing SPARK flow checks separately; unavailable counts for tool-error, run-timeout or collection-failed Runs
    - Classify change lines and Repair lines per Line_Class from the version-control diffs, using the pre-change commit for deleted lines and the post-change commit for added lines
    - _Requirements: 42.3, 42.4, 42.5_

  - [x] 21.4 Implement the repair clock in `repair.py`
    - Select the repaired commit as the first fully verified, Headline_Eligible Run of the post-change commit or a descendant before the Repair time budget ends; record Repair lines, elapsed time, Verifier_Invocations and Specification_Hash changes
    - At the deadline, record the Change_Request unrepaired with the elapsed time and the unproved root goals of the latest outcome-bearing Run
    - _Requirements: 42.6, 42.7, 42.8_

  - [x] 21.5 Write property test for Change_Request goal deltas
    - **Property 38: Change Request goal deltas form exact partitions**
    - **Validates: Requirements 42.1, 42.3, 42.4**

  - [x] 21.6 Write property test for repair selection
    - **Property 39: Repair selection chooses the first qualifying Run or the deadline state**
    - **Validates: Requirements 41.2, 41.4, 41.5, 42.6, 42.7, 42.8**

- [x] 22. Implement performance measurement in `scbench/performance/`
  - [x] 22.1 Implement qualification and host reservation in `coordinator.py`
    - A commit qualifies only through a fully verified, Headline_Eligible Run under the configured Experimental_Condition and Property_Level; refuse other requests with a refused Performance_Record
    - Reserve one Hardware_ID and the configured cpuset per Task-version series in the operations schema; refuse a host whose attributes do not match the Hardware_Class or whose Hardware_ID differs from earlier records of the Task version
    - _Requirements: 43.1, 43.2, 43.5, 43.12_

  - [x] 22.2 Implement variant builds and baseline validation in `builds.py`
    - Build each Performance_Variant with its declared compiler version, flags and optimization level, both SPARK variants from the same commit; refuse when a compiler version, Workload, Unverified_Baseline or setting is missing or differs
    - Compile the Unverified_Baseline, run every Test_Vector against it, and flag a failing baseline with each failing or not executed ID
    - _Requirements: 3.6, 3.7, 43.8, 43.9, 43.11_

  - [x] 22.3 Implement the repetition runner and Performance_Records in `runner.py`
    - Run warm-ups, then N measured repetitions, each over every Workload input, checking every output; record wall-clock time per measured repetition
    - Mark the record invalid on a build failure, early termination, time-limit overrun or output difference, with the repetition and input; store the Performance_Record with the qualifying Run's ID, condition and Property_Level, and the concurrent activity on the host
    - _Requirements: 43.3, 43.4, 43.6, 43.7, 43.10_

  - [x] 22.4 Implement performance statistics in `scbench/metrics/performance.py`
    - Count, median, quartiles, interquartile range, minimum and maximum of measured repetitions of valid records; ratios to a valid same-series baseline on the same Hardware_ID; noisy flags from the configured coefficient-of-variation threshold
    - Ratios marked not available when no valid baseline exists; invalid records listed with their reasons; the two SPARK variants kept as separate rows
    - _Requirements: 44.1, 44.2, 44.3, 44.4, 44.5, 44.6, 44.7_

  - [x] 22.5 Write property test for performance samples
    - **Property 40: Performance repetitions and statistics use exactly the valid measured sample**
    - **Validates: Requirements 43.3, 43.4, 43.6, 43.7, 43.10, 44.1, 44.5**

  - [x] 22.6 Write property test for performance ratios
    - **Property 41: Performance ratios and noisy flags are mathematically consistent**
    - **Validates: Requirements 44.2, 44.3, 44.4, 44.6, 44.7**

- [x] 23. Implement reporting and export in `scbench/reports/` and `scbench/export/`
  - [x] 23.1 Implement the `ConditionSlice` aggregation API in `scbench/reports/slice.py`
    - Construct a slice with one explicit Experimental_Condition; accept an empty selection so a Tool side can show a count of 0; reject a nonempty selection that contains another condition and report the Run count per condition
    - Make it the only entry point for aggregates, comparisons, report tables and derived records computed from Runs
    - _Requirements: 4.3, 4.4, 4.5, 46.11_

  - [x] 23.2 Implement the shared statistics module in `scbench/metrics/statistics.py`
    - One configured quantile method and one sample coefficient-of-variation definition, used by stability, performance and report distributions
    - _Requirements: 40.4, 44.1, 46.2_

  - [x] 23.3 Implement the per-Track report builder in `scbench/reports/builder.py`
    - Headline tables per Experimental_Condition and Property_Level from Headline_Eligible, fully automatic Runs; Arms in separate rows; distributions with count, minimum, quartiles, median, maximum, mean, unit of observation and a shared-axis plot; categorical counts and percentages; left-out counts for unavailable values
    - Version and environment statements, and statistics split per environment combination; exclusion counts per reason code, Tool and Arm; interactive tables and counts of interactive Runs left out; Escape_Hatch counts next to results; test-vector exclusion counts; not expressible and partially expressible counts
    - Pilot Runs only in Pilot_Reports; performance rows only in sections of the qualifying Run's condition; an unscored label on every row that shows an unscored Run
    - _Requirements: 25.4, 25.5, 30.7, 32.4, 32.5, 33.2, 33.3, 33.4, 33.5, 34.3, 34.4, 35.3, 35.5, 38.4, 38.5, 46.1, 46.2, 46.3, 46.4, 46.5, 46.6, 46.7, 46.9, 46.10, 46.11_

  - [x] 23.4 Implement the goal-level comparison in `scbench/reports/goal_level.py`
    - One comparison per Matched_Task, condition, Property_Level and image pair, and for Track 7 only Full_Metric_Comparison Task versions
    - Side-by-side root-goal counts per category, the flow check row, encoding-size distributions per Solver, per-Solver attempted and proved counts with sweep and non-sweep rows, not attempted markers, and Unique_Solver_Counts or unavailable with the Tools that lack a Solver_Sweep
    - _Requirements: 47.1, 47.2, 47.3, 47.4, 47.5, 47.6, 47.7_

  - [x] 23.5 Implement the Track-specific report sections in `scbench/reports/tracks.py`
    - Track 2 borrow-reasoning comparison, Track 3 separate tables with Integer_Semantics, Track 4 density and proved fractions, Track 5 stability with control-replay results and not comparable pairs, Track 6 maintenance per Change_Request, the Track 7 Coverage_Matrix and exclusion list, and performance rows
    - _Requirements: 26.6, 27.2, 27.3, 27.5, 27.6, 28.6, 29.6, 40.5, 42.8, 44.4, 44.7, 46.8_

  - [x] 23.6 Implement Export_Schemas and the exporter in `scbench/export/`
    - Versioned Export_Schemas per format and record type, with a new version on any field change; exports include detail-object rows as normalized nested records
    - Materialize a consistent snapshot, write CSV and JSON with the required Run fields (including the unscored label), Correction chains and distinct unavailable and not applicable markers, re-import both and verify hashes and fieldwise equality, then publish both or neither
    - _Requirements: 4.5, 30.7, 35.4, 45.1, 45.2, 45.3, 45.4, 45.5, 45.6, 45.7, 45.8_

  - [x] 23.7 Write property test for condition separation
    - **Property 6: Experimental Conditions never pool**
    - **Validates: Requirements 4.3, 4.4, 4.5, 27.1, 27.4, 46.3, 47.3**

  - [x] 23.8 Write property test for report distributions
    - **Property 45: Report distributions use exact partitions and availability sets**
    - **Validates: Requirements 46.1, 46.2, 46.3, 46.4, 46.6, 46.7, 46.9, 46.10, 46.11, 47.1, 47.3, 47.5, 47.6, 47.7**

  - [x] 23.9 Write property test for the JSON round trip
    - **Property 42: JSON export round trips without changing Run Records**
    - **Validates: Requirements 45.1, 45.3, 45.4, 45.6**

  - [x] 23.10 Write property test for CSV and JSON consistency
    - **Property 43: CSV and JSON exports are fieldwise consistent**
    - **Validates: Requirements 45.1, 45.2, 45.3, 45.5, 45.7**

  - [x] 23.11 Write property test for atomic export publication
    - **Property 44: Export publication is atomic**
    - **Validates: Requirements 45.8**

- [x] 24. Implement reproduction and the CLI
  - [x] 24.1 Implement the reproduction planner in `scbench/reproduce/planner.py`
    - Load the corrected original Run_Record; resolve the Task version, source snapshot, platform image digest, Solver binaries and closures, drivers, Assigned_Settings, condition, Property_Level, sweep flag, adapter and configuration lock from the record only
    - Refuse with one Refused_Run_Record listing every missing or unavailable item; for Mutation_Runs, regenerate each mutant and refuse on any hash mismatch
    - Plan a Cold_Run whose pre-start checks take every expected value from the record
    - _Requirements: 48.1, 48.2, 48.6, 48.8, 48.9, 48.10_

  - [x] 24.2 Implement the reproduction comparison and record in `scbench/reproduce/compare.py`
    - Compare outcomes, per-root-goal outcomes and one-sided goals; timing differences against the original record's tolerances; not comparable timing for a host attribute difference or an original Proof_Cache
    - Append a new Run_Record that references the original, with requester, applied Correction IDs, comparison results and the reproduction flag
    - _Requirements: 48.3, 48.4, 48.5, 48.7, 48.11_

  - [x] 24.3 Implement the Typer commands in `scbench/cli/`
    - Commands for configuration and Task registration, Sign_Offs, participants and assignments, Run, Solver_Sweep, Mutation, Change_Request and performance requests, integrity checks, reports, exports and `reproduce RUN_ID`, which exits nonzero on refusal or mismatch after storing the required record
    - Every command uses the same services as the tests, with no ad hoc settings options
    - _Requirements: 8.2, 10.1, 13.6, 30.1, 41.1, 45.1, 46.1, 48.1_

  - [x] 24.4 Write property test for reproduction planning
    - **Property 46: Reproduction plans depend only on the effective original record**
    - **Validates: Requirements 48.1, 48.2, 48.6, 48.10, 48.11**

  - [x] 24.5 Write property test for reproduction comparison
    - **Property 47: Reproduction comparison is an exact record diff**
    - **Validates: Requirements 48.3, 48.4, 48.7**

- [x] 25. Checkpoint - Ensure the complete core passes with the fake adapter before the real adapters
  - Ensure all tests pass, ask the user if questions arise.

- [x] 26. Build the pinned images, the shared Solver payload and the fixture tooling
  - [x] 26.1 Create the image definitions under `images/`
    - A GNATprove image with the pinned SPARK distribution and a pinned Libadalang build; a Creusot image built with opam and the Creusot INSTALL script, with pinned Why3, Why3find and Rust toolchain plus the resolved-extraction `rustc` driver
    - One immutable Solver payload, preferably statically linked or self-contained, copied identically into both images
    - A build script that records each image's platform-specific manifest digest and the index digest, and writes the expected executable and runtime-closure identities for the configuration
    - _Requirements: 7.1, 7.3, 9.1, 9.3, 23.2_

  - [x] 26.2 Implement fixture capture and capability probes in `scbench/adapters/capture.py`
    - Run each fixture scenario in the pinned image and store the golden bundle with its fixture-suite hash
    - Run the capability probes and write a `CapabilityReport`: Controlled strategy modes and their effective limits, stage separation, Tool-native sweep, direct-execution equivalence, the runtime closure and launch form of each Solver (including whether Colibri starts through a launcher or runtime), Tool-reported justifications, `.spark` parseability, name-resolved extraction, and tracer overhead
    - _Requirements: 7.4, 14.2, 14.3, 19.4_

  - [x] 26.3 Write integration tests for image and Solver identity
    - Marked `containers`. Both images resolve identical executable and closure hashes for every shared Solver; replacing one shared library in one image makes the identity check refuse
    - _Requirements: 7.3, 7.5_

- [x] 27. Implement the GNATprove adapter in `scbench/adapters/gnatprove/`
  - [x] 27.1 Write the adapter manifest for the pinned GNATprove version
    - Command templates; the explicit Controlled strategy (no `--level` preset, one `--prover`, `--proof=per_check` or its pinned equivalent, explicit `--timeout`, `--steps`, `--memlimit` and `-j`); configured provers through `--why3-conf`, never a home-directory Why3 file; `--debug-save-vcs` and `--report=statistics`
    - Proof-state and cache classes: committed session and manifest files as Solution proof state, the `--memcached-server=file:<dir>` cache isolated for Cold_Runs; `--replay` and related switches listed as Proof_Affecting_Switches; project-file switch sources and their precedence; normal exit statuses
    - Every entry is confirmed by a capability fixture against the pinned version
    - _Requirements: 5.4, 6.2, 6.4, 8.7, 10.5, 11.2, 14.2_

  - [x] 27.2 Implement the GNATprove parsers in `parsers.py`
    - The `gnatprove.out` summary including its Justified column, SARIF output, Why3 session files and the saved prover files as Solver_Inputs linked to attempts; `.spark` files only when the capability probe passed
    - Root goals, flow and initialization checks, statuses, labels, timing and steps, mapped through the versioned outcome and category mappings
    - _Requirements: 14.2, 15.1, 15.7, 15.8, 16.3, 17.1, 18.1, 19.1, 21.1_

  - [x] 27.3 Implement GNATprove Solver probes in `solvers.py`
    - Resolve built-in prover names and configured prover aliases to binaries inside the image, with a capability fixture proving that the Controlled alias reaches the intended binary; resolve runtime closures
    - _Requirements: 7.2, 7.4_

  - [x] 27.4 Implement the GNATprove sweep plan in `sweep.py`
    - One complete invocation per Solver with a single `--prover`, identical explicit limits, isolated cold proof state and `--debug-save-vcs`, with the fixture proving that archived inputs are the files actually sent
    - _Requirements: 17.3, 17.6_

  - [x] 27.5 Implement GNATprove source analysis with Libadalang in `source.py`
    - Name-resolved specification extraction with fail-closed dependency checks; line construct spans including Global and Depends contracts
    - Escape_Hatch matchers for pragma Assume, pragma Annotate with GNATprove and False_Positive or Intentional, and SPARK_Mode => Off regions; mapping of reported justifications for the cross-check
    - Interactive-proof rules for Participant-applied transformations and proof-assistant scripts; identifier renaming and declaration reordering for source-level Mutations
    - _Requirements: 20.2, 20.4, 21.2, 22.2, 31.2, 39.5_

  - [x] 27.6 Implement the GNATprove stage layout in `stages.py`
    - Separate translation and proof-output mounts for the child phases of the single GNATprove invocation, proven by a capability fixture; limit the adapter to Pilot capability Runs when the fixture fails
    - _Requirements: 10.2, 14.2_

  - [x] 27.7 Write golden-file tests for the GNATprove adapter
    - Fixtures for fully proved, partially proved, timeout, abnormal exit, every raw status and category, sequential and parallel provers, split goals, cache miss and hit, missing and malformed artifacts, Justified checks, every configured source construct, and Test_Vector pass, mismatch, expected error, timeout and compile failure
    - _Requirements: 14.2, 15.5, 15.8, 16.3, 21.2, 31.2_

  - [x] 27.8 Write container integration tests for the GNATprove adapter
    - Marked `containers`. Version probes and command shapes, effective limits, Cold_Run isolation with a prepopulated file cache, Tool-native sweep, Test_Vector builds, and source analysis on real Ada
    - _Requirements: 5.8, 11.2, 12.1, 17.3, 20.1_

- [x] 28. Implement the Creusot adapter in `scbench/adapters/creusot/`
  - [x] 28.1 Write the adapter manifest for the pinned Creusot version
    - Command forms of the pinned version (`cargo creusot`, `--only=coma`, `--only=prove`, `--replay`) and Why3find options (`-u`, `-f`, `-r`, `--no-cache`, `-j`, `-t`), with replay options listed as Proof_Affecting_Switches
    - Committed `proof.json` files as Solution proof state and `.why3find` as the Proof_Cache; calibration files; normal exit statuses
    - Every entry is confirmed by a capability fixture against the pinned version
    - _Requirements: 5.4, 6.2, 6.4, 8.7, 10.5, 11.2, 14.3_

  - [x] 28.2 Implement the Creusot Controlled strategy modes in `strategy.py`
    - Constrained Why3find: calibration velocity fixed at 1 or calibration data pinned in the image, tactics and splitting disabled, one Solver, one round at the declared limit
    - Harness-driven Why3: run `--only=coma`, then a proving pass through the pinned Why3 with one Solver, one fixed limit per call and no proof-time transformations
    - A capability fixture per mode that proves the effective limits and that the root goals match a complete Creusot verification; out-of-the-box Runs record the calibration file hash, velocities and scaled limits
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 6.3_

  - [x] 28.3 Implement the Creusot parsers in `parsers.py`
    - Coma files, `proof.json` certificates, Why3 session files where present, and the Solver_Inputs sent; root goals, attempt trees, statuses, labels and timing through the versioned mappings
    - _Requirements: 14.3, 15.1, 15.8, 16.3, 17.1, 18.1, 19.1_

  - [x] 28.4 Implement Creusot Solver probes and the sweep plan in `solvers.py`
    - Resolve each Solver in the Why3 configuration that Creusot's installation uses, with runtime closures; plan one proving pass per Solver through the selected Controlled strategy mode
    - _Requirements: 7.2, 7.4, 17.3_

  - [x] 28.5 Implement Creusot source analysis from compiler-resolved information in `source.py`
    - Specification extraction from the pinned `rustc` driver or Creusot's Front_End output with fail-closed dependency checks; all attribute, macro and import names from the manifest
    - Line construct spans; Escape_Hatch matchers for trusted items, Participant-written external specifications of library functions, code excluded by configuration flags and unsafe code; the trusted-item report for the cross-check
    - Interactive-proof rules, Borrow_Attribution_Rules support for prophecy and end-of-borrow constructs, and source-level Mutations
    - _Requirements: 20.4, 21.3, 21.4, 22.2, 26.3, 31.2, 39.5_

  - [x] 28.6 Implement Creusot build inspection and the stage layout in `stages.py`
    - Report build scripts, procedural macros, dependency sources and lockfile and vendored-crate hashes to the build-code policy check of task 8.6
    - Run `--only=coma` in the front-end container and proving in a separate container that reads the Coma output read-only
    - _Requirements: 8.7, 10.2, 14.3_

  - [x] 28.7 Write golden-file tests for the Creusot adapter
    - Fixtures for fully proved, partially proved, timeout, abnormal exit, every raw status and category, Why3find rounds and tactics in out-of-the-box Runs, calibration scaling, cache hit and miss, `-u` and `-f` modes, missing and malformed artifacts, every configured source construct, and Test_Vector outcomes
    - _Requirements: 6.3, 14.3, 15.5, 15.8, 16.3, 21.3, 31.2_

  - [x] 28.8 Write container integration tests for the Creusot adapter
    - Marked `containers`. Version probes and command shapes, both Controlled modes with effective limits, Cold_Run isolation with a prepopulated `.why3find`, staged containers, Tool-native sweep, Test_Vector builds, and source analysis on real Rust
    - _Requirements: 5.8, 10.2, 11.2, 12.1, 17.3, 31.2_

- [x] 29. Write end-to-end tests against the pinned containers
  - [x] 29.1 Write end-to-end scenarios for each Track
    - Marked `containers`, `postgres` and `linux_host`. One small Task per relevant Track through registration, Sign_Off, assignment, a normal Run, a Solver_Sweep, a control replay and Mutations, a Change_Request series, performance measurement, reports and exports, an integrity check and reproduction
    - _Requirements: 10.1, 17.3, 30.8, 39.4, 41.2, 43.10, 45.8, 48.5_

  - [x] 29.2 Write end-to-end negative scenarios
    - Combined pre-start failures with complete diagnostics and no process launch; different Solver closures between images; a macOS or emulated host refused for scored Runs; prepopulated caches ignored by Cold_Runs; a `proof.json` forged by build code never collected; an `uncataloged` justification excluded from headline results
    - _Requirements: 7.3, 9.5, 10.7, 11.2, 21.1, 34.1_

  - [x] 29.3 Write end-to-end reproduction tests
    - Reproduce an archived Run after the current configuration changed, and reproduce a Mutation_Run with regenerated mutant hashes
    - _Requirements: 48.1, 48.2, 48.8, 48.9_

- [x] 30. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 31. Implement the macOS Controller and path portability
  - _Requirements: 49.1–49.8, 53.1–53.2_
  - [x] 31.1 Extend controller configuration and endpoint models
    - Add approved macOS release/architecture pairs, versioned path-portability rules, controller dependency declarations, and `ServiceEndpointDescriptor` values for native macOS, local Linux service, and remote Results Store and Raw Artifact endpoints
    - Model endpoint identity, service type, authenticated peer identity, and credential/rotation references while structurally rejecting credentials, tokens, keys, and other secret values
    - Keep questions 107, 108 and 112 as `Approvable` configuration and refuse study operations that depend on proposed values
    - Run only the directly affected configuration and model tests
    - _Requirements: 49.1, 49.3, 49.8, 53.1, 53.2_

  - [x] 31.2 Implement the controller diagnostic/bootstrap service and CLI command
    - Add host-pair, local-dependency, data-service reachability/authenticated-peer, and configured-worker compatibility checks with complete structured results and one actionable corrective step per failure
    - Add `scbench controller diagnose`; a failed diagnostic starts no Run and reports detected and supported host pairs
    - Run only the directly affected diagnostic and CLI tests
    - _Requirements: 49.3, 49.4, 49.8_

  - [x] 31.3 Implement path canonicalization and collision validation
    - Record original UTF-8 names and compare versioned Unicode-normalized, case-folded forms; enforce relative POSIX separators and segments, reject absolute/backslash/traversal paths and declared Linux-incompatible names, and report every collision counterpart or violated rule
    - Validate complete corpus objects and source snapshots atomically before dispatch
    - Run only the directly affected path validation tests
    - _Requirements: 49.5, 49.6_

  - [x] 31.4 Implement portable source-snapshot round trips
    - Extend source snapshot manifests with original path identity, canonical comparison key, content hash, byte size and executable-file designation
    - Verify path identity, file bytes/hash and executable designation after Controller-to-worker and worker-to-Controller transfer
    - Run only the directly affected snapshot and archive tests
    - _Requirements: 49.5, 49.7_

  - [x] 31.5 Enforce controller-only operation boundaries
    - Wire corpus/configuration, Task/protocol records, Run submit/cancel/status, inspection, integrity, reports, exports and reproduction requests as macOS controller operations
    - Add a process-role guard that rejects local macOS launch of every Tool, Front End, Solver, test compiler, Test Vector executable, performance compiler and Performance Variant
    - Run only the directly affected orchestration and CLI tests
    - _Requirements: 49.2, 50.1, 50.2_

  - [x] 31.6 Write Property 49 and focused macOS Controller unit tests
    - **Property 49: Portable paths are collision-safe and round-trip exactly**
    - **Validates: Requirements 49.5, 49.6, 49.7**
    - Test supported/unsupported host pairs, complete bootstrap diagnostics, endpoint secret redaction, controller-only process denial, normalization/case collisions, separator/traversal errors, Linux-incompatible names, Unicode paths and executable-bit preservation
    - _Requirements: 49.1–49.8, 53.1, 53.2_

- [x] 32. Implement the Linux worker protocol and secure dispatch
  - _Requirements: 50.1–50.11, 53.3, 53.7–53.8_
  - [x] 32.1 Define versioned worker wire schemas and immutable plan identity
    - Add canonical-JSON Pydantic schemas for capability, submit, status, cancel, reconcile and evidence messages, plus public schema versions and transport-neutral client/service interfaces
    - Extend `ExecutionPlan` with assigned worker identity and `WorkerExecutionId`; persist canonical plan bytes/hash before dispatch and use identical bytes for local and remote workers
    - Run only the directly affected model, canonicalization and plan tests
    - _Requirements: 50.3, 50.4_

  - [x] 32.2 Implement worker trust policy and mutual authentication
    - Implement mutually authenticated TLS identity extraction, Controller and worker authorization from the Experiment Configuration, certificate issuer/rotation/revocation references, and optional authenticated local Unix-socket transport
    - Bind request sequence or nonce, `WorkerExecutionId` and plan hash for replay resistance; store identity and credential references but no secret material
    - Keep question 110 as `Approvable` configuration
    - Run only the directly affected trust-policy tests
    - _Requirements: 50.5, 50.6, 53.2_

  - [x] 32.3 Implement the worker service and Controller client
    - Implement capability inspection, submit, monotonic status, idempotent cancellation, reconciliation and evidence retrieval over the versioned protocol
    - Ensure the Linux worker alone launches scientific processes and reports worker-side Solver identity, Proof Cache, Hardware Class, resource-limit and Gate observations
    - Run only the directly affected worker service/client tests
    - _Requirements: 50.1, 50.2, 50.11_

  - [x] 32.4 Verify plans and input objects before worker execution
    - Require the worker to verify assigned identity, canonical plan hash, Experiment Configuration lock hash, platform image manifest digest and every referenced input object hash before process start
    - Return complete expected/observed mismatch evidence and one refused Run record without starting a process
    - Run only the directly affected preflight and refusal tests
    - _Requirements: 50.6, 50.7, 50.8_

  - [x] 32.5 Implement Evidence Manifest and output verification
    - Add a canonical signed or content-hash-rooted `EvidenceManifest` with worker identity, `WorkerExecutionId`, plan hash, terminal status and output object hashes
    - Verify authenticated/assigned identity, known execution ID, manifest signature/root, plan hash and each post-transport output hash before acceptance; reject mismatches and treat corrupt objects as absent
    - Run only the directly affected evidence and transport tests
    - _Requirements: 50.9, 50.10, 53.7, 53.8_

  - [x] 32.6 Extend the operations schema for durable dispatch state
    - Store `WorkerExecutionId`, plan hash, assigned worker identity, state, lease, heartbeat sequence/time, cancellation state and terminal-evidence digest before acknowledging submission
    - Add uniqueness and transition constraints needed for idempotent submit/status/cancel processing
    - Run only the directly affected operations-schema tests
    - _Requirements: 50.3, 53.3_

  - [x] 32.7 Write Property 50 and focused fake-worker tests
    - **Property 50: Worker dispatch and evidence are cryptographically bound**
    - **Validates: Requirements 50.3, 50.4, 50.5, 50.6, 50.7, 50.8, 50.9, 50.10**
    - Test byte-identical local/remote plans, unauthorized/unassigned identities, stale replay, plan/config/image/input/output mismatches, invalid manifest roots/signatures, monotonic status and repeated cancellation with a fake authenticated worker
    - _Requirements: 50.3–50.10, 53.3, 53.7, 53.8_

- [x] 33. Implement Mac-managed local workers and Worker Comparability
  - _Requirements: 51.1–51.7, 52.1–52.14_
  - [x] 33.1 Define the local worker provider interface and Podman machine provider
    - Add `create`, `start`, `stop`, `inspect`, `connect` and safe unclaimed cleanup behind a provider-neutral interface; implement Podman machine as the first provider using argv arrays
    - Keep approved provider/version matrices from question 108 as `Approvable` configuration
    - Run only the directly affected provider tests
    - _Requirements: 51.1_

  - [x] 33.2 Implement local worker observations and Run record integration
    - Probe and record Controller macOS release/architecture, provider name/version, guest kernel/architecture, virtualization/emulation modes, allocated CPU/memory, shared-filesystem mode, supported image platforms and local worker identity
    - Extend `RunRecord`, `EnvironmentRecord` and worker capability models with these values
    - Run only the directly affected model and probe tests
    - _Requirements: 51.2, 51.5_

  - [x] 33.3 Implement local worker preflight probes
    - Probe bidirectional path and bind-mount round trips, file bytes and executable bits, Unicode/case path behavior, guest clock source and monotonic clock, process/cgroup isolation, resource controls and requested OCI platform compatibility on first availability and after restart
    - Refuse functional execution with complete absent-capability evidence; allow functional execution when only timing comparability fails
    - Run only the directly affected preflight tests
    - _Requirements: 51.4, 51.5, 51.6, 51.7_

  - [x] 33.4 Implement configured Apple Silicon amd64 emulation
    - Permit amd64 images on arm64 macOS only for explicitly approved platform pairs, record native/image architectures and emulation mode, and classify every such execution as `emulated-not-comparable`
    - Keep native arm64/amd64 image coverage and permitted emulation pairs from question 111 as `Approvable` configuration
    - Run only the directly affected platform-selection tests
    - _Requirements: 51.3, 52.5_

  - [x] 33.5 Implement the Worker Comparability classifier and model extensions
    - Add the five-value closed enum and exact precedence algorithm for emulated, approved exact virtualization, other virtualization, approved native Linux and unknown cases with all undetermined facts
    - Extend `RunRecord`, `PerformanceRecord`, `EnvironmentRecord` and reproduction comparison models; keep virtualized timing approval from question 109 as `Approvable` configuration
    - Run only the directly affected classification and schema tests
    - _Requirements: 52.1, 52.2, 52.3, 52.4, 52.5, 52.6_

  - [x] 33.6 Integrate comparability into metrics, reports, performance and reproduction
    - Preserve functional/non-timing headline eligibility without adding a comparability-only Exclusion Flag; store timing/performance observations but project non-comparable values to unavailable headline inputs
    - Partition by comparability and architecture, report omitted counts, and compare SPARK/Creusot timing only on the same worker or approved equivalent workers; record every worker difference during reproduction
    - Run only the directly affected metric, report, performance and reproduction tests
    - _Requirements: 52.7, 52.8, 52.9, 52.10, 52.11, 52.12, 52.13, 52.14, 54.4, 54.5_

  - [x] 33.7 Write Properties 51 and 52 with focused comparability tests
    - **Property 51: Worker Comparability classification is total and mutually exclusive**
    - **Validates: Requirements 52.1, 52.2, 52.3, 52.4, 52.5, 52.6**
    - **Property 52: Non-comparable workers preserve function but never enter headline timing**
    - **Validates: Requirements 52.7, 52.8, 52.9, 52.10, 52.11, 52.12, 52.13, 52.14**
    - Include native Linux, approved and unapproved virtualization, Apple Silicon amd64 emulation, unknown facts, functional eligibility, no comparability-only flag, partitioning and cross-Tool pairing cases
    - _Requirements: 51.7, 52.1–52.14_

- [x] 34. Implement worker recovery and macOS reproduction
  - _Requirements: 53.1–53.8, 54.1–54.6_
  - [x] 34.1 Implement lease, heartbeat and reconciliation state machines
    - Reconcile interrupted or restarted workers by `WorkerExecutionId` and plan hash before replacement dispatch; accept repeated compatible status/evidence idempotently and attach them to one Run request and at most one Run record
    - Run only the directly affected operations and orchestration tests
    - _Requirements: 53.3, 53.4, 53.5_

  - [x] 34.2 Implement terminal-evidence conflict handling
    - Reject a different plan hash for one `WorkerExecutionId` and incompatible terminal results for one execution/plan pair, preserve earlier immutable records, and append safe integrity-review evidence
    - Run only the directly affected reconciliation-conflict tests
    - _Requirements: 53.5, 53.6_

  - [x] 34.3 Implement endpoint-neutral data transport integrity
    - Use one Results Store/archive interface for native macOS, local Linux service and remote endpoints; record endpoint/service/authenticated-peer identities without secrets
    - Hash every object after receipt, reject mismatches with expected/observed/source evidence, and treat rejected objects as absent
    - Run only the directly affected endpoint and transport tests
    - _Requirements: 53.1, 53.2, 53.7, 53.8_

  - [x] 34.4 Implement the macOS reproduction worker selector and provisioner
    - Derive required Linux architecture, image platform/digest, Solver closures, resource controls, protocol version and other capabilities from the corrected original Run record
    - Evaluate every authorized worker, optionally provision an approved local provider, keep all Tool/settings/Task/condition/property values record-driven, and record worker/comparability differences
    - Refuse with one complete per-worker missing-capability list when no worker qualifies
    - Run only the directly affected selector and planner tests
    - _Requirements: 54.1, 54.2, 54.3, 54.4, 54.5, 54.6_

  - [x] 34.5 Wire worker status, cancellation, diagnostics and reproduction into the CLI
    - Route `run`, `status`, `cancel` and `reproduce` through the worker client on supported macOS; expose reconciliation state and safe endpoint/worker identities without credentials
    - Run only the directly affected CLI tests
    - _Requirements: 49.2, 50.2, 53.2, 53.4, 54.1_

  - [x] 34.6 Write Properties 53 and 54 with focused recovery/reproduction tests
    - **Property 53: Worker reconciliation is idempotent and conflict-safe**
    - **Validates: Requirements 53.3, 53.4, 53.5, 53.6**
    - **Property 54: macOS reproduction selects only compatible authorized workers**
    - **Validates: Requirements 54.1, 54.2, 54.3, 54.4, 54.5, 54.6**
    - Generate repeated/reordered/interrupted evidence sequences and worker capability sets; verify one terminal record, conflict rejection, exact selection/refusal evidence, record-driven settings and timing-comparability outcomes
    - _Requirements: 53.3–53.6, 54.1–54.6_

- [x] 35. Write macOS Controller and Linux worker integration tests
  - _Requirements: 49.1–49.8, 50.1–50.11, 51.1–51.7, 52.1–52.14, 53.1–53.8, 54.1–54.6_
  - [x] 35.1 Add the fake-worker macOS-controller end-to-end scenario
    - Exercise diagnostics, corpus/protocol operations, portable snapshot dispatch, status/cancel, evidence verification, record finalization, reports/exports and reproduction while making scientific executables unavailable to the Controller process
    - Run only this directly affected end-to-end scenario
    - _Requirements: 49.2–49.7, 50.1–50.10, 54.1–54.5_

  - [x] 35.2 Add Podman machine integration tests
    - Mark tests `podman_machine`; skip with exact missing macOS pair, provider version, guest capability or image-platform prerequisites
    - Exercise create/start/stop/inspect/connect, post-restart preflight, bind mounts, executable bits, Unicode/case paths, monotonic clock, cgroups/resource controls, native platform and configured Apple Silicon amd64 emulation
    - Run only the Podman machine integration tests
    - _Requirements: 51.1–51.7, 52.3–52.6_

  - [x] 35.3 Add remote Linux worker and mutual-TLS integration tests
    - Mark tests `remote_worker`; use temporary test credentials to verify mutual identity, authorization, rotation/revocation references, replay resistance, byte-identical plan dispatch, cancellation and signed/rooted Evidence Manifests
    - Assert no secret value enters records or diagnostics
    - Run only the remote-worker integration tests
    - _Requirements: 50.3–50.11, 53.2_

  - [x] 35.4 Add path portability round-trip fixtures
    - Cover case-only and Unicode-equivalent collisions, POSIX/traversal violations, Linux-incompatible names, decomposed/composed Unicode, binary contents and executable designations through macOS/filesystem/worker round trips
    - Run only the portability fixture suite
    - _Requirements: 49.5, 49.6, 49.7_

  - [x] 35.5 Add non-comparable timing and report integration tests
    - Verify functional eligibility with stored but omitted timing/performance values, omission counts by comparability/architecture, no pooled partitions, same/equivalent-worker pairing and explicit not-comparable differences
    - Run only the comparability report/performance integration tests
    - _Requirements: 52.7–52.14_

  - [x] 35.6 Add reproduction and restart integration tests
    - Restart a local worker and interrupt a remote connection after dispatch, reconcile one terminal record, reject conflicting evidence and corrupted transported objects, then reproduce on a different compatible worker with record-driven settings and correct timing comparability
    - Run only the recovery and reproduction integration tests
    - _Requirements: 53.3–53.8, 54.1–54.6_

- [x] 36. Final macOS support checkpoint - Ensure all tests pass
  - Run the broad unit, property, integration and end-to-end suites, including available `podman_machine` and `remote_worker` tests; record exact prerequisite skips and ask the user if questions arise.
  - _Requirements: 49.1–49.8, 50.1–50.11, 51.1–51.7, 52.1–52.14, 53.1–53.8, 54.1–54.6_

## Notes

- All tasks are required, including every test task.
- macOS arm64/x86_64 hosts run the supported Controller control plane; all verifier, compiler, Solver, Test Vector and performance processes require an authenticated Linux Execution Worker.
- Local Podman machine and remote Linux workers use the same versioned protocol and byte-identical Execution Plan; provider, trust, image-coverage, timing-approval and data-service defaults remain `Approvable` configuration.
- Ordinary implementation subtasks run only their directly affected tests. Broad-suite execution is reserved for checkpoints, including Task 36.
- Each task references requirement criteria for traceability.
- Property tests use Hypothesis with at least 100 examples and carry the comment `# Feature: spark-creusot-controlled-benchmark, Property N: <title>`. Unit tests cover specific examples and edge cases.
- Tests marked `postgres`, `containers` or `linux_host` need a database, the pinned images or a scored Linux host; the rest of the suite runs without them, including on a development Mac.
- Tool-specific names (switches, file names, Creusot attributes and macros) live in adapter manifests and are confirmed against the pinned versions in tasks 26 to 28.
- Fields that depend on Open Questions or design-level questions carry `status: proposed | approved`. Study Runs refuse proposed values, so no task needs a question answered before it can be implemented.
- Checkpoints ensure incremental validation.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3"] },
    { "id": 3, "tasks": ["1.4", "2.1"] },
    { "id": 4, "tasks": ["2.2"] },
    { "id": 5, "tasks": ["2.3"] },
    { "id": 6, "tasks": ["2.4"] },
    { "id": 7, "tasks": ["2.5", "3.1"] },
    { "id": 8, "tasks": ["3.2"] },
    { "id": 9, "tasks": ["3.3"] },
    { "id": 10, "tasks": ["3.4", "3.5", "3.6", "4.1"] },
    { "id": 11, "tasks": ["4.2"] },
    { "id": 12, "tasks": ["4.3"] },
    { "id": 13, "tasks": ["4.4"] },
    { "id": 14, "tasks": ["4.5"] },
    { "id": 15, "tasks": ["4.6", "4.7", "4.8", "4.9", "5.1"] },
    { "id": 16, "tasks": ["5.2"] },
    { "id": 17, "tasks": ["5.3"] },
    { "id": 18, "tasks": ["5.4"] },
    { "id": 19, "tasks": ["5.5", "5.6"] },
    { "id": 20, "tasks": ["6"] },
    { "id": 21, "tasks": ["7.1"] },
    { "id": 22, "tasks": ["7.2"] },
    { "id": 23, "tasks": ["7.3"] },
    { "id": 24, "tasks": ["8.1"] },
    { "id": 25, "tasks": ["8.2"] },
    { "id": 26, "tasks": ["8.3"] },
    { "id": 27, "tasks": ["8.4"] },
    { "id": 28, "tasks": ["8.5"] },
    { "id": 29, "tasks": ["8.6"] },
    { "id": 30, "tasks": ["8.7"] },
    { "id": 31, "tasks": ["8.8", "8.9", "8.10", "9.1"] },
    { "id": 32, "tasks": ["9.2"] },
    { "id": 33, "tasks": ["9.3"] },
    { "id": 34, "tasks": ["9.4", "9.5", "10.1"] },
    { "id": 35, "tasks": ["10.2"] },
    { "id": 36, "tasks": ["10.3", "11.1"] },
    { "id": 37, "tasks": ["11.2"] },
    { "id": 38, "tasks": ["11.3"] },
    { "id": 39, "tasks": ["11.4"] },
    { "id": 40, "tasks": ["11.5"] },
    { "id": 41, "tasks": ["11.6"] },
    { "id": 42, "tasks": ["11.7", "11.8", "11.9", "11.10"] },
    { "id": 43, "tasks": ["12"] },
    { "id": 44, "tasks": ["13.1"] },
    { "id": 45, "tasks": ["13.2"] },
    { "id": 46, "tasks": ["13.3"] },
    { "id": 47, "tasks": ["13.4"] },
    { "id": 48, "tasks": ["13.5"] },
    { "id": 49, "tasks": ["13.6"] },
    { "id": 50, "tasks": ["13.7"] },
    { "id": 51, "tasks": ["13.8"] },
    { "id": 52, "tasks": ["13.9"] },
    { "id": 53, "tasks": ["13.10", "13.11", "13.12", "13.13", "13.14", "13.15", "13.16", "13.17", "14.1"] },
    { "id": 54, "tasks": ["14.2"] },
    { "id": 55, "tasks": ["14.3"] },
    { "id": 56, "tasks": ["14.4"] },
    { "id": 57, "tasks": ["14.5"] },
    { "id": 58, "tasks": ["14.6"] },
    { "id": 59, "tasks": ["14.7", "14.8", "14.9", "15.1"] },
    { "id": 60, "tasks": ["15.2"] },
    { "id": 61, "tasks": ["15.3"] },
    { "id": 62, "tasks": ["15.4"] },
    { "id": 63, "tasks": ["15.5"] },
    { "id": 64, "tasks": ["15.6", "15.7", "15.8", "15.9", "16.1"] },
    { "id": 65, "tasks": ["16.2"] },
    { "id": 66, "tasks": ["16.3"] },
    { "id": 67, "tasks": ["16.4"] },
    { "id": 68, "tasks": ["16.5"] },
    { "id": 69, "tasks": ["16.6"] },
    { "id": 70, "tasks": ["16.7", "16.8", "16.9", "16.10", "17.1"] },
    { "id": 71, "tasks": ["17.2"] },
    { "id": 72, "tasks": ["17.3"] },
    { "id": 73, "tasks": ["17.4"] },
    { "id": 74, "tasks": ["17.5"] },
    { "id": 75, "tasks": ["17.6"] },
    { "id": 76, "tasks": ["17.7", "17.8"] },
    { "id": 77, "tasks": ["18"] },
    { "id": 78, "tasks": ["19.1", "22.1"] },
    { "id": 79, "tasks": ["19.2", "22.2"] },
    { "id": 80, "tasks": ["19.3", "22.3"] },
    { "id": 81, "tasks": ["19.4", "22.4"] },
    { "id": 82, "tasks": ["19.5", "19.6", "20.1", "22.5", "22.6"] },
    { "id": 83, "tasks": ["20.2"] },
    { "id": 84, "tasks": ["20.3"] },
    { "id": 85, "tasks": ["20.4"] },
    { "id": 86, "tasks": ["20.5"] },
    { "id": 87, "tasks": ["20.6"] },
    { "id": 88, "tasks": ["20.7"] },
    { "id": 89, "tasks": ["20.8", "20.9", "20.10", "20.11", "21.1"] },
    { "id": 90, "tasks": ["21.2"] },
    { "id": 91, "tasks": ["21.3"] },
    { "id": 92, "tasks": ["21.4"] },
    { "id": 93, "tasks": ["21.5", "21.6", "23.1"] },
    { "id": 94, "tasks": ["23.2"] },
    { "id": 95, "tasks": ["23.3"] },
    { "id": 96, "tasks": ["23.4"] },
    { "id": 97, "tasks": ["23.5"] },
    { "id": 98, "tasks": ["23.6"] },
    { "id": 99, "tasks": ["23.7", "23.8", "23.9", "23.10", "23.11", "24.1"] },
    { "id": 100, "tasks": ["24.2"] },
    { "id": 101, "tasks": ["24.3"] },
    { "id": 102, "tasks": ["24.4", "24.5"] },
    { "id": 103, "tasks": ["25"] },
    { "id": 104, "tasks": ["26.1"] },
    { "id": 105, "tasks": ["26.2"] },
    { "id": 106, "tasks": ["26.3", "27.1", "28.1"] },
    { "id": 107, "tasks": ["27.2", "28.2"] },
    { "id": 108, "tasks": ["27.3", "28.3"] },
    { "id": 109, "tasks": ["27.4", "28.4"] },
    { "id": 110, "tasks": ["27.5", "28.5"] },
    { "id": 111, "tasks": ["27.6", "28.6"] },
    { "id": 112, "tasks": ["27.7", "27.8", "28.7", "28.8", "29.1", "29.2", "29.3"] },
    { "id": 113, "tasks": ["30"] },
    { "id": 114, "tasks": ["31.1"] },
    { "id": 115, "tasks": ["31.2", "31.3"] },
    { "id": 116, "tasks": ["31.4", "31.5"] },
    { "id": 117, "tasks": ["31.6"] },
    { "id": 118, "tasks": ["32.1"] },
    { "id": 119, "tasks": ["32.2", "32.6"] },
    { "id": 120, "tasks": ["32.3"] },
    { "id": 121, "tasks": ["32.4"] },
    { "id": 122, "tasks": ["32.5"] },
    { "id": 123, "tasks": ["32.7"] },
    { "id": 124, "tasks": ["33.1"] },
    { "id": 125, "tasks": ["33.2"] },
    { "id": 126, "tasks": ["33.3", "33.4"] },
    { "id": 127, "tasks": ["33.5"] },
    { "id": 128, "tasks": ["33.6"] },
    { "id": 129, "tasks": ["33.7"] },
    { "id": 130, "tasks": ["34.1", "34.3"] },
    { "id": 131, "tasks": ["34.2", "34.4"] },
    { "id": 132, "tasks": ["34.5"] },
    { "id": 133, "tasks": ["34.6"] },
    { "id": 134, "tasks": ["35.1", "35.2", "35.3", "35.4", "35.5", "35.6"] },
    { "id": 135, "tasks": ["36"] }
  ]
}
```
