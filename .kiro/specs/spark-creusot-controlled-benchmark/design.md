# Design Document

## Overview

The system is a reproducible experiment harness for comparing SPARK/GNATprove and Creusot under controlled and out-of-the-box verification conditions. Its core remains tool-neutral. Everything that depends on a concrete GNATprove, Creusot, Why3, Why3find, compiler, solver, source syntax, output format, or command-line version lives in a versioned tool adapter and its configuration.

The design has five governing rules:

1. **Evidence before interpretation.** A run first produces immutable source, environment, process, and raw-artifact evidence. Collectors then normalize that evidence into goals, solver attempts, timings, classifications, and outcomes.
2. **No implicit defaults.** A run uses a resolved, content-hashed configuration snapshot. The snapshot expands tool defaults, inherited settings, and adapter behavior into explicit values before the run starts.
3. **Append, never rewrite.** Results, corrections, derived metrics, audit entries, and artifact manifests are immutable. Corrections form an ordered overlay; they never replace source records.
4. **Condition separation is a type-level reporting rule.** An aggregate receives exactly one `ExperimentalCondition`. A report may place separate controlled and out-of-the-box tables next to each other, but no statistic can consume both.
5. **Reproduction is record-driven.** Reproduction reads the effective original record and its referenced immutable objects. It does not use the current corpus or current experiment defaults.
6. **macOS controls; Linux executes.** A supported macOS Controller Host may perform every control-plane operation, but every verifier, Front End, Solver, test compiler, Test Vector executable, performance compiler, and Performance Variant process runs on an authenticated Linux Execution Worker through the same versioned worker protocol used by remote workers.

### Recommended implementation stack

The recommendation is Python 3.14 or a later supported stable release, with Python 3.13 as the minimum. The [Python version status page](https://devguide.python.org/versions/) identifies 3.14 as a bugfix-supported release and 3.13 as security-supported at the time of this design. The implementation has these boundaries:

- Pydantic v2 models and generated JSON Schemas for strict input and record validation.
- Typer for the command-line interface and a small FastAPI service only if remote scheduling is later needed.
- PostgreSQL 18 or later for the append-only Results Store, serial write sequence, correction queries, transactional uniqueness constraints, and built-in UUIDv7 generation. PostgreSQL 17 or earlier remains supported when the application generates UUIDv7 values. The [PostgreSQL 18 release notes](https://www.postgresql.org/docs/18/release-18.html) document the built-in `uuidv7()` function.
- A content-addressed artifact store on a local filesystem for a single-host deployment, with an S3-compatible object store and object-lock policy as the multi-host replacement.
- Rootless Podman or another OCI-compatible runtime for pinned container execution, read-only source mounts, isolated networks, cgroup v2 accounting, and process cleanup.
- Polars or PyArrow for tabular derivation, Plotly for plots, and Jinja2 for static HTML/Markdown reports. DuckDB is an optional local query layer over archived Parquet objects.
- Hypothesis for property-based tests, pytest for unit and integration tests, and golden files recorded from every pinned tool version for adapter tests.

Python is recommended because adapter parsing, schema work, statistical aggregation, report generation, and Hypothesis have mature ecosystems. The trusted process-launching layer remains small, uses argument arrays rather than a shell, and validates every path and executable identity before launch. A Rust implementation would strengthen compile-time modeling but would increase the cost of report and parser development. The public record schemas and adapter protocol keep that choice reversible.

### Scope boundaries

The system owns:

- corpus and configuration validation;
- immutable registration of task and configuration versions;
- participant protocol records;
- pre-start checks and execution planning;
- isolated tool and solver execution;
- raw-artifact capture;
- normalization, gates, metrics, reports, exports, integrity checks, mutations, maintenance series, performance measurements, and reproduction.

The system does not decide unresolved study policy. Participant counts, the shared solver set, proof strategies, mutation counts, goal-matching thresholds, baseline languages, and similar choices are explicit configuration fields. Recommended defaults are listed in the Open Question Dependencies section and remain inactive until accepted in a study configuration.

### Research findings that constrain the adapters

The online documentation is evidence for adapter development, not a substitute for fixture tests against the exact pinned binaries.

- Current GNATprove documentation places `gnatprove.out` in the `gnatprove` subdirectory of the project object directory and documents SARIF output there as well. It also explains that report modes expose prover attribution and cache reuse. The command reference says `--report=statistics` adds timing and step information, while `--debug-save-vcs` preserves intermediate prover files. The meaning of bare `-d` is only documented as debug mode, so an adapter must not assume that `-d` alone preserves every solver input. See the [GNATprove output guide](https://docs.adacore.com/spark2014-docs/html/ug/en/source/how_to_view_gnatprove_output.html) and [command reference](https://docs.adacore.com/spark2014-docs/html/ug/en/appendix/command_line_invocation.html).
- The current SPARK Pro documentation lists Alt-Ergo, Colibri, cvc5, and Z3 as installed provers. GNATprove can use other Why3-supported provers from an explicitly supplied configuration, but the documented built-in prover definitions cannot be replaced that way. Controlled-condition images therefore need a preflight capability test and should use dedicated configured prover aliases or image-level pinned binaries rather than assume that a user `why3.conf` overrides a built-in alias. See [Alternative Provers](https://docs.adacore.com/spark2014-docs/html/ug/en/appendix/alternative_provers.html).
- GNATprove reads proof-affecting switches from both the command line and project files with documented precedence. The adapter must inspect every configured source, not just the final command. See [Project Attributes](https://docs.adacore.com/spark2014-docs/html/ug/en/appendix/project_attributes.html).
- GNATprove can try provers sequentially or in parallel and may interrupt other provers after one succeeds. This is why Unique Solver Counts require a separate Solver Sweep rather than inference from an ordinary strategy run. See [How to Run GNATprove](https://docs.adacore.com/spark2014-docs/html/ug/en/source/how_to_run_gnatprove.html).
- The current Creusot guide says `cargo creusot` translates Rust to Coma and invokes Why3find; `--only=coma` and `--only=prove` split those stages, while `--replay` reuses the existing `proof.json`. The guide's development examples also show release-sensitive library names, so concrete Creusot attributes, macros, imports, and command forms remain adapter data. This differs from the supplied `cargo creusot prove` hint. See the [Creusot guide](https://guide.creusot.rs/) and the frozen [v0.16 quick start](https://guide.creusot.rs/v0.16.0/).
- Creusot's installation guide confirms that the installation script uses Cargo, opam, pinned Why3 and Why3find versions, and downloaded or locally built provers. It also documents the installed Why3 and Why3find configuration locations. See [Creusot installation](https://guide.creusot.rs/installation.html).
- Why3find's documented stock strategy is result-dependent: short sequential prover attempts, parallel attempts at the reference limit, the first applicable tactic with recursively scheduled subgoals, then a longer parallel attempt. Its reference time is calibrated against a master machine. `.why3find` is an unversioned local prover cache; `--no-cache` bypasses reads but still writes it. Versioned `proof.json` certificates contain prover results, times, and tactics and act as proof hints. `-f` reconstructs without hints, `-u` updates with hints and is the default, `-r` only replays, and `-m` completes and minimizes. These facts mean stock Why3find is not assumed to meet the Controlled Condition. See the [Why3find manual](https://github.com/xldenis/Why3-Find/blob/master/README.md).
- GNATprove stores proof results in Why3 session files and can replay them with altered limits; it also supports manifest files that carry per-entity proof settings. Committed session and manifest files are therefore Solution proof state, not ordinary cache, and replay-related options are Proof-Affecting Switches. See [GNATprove team workflows](https://docs.adacore.com/spark2014-docs/html/ug/en/source/how_to_use_gnatprove_in_a_team.html) and [How to Run GNATprove](https://docs.adacore.com/spark2014-docs/html/ug/en/source/how_to_run_gnatprove.html).
- Why3 distinguishes valid, invalid, unknown, timeout, out-of-memory, step-limit, failure, and high-failure results, and can print driver-produced solver tasks. Adapter outcome maps must preserve the original result before normalizing it. See the [Why3 command documentation](https://why3.org/doc/manpages.html).
- Mariposa generates semantics-preserving SMT query mutations, including assertion shuffling, symbol renaming, and solver reseeding, then executes each mutant independently. This design adopts the mutation mechanisms, but stores every seed, generator version, input hash, and outcome in the harness's own records. See the [Mariposa project](https://github.com/secure-foundations/mariposa) and [paper](https://www.andrew.cmu.edu/user/bparno/papers/mariposa.pdf).

The current public GNATprove documentation reviewed for this design did not establish the schema or stability of machine-readable `.spark` files. Their presence, location, and parseability are therefore adapter capabilities to verify against each pinned version. Likewise, concrete Creusot attributes and macros are never hard-coded in core logic; the pinned adapter manifest supplies them.

Content from the linked sources was rephrased for compliance with licensing restrictions.

## Architecture

### System context

```mermaid
flowchart LR
    U[Participant / Experimenter / Reviewer] --> CLI[Typer CLI on Controller Host]
    CLI --> DIAG[Controller Diagnostic / Bootstrap]
    CLI --> ORCH[Run and Protocol Orchestrator]
    ORCH --> CORPUS[Corpus and Configuration Registry]
    ORCH --> PORT[Path Portability Service]
    ORCH --> PRE[Pre-start Check Engine]
    PRE --> WC[Worker Client]
    WC <-->|mTLS, versioned protocol| LW[Local Linux Worker]
    WC <-->|mTLS, versioned protocol| RW[Remote Linux Worker]
    LW --> EXEC[Linux OCI Execution Engine]
    RW --> EXEC
    EXEC --> A1[GNATprove Adapter]
    EXEC --> A2[Creusot Adapter]
    EXEC --> SOLVER[Direct Solver Executor]
    A1 --> STAGE[Per-run Staging Area]
    A2 --> STAGE
    SOLVER --> STAGE
    STAGE --> CAS[Content-addressed Artifact Archive]
    STAGE --> COLLECT[Collectors and Normalizers]
    COLLECT --> GATES[Post-run Gate Engine]
    GATES --> STORE[Append-only Results Store]
    STORE --> DERIVE[Metric Derivation]
    CAS --> DERIVE
    DERIVE --> STORE
    STORE --> REPORT[Reports and CSV/JSON Exports]
    CAS --> REPRO[Reproduction Planner]
    STORE --> REPRO
    REPRO --> WC
```

### Deployment model

The first Linux-only deployment may still use one scheduler with PostgreSQL and a local content-addressed artifact directory. The supported macOS deployment separates the control plane from scientific execution:

- a supported arm64 or x86_64 macOS `ControllerHost` runs the Typer CLI, corpus/configuration and protocol services, scheduling, record inspection, integrity checks, reports, exports, and reproduction request handling;
- one or more authenticated Linux `ExecutionWorker` instances perform all scientific execution and worker-side probes;
- local and remote workers receive byte-identical immutable `ExecutionPlan` documents and use the same protocol;
- PostgreSQL and the artifact archive may run as native macOS services, services inside a local Linux VM/container-machine, or remote services behind one endpoint interface.

The scheduler resolves all immutable inputs into an `ExecutionPlan`, assigns a `WorkerExecutionId`, and persists both before dispatch. A worker receives only that plan and referenced content hashes, verifies the plan, configuration lock, image digest, and every input object before process start, and uploads artifacts before returning terminal evidence. The Controller verifies the authenticated worker identity, execution ID, plan hash, evidence-manifest authenticity or rooted content hash, and every output object hash before asking the store to commit the final record. The scheduler writes the record through one transactional append procedure.

The run queue, execution journal, worker leases, heartbeats, terminal-evidence digests, and host reservations live in a separate mutable `operations` schema with a separate database role. They are not Results Store records, do not consume Results Store write sequences, and are never included in scientific exports. Only terminal records and required audit records cross into the immutable Results Store.

A Run has an externally generated `execution_id` and a `WorkerExecutionId`, each used as an idempotency key in its boundary. The scheduler persists the execution journal before acknowledging submission. On restart or connection loss, it reconciles by `(WorkerExecutionId, ExecutionPlan hash)`: it reconnects to the worker, resumes status observation, or accepts one compatible terminal evidence set. It dispatches a replacement only after reconciliation proves that no execution can continue. Repeated compatible status or terminal evidence attaches to one Run request and at most one `RunRecord`; conflicting plan hashes or incompatible terminal results are rejected and retained for integrity review.

### macOS Controller architecture

#### Controller diagnostics and bootstrap

`ControllerDiagnosticService.check(configuration)` returns a structured result for every check rather than stopping at the first failure. It reports:

- the detected operating system, macOS release, and arm64 or x86_64 architecture against the approved support matrix;
- the presence and version of each local CLI, TLS, database-client, object-store, Git, provider, and serialization dependency required by selected controller operations;
- reachability and authenticated peer identity for the Results Store and Raw Artifact archive endpoints;
- every configured worker's authenticated identity, protocol version, Linux architecture, image-platform coverage, capabilities, and compatibility status.

The `scbench controller diagnose` command renders every failed check with a stable code and an actionable corrective step. A failed diagnostic starts no Run. Controller-only commands are registered separately from worker execution commands, and the macOS process launcher rejects any plan stage whose role is verifier, Front End, Solver, test compiler, Test Vector executable, performance compiler, or Performance Variant.

#### Path Portability Service

`PathPortabilityService` validates corpus objects and source snapshots before transfer. It records each original UTF-8 path and computes a versioned comparison key from Unicode normalization plus configured case folding. The service:

1. requires repository-relative POSIX paths, rejects absolute paths, backslashes as separators, empty segments, `.` and `..`, NUL, and names forbidden by the declared Linux execution environment;
2. detects exact, case-insensitive, and Unicode-normalization-equivalent collisions by comparison key while retaining original names in diagnostics;
3. validates every path before materialization on a case-insensitive filesystem and before dispatch;
4. packages path text, file bytes, content hash, and executable-file designation in a canonical snapshot manifest;
5. verifies the same path identities, hashes, and executable designations after Controller-to-worker and worker-to-Controller round trips.

Canonical forms exist only for comparison. The archive and worker preserve original path text. The portability-rule reference and version are part of the Task/source snapshot evidence.

### Linux Execution Worker protocol

The recommended first transport is mutually authenticated TLS over HTTP with canonical-JSON Pydantic wire models. A gRPC/protobuf transport may be added behind the same client and service interfaces. Schemas are public, versioned, content-hashed, and transport-independent. Large objects use streaming content-addressed transfer rather than embedding bytes in RPC messages. A local Unix-domain socket may replace TCP for a co-resident endpoint, but it still authenticates the configured worker identity and applies the same authorization and message schemas.

The protocol exposes capability inspection, submit, status, cancel, object transfer, reconciliation, and evidence retrieval. Requests include a protocol version, `WorkerExecutionId`, immutable `ExecutionPlan` bytes/hash, nonce or monotonic request sequence, and authenticated Controller identity. Worker authorization is an approved Experiment Configuration policy. Certificate issuer, subject/SPIFFE-style identity, rotation generation, expiry, and revocation-policy references may be recorded; certificates, private keys, access tokens, and other secret values are not.

The worker verifies its assigned identity, plan hash, configuration-lock hash, image manifest digest, and all referenced input hashes before starting a process. Cancellation is idempotent: a worker records the request, stops the execution cgroup when active, and returns the same terminal cancellation state on repetition. Status is monotonic and includes a lease/heartbeat sequence. Terminal output is described by a canonical `EvidenceManifest` containing worker identity, `WorkerExecutionId`, plan hash, output object hashes, terminal status, and either a worker signature or a content hash rooted in the manifest, as selected by the approved trust policy. The Controller rejects unknown execution IDs, unauthorized or unassigned worker identities, stale/replayed submissions, mismatched plan hashes, invalid signatures or rooted hashes, and object hash mismatches.

All scientific checks occur inside the worker that runs the plan. Solver identity, Proof Cache isolation, Hardware Class, cgroup limits, effective settings, process telemetry, and protocol Gate evidence are worker observations. Local and remote workers differ only in provisioning and network endpoint; they do not differ in plan bytes or scientific semantics.

### Mac-managed Local Linux Worker

`LocalWorkerProvider` defines `create`, `start`, `stop`, `inspect`, `connect`, and `delete_if_unclaimed`. Podman machine is the recommended first provider because it supplies a managed Linux VM on macOS while retaining the existing OCI runtime. Additional providers plug in without changing the worker protocol or plan.

The provider adapter records Controller macOS release/architecture; provider name/version; guest kernel/architecture; virtualization and emulation modes; allocated CPUs and memory; shared-filesystem mode; supported image platforms; and worker identity. On first availability and after every restart, the local worker runs preflight probes for bidirectional path sharing and bind mounts, file-byte and executable-bit round trips, Unicode and case behavior, monotonic clock availability and clock source, process/cgroup isolation, resource-controller delegation, and requested OCI platform compatibility. Each result records observed values, worker identity, and timestamp.

An arm64 Controller may use an amd64 image through emulation only when an approved platform-pair policy explicitly allows it. Such Runs may produce functional and exploratory evidence, but `WorkerComparability` is `emulated-not-comparable`; emulation can never be inferred from image success alone.

### Worker timing comparability

`classify_worker_comparability(observation, configuration)` is total and uses this precedence:

1. if emulation or instruction-set translation is observed, return `emulated-not-comparable`;
2. if virtualization is known to be present, emulation is known absent, and every exact attribute of an approved virtualized Hardware Class matches, return `approved-virtualized-comparable`;
3. if virtualization is known to be present but step 2 does not hold, return `virtualized-not-comparable`;
4. if native Linux without virtualization or emulation is observed and every approved native Hardware Class requirement is met, return `native-linux-comparable`;
5. otherwise, including any undetermined virtualization, emulation, architecture, or required class attribute, return `unknown` and list every undetermined fact.

Each Run and Performance Record gets exactly one value. A non-comparable value adds no Exclusion Flag by itself. Proof outcomes, Test Vector results, goal/solver/encoding counts, line and Escape Hatch measures, and other non-timing values remain eligible when all other headline rules pass. CPU, wall-clock, stability-time, and performance repetition values remain stored as observations but become `Unavailable(reason=worker_not_timing_comparable)` when constructing headline timing/performance inputs.

Reports partition timing and performance by `WorkerComparability` and worker architecture and never pool partitions. SPARK/Creusot timing pairing requires the same worker instance or worker instances explicitly approved as equivalent members of the same timing-comparable Hardware Class, comparability value, and architecture. Otherwise the comparison is `not_comparable`, names each difference, and still reports non-timing comparisons. Reports show exclusion-from-timing counts by comparability and architecture next to each affected distribution.

### Portable data services and transport integrity

`ServiceEndpointDescriptor` contains endpoint ID, service type, location kind (`macos`, `local_linux_service`, or `remote`), transport, authenticated peer identity, and credential/rotation reference. It never contains secret material. Native macOS PostgreSQL, PostgreSQL in a managed local Linux service, and remote PostgreSQL all implement the same Results Store client interface; archive endpoints follow the same rule.

Every object transfer is content addressed. The receiver hashes bytes after transport and compares the result with the `ExecutionPlan` or `EvidenceManifest` before acceptance. A mismatch records expected and observed hashes plus the source endpoint, rejects the object, and treats it as absent for downstream artifact requirements.

### macOS reproduction worker selection

A reproduction requested on supported macOS remains record-driven. `ReproductionWorkerSelector` derives required Linux architecture, image platform/digest, Solver closures, resource controls, protocol version, and other capabilities from the corrected original record. It evaluates every authorized worker and may provision an approved local provider when no running worker qualifies. Selection never changes Tool, image, Solver, settings, Task, condition, Property Level, or sweep values.

When the selected worker differs from the original, the new Run Record lists worker identity, Hardware Class, architecture, virtualization, emulation, and comparability differences. Outcome and per-goal comparisons still run. Timing is comparable only when Requirement 52's pairing predicate holds. If no worker qualifies, one `RefusedRunRecord` lists every missing capability and every evaluated worker without starting a scientific process.

### Trust boundaries

- Task definitions, source commits, adapter output, tool logs, solver text, worker capability claims, endpoint metadata, and fetched container metadata are untrusted input.
- Controller/worker connections use mutually authenticated identities and an approved authorization policy. Certificate and rotation references may enter records; credentials, tokens, private keys, session secrets, and certificate private material never do.
- `WorkerExecutionId`, immutable plan hash, authenticated identities, and request sequence/nonce bind each dispatch and evidence response against replay or cross-execution substitution.
- Commands are assembled from typed adapter templates. User-provided strings never enter a shell command.
- The macOS Controller process boundary permits control-plane commands only; every scientific process role is denied unless the target is an authenticated Linux worker.
- Source trees are mounted read-only inside the Linux worker sandbox. A separate output volume, temporary home directory, and explicit cache volumes receive writes.
- Run containers have no network by default. A study can enable a named network policy only for a declared external proof cache; such runs cannot be Cold Runs.
- Artifact paths are normalized under a staging root; absolute paths, `..`, links escaping the root, devices, and sockets are rejected. Controller-side source paths also pass the versioned portability rules before dispatch.
- Database roles used by the application have no `UPDATE`, `DELETE`, or `TRUNCATE` rights on immutable tables.

#### Participant build-code policy

Creusot solutions build offline from vendored, content-hashed crates and a hashed `Cargo.lock`. Pre-start checks reject `build.rs`, non-allowlisted procedural macros, dependency paths outside the source snapshot, and any dependency missing from the study allowlist. Ada project files receive the same treatment: imported projects and tool packages must be pinned, and project or build configuration that can execute arbitrary external commands is rejected.

Execution uses separate container stages and disjoint output mounts:

1. The front-end stage reads the participant source and writes only translation output. Creusot runs `--only=coma`. GNATprove has no documented standalone `gnat2why` interface, so the adapter invokes the complete GNATprove command in one container but assigns separate translation and proof-output mounts to its child phases; a pinned-version capability fixture must prove that separation.
2. The proving stage reads the stage-one source and translation outputs as read-only and is the only logical writer of proof results, sessions, certificates, and Solver Inputs. For Creusot this is a separate container. For GNATprove it is the `gnatwhy3`/prover portion of the capability-proven complete invocation; participant-writable build output is never mounted there.
3. Collectors read proof evidence only from the proving output mount. Test compilation and execution use a separate container and cannot alter proof evidence.

If a pinned GNATprove version cannot enforce and demonstrate this mount separation, it may run only for Pilot capability work. The exact stage boundaries remain adapter capabilities verified against each pinned version.

### Run lifecycle

```mermaid
stateDiagram-v2
    [*] --> Received
    Received --> Refused: one or more pre-start checks fail
    Received --> Planned: all checks pass
    Planned --> Dispatched: plan and Worker Execution ID persisted
    Dispatched --> Running: authenticated worker accepts verified plan
    Running --> Reconciling: lease expires or connection is interrupted
    Reconciling --> Running: matching worker status resumes
    Reconciling --> Collecting: compatible terminal evidence found
    Running --> Collecting: normal exit, cancellation, signal, or budget expiry
    Collecting --> Archiving: preserve all available evidence
    Archiving --> Normalizing: evidence manifest and objects verified
    Normalizing --> Gating: normalized evidence available
    Gating --> Recorded: exactly one RunRecord appended
    Refused --> [*]: exactly one RefusedRunRecord appended
    Recorded --> Derived: metrics may be appended later
    Derived --> [*]
```

All independent pre-start checks run even after one failure where safe. A check that depends on a failed prerequisite is recorded as `not_evaluated` with the prerequisite named. No tool verification process starts unless every required check passes.

### Tool adapter architecture

An adapter is identified by `(tool, tool_version, adapter_version)` and has a signed or content-hashed manifest. It implements these interfaces:

```text
ToolAdapter
  capabilities(environment) -> CapabilityReport
  resolve_settings(task, condition, config) -> AssignedSettings
  inspect_solution(commit) -> SolutionInspection
  probe_environment(image) -> EnvironmentProbe
  probe_solvers(image, settings) -> [ResolvedSolver]
  resolve_runtime_closure(image, executable) -> RuntimeClosure
  plan_controlled_strategy(task, settings) -> ControlledStrategyPlan
  plan_verification(run_request, assigned_settings) -> ProcessPlan
  plan_solver_sweep(run_request, assigned_settings) -> [ProcessPlan]
  plan_tests(task, solution) -> ProcessPlan
  plan_performance(task, variant) -> ProcessPlan
  discover_artifacts(staging_root) -> [DiscoveredArtifact]
  normalize(raw_artifacts, mappings) -> NormalizedRun
  extract_specification(source_tree, extraction_rules) -> ExtractedSpecification
  classify_lines(source_tree, classification_rules) -> LineClassification
  detect_escape_hatches(source_tree, catalog) -> EscapeHatchInventory
  detect_interactive_proof(source_tree, raw_artifacts, rules) -> InteractiveProofInventory
  proof_cache_plan(source_tree, run_kind) -> ProofCachePlan
  generate_source_mutation(source_tree, kind, seed) -> MutatedSource
```

The manifest contains command templates, supported artifact kinds, version probes, normal completion statuses, proof-affecting option sources and precedence, cache locations, parser selection, status mappings, goal/category mappings, line rules, escape-hatch matchers, specification selectors, interactive-proof rules, and capability probes. A new tool version cannot run until its adapter fixtures pass and its manifest is registered.

## Components and Interfaces

### Corpus and Configuration Registry

The registry stores immutable `TaskVersion`, `ExperimentConfigurationVersion`, adapter manifests, extraction/classification catalogs, schemas, and workload/test-vector objects. Source files remain in Git; the registry records full commit hashes and content-addressed bundles so that a deleted branch does not make an old task unavailable.

#### Task registration

`register_task(definition, configuration_version)` performs strict schema validation, cross-field validation, Test Vector validation, Track-specific validation, reference resolution, uniqueness checks, and content hashing in one transaction. It reports all independent errors. A task's semantic content hash covers every field required by Requirements 1 and 2, including Test Vectors, Workload, baseline, seed source, and port direction. The version identifier is experimenter-supplied by default; re-submitting identical content under a new identifier is rejected as a no-change version unless Open Question 2 selects an alias policy.

#### Experiment configuration format

Authors edit UTF-8 YAML for readability, but YAML is not the hashed form. The loader:

1. rejects duplicate keys, unknown keys, implicit timestamps, non-finite numbers, and aliases;
2. validates against a versioned JSON Schema;
3. expands every default and referenced policy into an explicit Pydantic model;
4. emits RFC 8785-style canonical JSON, but encodes every decimal and every integer outside the IEEE-754 exact safe range `[-(2^53-1), 2^53-1]` as a schema-tagged decimal string rather than a JSON number;
5. computes `SHA-256("experiment-configuration-v1\0" || canonical_json)`;
6. stores the source YAML, canonical lock document, schema version, explicit configuration version, and hash.

Ordered lists remain ordered where order affects behavior, such as solver strategy. Set-like collections are sorted during normalization. Durations become integer milliseconds; content hashes are lowercase hexadecimal SHA-256 values. Large integer and decimal rejection as JSON numbers applies to both author input and the generated configuration lock. A run always references the immutable lock document, never mutable YAML.

The schema has top-level sections for tools/images, adapters, Controller Host support pairs, path-portability rules, worker protocol and trust policy, authorized worker identities, local-worker providers and platform-pair policies, service endpoints, worker comparability and timing-equivalent classes, hardware classes, tasks/settings, conditions, solvers and drivers, proof-affecting switches, caches, tests, artifacts, vocabularies, mappings and rules, gates, participants/pilot, mutations, maintenance, performance, statistics, exports, and reproduction tolerances. Every Open Question-dependent field, including questions 107–112, has `status: proposed | approved`, and the system refuses study runs that depend on a proposed value. Pilot capability runs may use proposed values and receive the `pilot` flag.

### Pre-start Check Engine

Checks are pure or probe-based functions returning:

```text
CheckResult {
  check_name,
  status: passed | failed | not_evaluated,
  reasons[],
  evidence_refs[],
  started_at,
  ended_at
}
```

The engine builds a dependency graph and evaluates all reachable checks. Checks include request completeness, Task/Tool/Property validation, assignment/configuration resolution, sign-off state, commit identity, Proof-Affecting Switch inspection, test configuration, category mappings, cache isolation, image digest, component versions, host class, solver identity, driver resolution, and reproduction/mutation constraints.

A sign-off absence is not a refusal; it is carried into the post-run unscored gate. All refusal-producing conditions generate one `RefusedRunRecord` with the full request, every failure, and every blocked check.

### Controlled Solver Identity Service

For a Controlled Condition request, the service probes both tool images even though the requested run executes only one tool.

1. It loads each platform-specific image manifest by digest and mounts the controlled solver payload read-only at a fixed path.
2. Each adapter resolves the configured prover alias using the exact settings and Why3 configuration for that Task.
3. It follows symlinks inside the container namespace and rejects an absent, non-regular, non-executable, or escaping path.
4. It runs the configured version probe with a short configured timeout and captures raw stdout/stderr.
5. It hashes the resolved executable bytes and its resolved runtime closure. The closure includes dynamic libraries selected by the image loader and, for launcher-based solvers, the interpreter, launcher, runtime directories, and declared package files. The adapter emits each path and hash plus a deterministic closure hash. Colibri and every other pinned solver must be checked by a fixture to establish whether it launches as a native executable, script, or runtime-hosted program; the core does not assume one form.
6. It resolves the Why3 driver and recursively hashes its imported files into a deterministic driver-bundle hash.
7. It compares the two Tools' solver name, self-reported version, executable hash, and runtime-closure hash with each other and with the expected identity. Driver hashes are recorded but not required to match unless the study enables the stricter Open Question 8 policy.

The default identity is `(name, version, executable hash, runtime-closure hash)`. Statically linked or self-contained solver payloads copied identically into both images are preferred. Controlled runs are refused when closures differ or cannot be resolved. A wrapper script is not accepted merely because its final executable matches. If Open Question 16 permits launchers, the approved closure policy must cover the complete launcher chain.

The preferred packaging is one immutable solver payload copied into both tool images during image construction. A runtime read-only mount is allowed only when both images can execute it with the same closure. GNATprove's documented inability to replace built-in aliases means each pinned adapter must prove, with a capability fixture, that its controlled alias reaches the intended binary. Failure refuses the run.

A post-run verifier extracts every actual solver launch from process telemetry and artifacts. An unexpected path, executable hash, closure hash, version, limit, or Solver adds `invalid-settings`; absent telemetry adds the applicable incomplete flag. A pinned launch shim used only for observation is part of the harness, not the Solver identity: it must `execve` the already resolved Solver without changing argv, environment, limits, working directory, or file descriptors, and the verifier records both shim and final executable hashes.

### Controlled strategy execution

Controlled strategy is explicit configuration, not a core hard-coded command. Each adapter registers a `ControlledStrategyMode`, command template, effective-limit evidence, and capability-fixture hash. The configuration selects one proven mode per Tool and Task, and records any non-alignment as required by `Prover_Strategy_Alignment`. This implements the decisions left open by Open Questions 9, 10, 11, 12, and 18.

#### Creusot modes

The adapter may expose either of these modes:

1. **Constrained Why3find.** A pinned Why3find configuration fixes calibration velocity at `1`, or uses calibration data pinned in the image and identical on every scored host. It disables tactics and splitting, selects one Solver, and runs one round at the declared per-call limit. The stock Why3find strategy does not provide these semantics by itself; the pinned adapter must prove the exact command and effective timeout with an integration fixture.
2. **Harness-driven Why3.** `cargo creusot --only=coma` produces Coma, then the harness invokes the pinned Why3 library or command through an adapter-owned proving pass with one Solver, one fixed limit per call, and no proof-time transformations. The adapter fixture must prove that the resulting root goals and Solver Inputs correspond to a complete Creusot verification.

The default is the first mode whose capability fixture passes for the pinned adapter, in the order approved by the Experiment Configuration. If neither mode is proven, the System refuses the Controlled Run. It never silently falls back to stock `cargo creusot`.

#### GNATprove modes

The GNATprove strategy declaration explicitly names mode, proof generation, prover, timeout, steps, memory, parallelism, goal-splitting behavior, and every other proof-affecting source. The recommended default uses no `--level` preset, one `--prover`, `--proof=per_check` or its pinned-version equivalent, explicit `--timeout`, `--steps`, `--memlimit`, and configured `-j`. The [GNATprove switch reference](https://docs.adacore.com/spark2014-docs/html/ug/en/appendix/command_line_invocation.html) documents these controls and states that `--debug-save-vcs`, rather than bare debug mode, preserves intermediate prover files. A capability fixture must confirm the exact pinned-version behavior and whether any internal transformation remains.

#### Limits and calibration

Every `SolverAttempt` records the declared limit, its measure and scope, the effective limit passed to the Solver after scaling or rounding, the source of that evidence, and a calibration-data hash or explicit `not_applicable`. In the Controlled Condition, any unapproved scaling or effective-limit difference triggers Requirement 5.8.

Out-of-the-box Creusot runs retain the pinned version's documented rounds, tactics, and calibration. Their declared defaults include the calibration policy. The Run records the calibration file hash, local velocity values, reference limits, and effective scaled limits so Requirement 6.3 compares like with like. The [Why3find manual](https://github.com/xldenis/Why3-Find/blob/master/README.md) documents its multi-round strategy and master-machine calibration; each adapter still verifies the serialized calibration format and effective behavior with fixtures.

### OCI Execution Engine

The engine accepts a fully resolved `ExecutionPlan` containing platform-specific image manifest digest, optional multi-architecture index digest, argv arrays, environment allowlist, mounts, resource limits, run budget, expected outputs, process-observation policy, and optional CPU set. It performs these operations:

- materialize the exact source commit into a content-hashed read-only tree;
- verify tree contents against the commit;
- create empty output, home, XDG, and declared cache mounts;
- disable networking unless the plan explicitly permits it;
- start each execution stage in its own container and record the host monotonic and UTC clocks;
- monitor every descendant process, effective parallelism, CPU time, wall time, signals, executable path, runtime closure, and configured resource limits;
- on budget expiry or abnormal termination, stop the whole cgroup/process group and wait for exit;
- run Test Vectors only after verification when the requirements permit it, using a separate measured phase and container;
- preserve stdout, stderr, process telemetry, and all existing expected artifacts.

#### Platform and host policy

Scientific execution always occurs on Linux workers. Native macOS processes may run only controller operations. Each worker records the declared `HardwareClass`, including CPU architecture, CPU model, core count, memory, kernel, OCI runtime, bare-metal or VM type, frequency governor, turbo/boost state, and SMT state. Timed verification and performance configuration may also require a fixed cpuset; the recorded effective affinity must equal it.

The System pulls and records the platform-specific OCI image-manifest digest. It also records the multi-architecture index digest when one was used to resolve the platform, but never treats that index as the executable image identity. A native remote Linux worker may be timing-comparable. A Mac-managed Linux VM is classified by the exact Worker Comparability algorithm; an approved exact virtualized Hardware Class may be timing-comparable only when the corresponding Approvable protocol policy is approved. Apple Silicon amd64 emulation is permitted only for configured functional or exploratory execution and is always `emulated-not-comparable`.

#### Process observation and timing

Run-total CPU and memory accounting comes from the delegated cgroup v2 subtree. Per-attempt Solver time uses Tool- or Solver-reported values as the primary source. A low-overhead exec/exit tracer records every Solver launch, exit, executable identity, and concurrency transition because `/proc` polling can miss short processes.

The adapter selects one configured tracer that has passed an overhead calibration fixture:

- a tracer inside the container PID namespace using a kernel-supported event interface; this gives complete launch coverage but may require an approved capability or helper privilege; or
- the pinned launch shim described by the identity service; this works rootlessly and has a smaller scope, but observes only commands routed through the adapter.

The worker records tracer kind, version, privileges, calibration result, and the source of every timing and parallelism value as required by Requirement 19.4. If the required event interface or delegated cgroup controllers are unavailable, the Run is refused rather than downgraded. `ptrace` tracing is allowed only for capability and debugging Runs whose timing is not reported because its overhead can perturb results.

Verification timing excludes preflight and Test Vector phases. Performance measurements use a dedicated host reservation by default and reject a different Hardware ID for the same Task version.

### Proof Cache and Proof-State Controller

Each adapter declares every cache and proof-state location and classifies it as cache, proof certificate, interactive proof, session, manifest, or source. A Cold Run gets:

- an ephemeral empty home and XDG hierarchy;
- an empty mount over every external cache location;
- no network cache access;
- version-specific cache-bypass options;
- a read-only source tree;
- a proving-stage-only artifact/output tree.

For Why3find, committed `proof.json` is Solution content because it is versioned with the sources and contains tactics, results, times, and hints. `.why3find` is the Proof Cache. A Cold Run starts with an empty `.why3find` and passes `--no-cache`; the adapter records that this bypasses reads but may still update the isolated directory. It also records whether proving used `-u` or `-f`. The default is `-u`, Why3find's normal update-with-hints mode, while `-f` is an approved configuration choice pending the scored-run decision in the Design-level questions. `-r`, Creusot `--replay`, and other replay controls are Proof-Affecting Switches and are not allowed unless Assigned Settings select them. These behaviors come from the [Why3find manual](https://github.com/xldenis/Why3-Find/blob/master/README.md) and the [Creusot guide](https://guide.creusot.rs/); the pinned adapter verifies exact flags and file locations.

GNATprove session files and proof manifests committed with the Solution are treated symmetrically as Solution proof state, while `--memcached-server=file:<dir>` and external memcached data are Proof Caches. Cold execution isolates the configured file cache and disables external cache access while preserving committed session or manifest files. The adapter records whether normal proving, forced analysis, or replay was selected; `--replay` is a Proof-Affecting Switch because GNATprove can ignore user limits and reuse the earlier prover choice. The [GNATprove switch reference](https://docs.adacore.com/spark2014-docs/html/ug/en/appendix/command_line_invocation.html) documents the file cache and replay controls, and [GNATprove team workflows](https://docs.adacore.com/spark2014-docs/html/ug/en/source/how_to_use_gnatprove_in_a_team.html) describes committed session and manifest proof state.

If a cache embedded in the commit cannot be shadowed or bypassed without changing source content, the controller refuses the run. Process telemetry and proof output are inspected after the Run to classify each root goal as computed, reused, or undetermined. Whether certificate/session hints are allowed in scored Cold Runs is independent from cache emptiness and is governed by approved configuration.

### Raw Artifact Archive

The archive is a content-addressed store:

```text
objects/sha256/ab/cd/<full-hash>
manifests/<run-id>.canonical.json
```

Files stream into a temporary object while SHA-256 and byte count are computed. The archive atomically links or conditionally creates the final object and never overwrites it. An `ArtifactManifest` lists logical kind, run-relative normalized path, media type, size, hash, producer process, goal/solver association where applicable, and expected/observed state. Source snapshots contain the tracked file tree and full commit hash but omit Git author and committer identity fields; the separately required committer timestamp is retained in the Run evidence. Configuration, driver, runtime-closure, and generated detail bundles use the same store.

The worker uploads all available objects before the Run Record transaction. Missing expected artifacts are manifest entries with a reason, not fabricated empty files. An object-store write failure is retained in the execution journal and produces `incomplete-artifacts` when a final record can safely be written. Integrity checks stream and rehash every referenced object.

#### Large normalized result objects

PostgreSQL stores the Run Record envelope, run-level summaries, provenance, exclusion flags, and content hashes. Per-root-goal, attempt-tree, Solver Attempt, and Solver Input detail is serialized into deterministic, schema-versioned Parquet objects in the content-addressed archive. The Run Record references each object by role, row count, schema version, byte size, and hash; those references are covered by the canonical payload hash. Reports scan them with Polars or PyArrow, with DuckDB as an optional query engine.

A medium run with 10,000 root goals, two attempts per goal, and detailed provenance can exceed 30,000 relational rows and roughly 20–100 MB before raw Solver Inputs. Keeping those immutable analytical rows in compressed columnar objects prevents oversized PostgreSQL rows and write amplification without weakening integrity or export traceability.

### Collectors and Normalizers

Collectors never infer version-specific meaning in core code. The adapter emits a `NormalizedRun` with raw values and provenance:

- root goals, flow/initialization checks, labels, locations, and attempt trees with split transformations and post-split leaves;
- attempts, original statuses, normalized Attempt Results, solver identity and runtime closure, declared/effective limits, calibration, time/resource values, and Solver Inputs;
- cache evidence;
- phase timing;
- line classes and origins;
- Escape Hatches and declarations;
- interactive transformations and scripts;
- effective settings and process parallelism.

Every normalized value carries one or more artifact references and a parser/rule version. Unknown labels become `uncategorized`; unknown statuses cause `collection-failed` rather than being guessed. Partial evidence remains stored.

Golden fixtures are captured from each pinned binary for successful proof, unproved goal, timeout, solver error, cache hit, split goal, flow failure, missing artifact, and malformed output. A capability matrix states which requirements the version can satisfy. A version without sufficient per-attempt or Solver Input evidence may run for exploratory Pilot work but cannot silently produce comparable headline metrics.

### Goal Identity and Matching

#### Root goals and attempt trees

The identity and common counting unit is the root verification condition emitted by the Front End and Why3 before any result-dependent proof transformation. Each root owns an attempt tree containing direct Solver Attempts, transformation nodes, and post-split subgoals.

```text
RootGoalKey = tool + source_path + source_span + frontend_label + category + enclosing_item + normalized_root_fingerprint
RootGoalId = UUIDv5(root-goal-namespace, canonical RootGoalKey)
AttemptNodeKey = RootGoalId + ordered_parent_path + transformation_name + deterministic_sibling_index
```

Paths are repository-relative and normalized. Adapter-native stable IDs are included when available. Sibling indices come from a stable sort over normalized subgoal fingerprints, not output order. A root Goal Outcome is `proved` exactly when its attempt tree establishes the root according to the versioned outcome map; otherwise the tree's terminal evidence determines unproved, error, or timeout. Per-attempt Solver Inputs and encoding metrics remain attached to the exact attempt-tree node that produced them.

Requirement 15.2 identity stability, Requirement 16.1 Goal counts, Goal Outcomes, and cross-run comparisons use root goals. The System also records pre-split root count, post-split leaf count, complete split-tree shape, transformation names, and whether the configured reporting stage is root or post-split. Open Question 38 controls that reporting-stage choice; the default is root goals. A report may show post-split counts as an additional metric but cannot substitute them silently for the root count.

For the same commit, platform image digest, Property Level, and recorded settings, a changed root-goal set triggers a determinism diagnostic and `collection-failed` until the adapter explains it. A different result-dependent split tree under the same root set is recorded as stability data, not a collection failure.

#### Matching changed source

Matching is versioned and conservative:

1. exact stable adapter root ID;
2. exact Task specification-clause anchor, enclosing item identity, category, and normalized root-VC fingerprint;
3. mutation source-map plus normalized root fingerprint for source-level Mutations;
4. diff line-map plus enclosing item/category/fingerprint for Change Requests;
5. a configured weighted match only when the best candidate is unique and exceeds the threshold by the configured margin.

Fingerprints parse the pre-transformation Why3/Coma task when available, alpha-normalize generated identifiers, normalize locations, and hash the logical structure. They do not erase operators, constants, quantifier shape, or hypotheses. Ambiguous and missing matches remain unmatched and are reported. Query-level mutations preserve identity by direct reference to the Base Run attempt-tree node. Cross-tool individual goal matching is disabled by default; reports compare aggregates unless Open Question 104 defines Neutral Specification clause anchors for both tools.

### Solver Sweep Executor and Attribution

Ordinary runs preserve the Tool's configured strategy and may short-circuit. Solver Sweeps are separate Cold Runs. Tool-native sweep execution is the default because a standalone Why3 pass may not reproduce transformations applied inside GNATprove or Creusot.

- **GNATprove:** the adapter runs one complete GNATprove invocation per Solver, with one `--prover`, identical explicit limits, isolated cold proof state, and `--debug-save-vcs`. It merges each invocation's results by root Goal ID into one logical `SolverSweep` Run. The [GNATprove switch reference](https://docs.adacore.com/spark2014-docs/html/ug/en/appendix/command_line_invocation.html) documents single-prover selection and preservation of intermediate prover files; the pinned-version fixture proves that each archived input is the file actually sent after `gnatwhy3` transformations.
- **Creusot:** the adapter runs one proving pass per Solver through the selected Controlled Strategy mode, with identical Coma input and limits, then merges by root Goal ID.
- **Direct execution:** an adapter may instead materialize each per-Solver input and call the Direct Solver Executor only when a capability fixture proves equivalence with the Tool-native path for root goals, driver options, limits, and results.

Each native invocation or proven direct process produces one `SolverAttempt` with the exact attempt-tree node, input hash, raw and normalized result, declared and effective limits, calibration hash, CPU/wall time, resource count, exit status, and stdout/stderr references. Inputs used for encoding metrics are exactly the inputs the Tool sent to the Solver, not regenerated approximations. At least one non-interrupted attempt is required for every applicable root-goal/Solver pair before Unique Solver Counts are available. A sweep never cancels one Solver because another proves the root.

Roots proved without a Solver are recorded with the adapter-reported means and omitted from the sweep matrix. A normal run never receives a Unique Solver Count. Repeated attempts remain separate; the configuration declares which attempt population enters a distribution under Open Question 44. The recommended sweep default is one Tool-native invocation per Solver and one non-interrupted result per applicable root-goal/Solver pair.

### Encoding Metrics

A language-specific parser selected by `SolverInputLanguage` computes assertions, quantified formulas, and declared symbols. SMT-LIB 2 uses a real S-expression parser, not regular expressions; comments and whitespace still count toward byte size. Other languages require a versioned parser plugin and counting rules. Parse failure preserves byte size and marks structural counts unavailable without excluding the Run.

Cross-tool pairing requires identical solver name, version, executable hash, input language, and counting-rule version. The report always displays each driver hash. A study may additionally require identical driver hashes under Open Question 8.

### Query and Source Mutation Engine

The mutation engine is deterministic from `(Base Run, mutation kind, seed, generator version, settings)`.

Before generating any query-level mutation, the System performs a **control replay**. It sends every unmodified archived Base Run Solver Input through the same Direct Solver Executor, driver invocation template, limits, environment, and Solver identity that will execute the mutants. The replay is stored as a `MutationRun` with kind `control`, a Base Run reference, and the normal per-attempt and environment evidence required by Requirements 39.4 and 40. It is excluded from configured Mutation counts and Stability Rate denominators, but its results appear beside query-mutation stability results.

Query-level stability is relative to the control replay rather than the Tool-native Base attempt. If a control input does not reproduce the Base attempt's proved result, that root-goal/Solver pair's query mutations are `not_comparable`; they do not enter a Stability Rate or per-goal fraction, and the report shows the Base and control outcomes. The design-level requirements question below asks whether this control kind and exclusion should become explicit acceptance criteria.

- **SMT-LIB assertion shuffle:** parse the script, identify dependency-safe assertion blocks in each check-sat scope, and apply a seeded permutation. Declarations and stateful commands retain legal order.
- **SMT-LIB symbol rename:** create a seeded bijection for eligible user symbols and rewrite parsed identifiers capture-safely. Reserved words, built-ins, quoted literals, and driver-owned protected names are excluded.
- **Solver reseed:** keep the query unchanged and pass the solver-specific seed option declared by the adapter.
- **Solver version change:** keep the query unchanged and execute the pinned alternative binary and matching declared invocation template.
- **Source identifier rename or declaration reorder:** delegate to the source-language adapter, which emits a source map and validates that the selected specification hash and Test Vector behavior remain unchanged.

Each text mutation is reparsed and checked for a changed content hash. A no-op is invalid. Query-level mutants run directly against the same Solver and base limits rather than being sent back through a Front End. This avoids regenerating a different query. A Mutation Run groups the attempts for one deterministic mutation across the applicable Base Run inputs; its Task Outcome is fully verified only when every corresponding required goal remains proved.

For non-SMT input languages, a mutation is not applicable until a semantics-preserving parser/rewriter plugin is registered. The engine never performs textual search-and-replace on solver input.

### Specification Extraction and Hashing

Specification extraction is an adapter-side, name-resolved operation inside the pinned tool image:

- the GNATprove adapter uses a pinned Libadalang build for parsing and name resolution, with selectors for contracts, logic/predicate functions, type invariants, flow contracts, and configured dependent declarations;
- the Creusot adapter uses compiler-resolved information from a pinned `rustc` driver or Creusot's own Front End output. A syntax-only Rust pipeline is allowed only for Pilot capability work, never for scored Runs;
- concrete attribute, macro, import, and construct names come entirely from the extraction-rule manifest and are verified against the pinned version.

Extraction fails closed over dependencies. If a selected specification element references a logic or predicate function, type, model/view implementation, constant, or other item outside the selected set, that item must be selected transitively or explicitly declared as a specification dependency by the extraction rules. An unresolved or undeclared dependency makes the Specification Hash missing and adds `invalid-specification` under Requirement 31.4. The adapter fixture covers name-resolution ambiguity, generated code, imports, macro expansion, and cross-file references.

The extractor returns elements with repository-relative path, qualified resolved identity, element kind, source span, canonical resolved token tree, and dependency edges. Canonicalization drops comments and layout, normalizes literal spelling only where semantics are unchanged, preserves token and clause order, and sorts the outer element set by stable identity. The hash is:

```text
SHA-256("specification-v1\0" || extraction_rule_id || rule_version || canonical_elements)
```

Including the rule identity prevents accidental comparison across different extraction boundaries. Reports still show the rule version separately. Changing content outside selected elements leaves the hash unchanged. A change to a selected element changes the hash when it survives the configured canonicalization; comments, layout, and any other explicitly normalized representation do not. The extractor also emits an element-level Merkle map so a failed Frozen Specification check can list additions, removals, and modifications.

Whether helper lemmas, formatting changes within selected constructs, or a new rule version require sign-off remains configurable pending Open Questions 62 and 64. The recommended default treats proof-only lemmas as proof annotations, ignores comments/layout, and requires a new sign-off when extraction rules change.

### Line Classification and Escape-Hatch Detection

The line classifier lexes the complete configured source-file set, identifies blank and comment-only lines, and projects adapter AST construct spans onto lines. Rules map construct kinds to `specification`, `flow contract`, `proof annotation`, `trusted escape hatch`, or `executable code`. Each nonblank, noncomment line receives exactly one class using the configured precedence. All matches are retained so ambiguous and defaulted lines can be reported.

The recommended precedence puts `trusted escape hatch` first, then `flow contract`, `specification`, `proof annotation`, and `executable code`, but this remains a versioned rule under Open Question 49. Generated, vendored, test-driver, and build files are explicitly included or excluded by path policy under Open Question 48.

Escape-Hatch detection runs before final line classification. Catalog entries use AST or configuration-file matchers and define:

- concrete syntax for the pinned version;
- construct extent and any code excluded elsewhere;
- kind and severity;
- files to inspect;
- declaration matching policy.

The current requirement's same-kind overlapping-range rule is the default declaration match. Exact matching can be selected if Open Question 59 changes it. The system can prove completeness only relative to the approved catalog. A new pinned tool version remains ineligible until its catalog has been reviewed for assume-like mechanisms. Creusot names such as trusted/external-specification constructs are manifest data, not core constants.

A second adapter pass cross-checks catalog detections against Tool-reported assumptions and justifications. Every approved catalog reserves the sentinel kind `uncataloged` for this cross-check; it has no source-syntax matcher. GNATprove's current summary includes a `Justified` column for direct justifications, as shown in the official [GNATprove output guide](https://docs.adacore.com/spark2014-docs/html/ug/en/source/how_to_view_gnatprove_output.html); the pinned fixture must establish whether per-check locations and kinds can be recovered. The Creusot adapter similarly consumes any pinned-version trusted-item report or Front End marker, with availability proven by fixture. A Tool-reported justification or trusted item that maps to no syntax-based catalog detection is recorded as an undeclared Escape Hatch with kind `uncataloged`, location and raw evidence, and triggers `undeclared-escape-hatch`. If the Tool reports only an aggregate count that cannot be mapped, detection is incomplete and follows Requirement 21.8. This conservative rule is tied to Open Question 58 on unlisted mechanisms.

Copied-versus-participant attribution compares extracted element canonical forms with the associated Frozen Specification and maps equal elements back to source spans. All other lines are participant-written.

### Sign-off and Frozen Specification Service

**Responsibilities:** validate and store Sign-Offs, derive status, freeze approved specifications, and associate Runs. **Inputs:** Task version, Neutral Specification, Tool commits, extraction-rule references, reviewer entries. **Outputs:** `SignOff`, `FrozenSpecification`, hash-verification diagnostics, and Run association evidence. **Key rules:** it recomputes every submitted hash from the named immutable commit; rejected beats incomplete, and incomplete beats complete approving exactly as Requirement 30.4 states. A complete approving Sign-Off freezes both Tool hashes. Run association chooses the newest previously written equal hash and never changes earlier Runs. A different Tool or extraction-rule version requires the configured Open Question 64 policy; the default requires a new Sign-Off and never silently reuses an approval. **Requirements:** 30–31.

### Participant, Assignment, and Pilot Services

**Responsibilities:** validate anonymized metadata, append assignments, check counterbalancing, detect order deviations, and determine Pilot membership. **Inputs:** Participant Metadata, Assignment Records and Corrections, invocation stream, approved study configuration. **Outputs:** immutable records listed by Requirement 13.1, unequal-training/unassigned/Pilot flags, counterbalancing diagnostics, and `OrderDeviation` records. **Key rules:** metadata rejects unknown fields before values are logged; assignment positions are unique and consecutive; checks use the effective corrected record at the decision time; and Pilot membership comes only from the Run's recorded configuration version. **Requirements:** 36–38.

#### Git anonymity boundary

Solution repositories accept only server-verified pseudonymous author and committer identities mapped to Participant IDs. A server-side receive check rejects personal names or email addresses and identities not assigned to the repository. Run archives contain source trees and full commit hashes, but omit author/committer identity fields. The System still reads and records the commit's committer timestamp where Requirement 24.4 needs it; the timestamp is data, not an identity.

### Effort Proxy Derivation

**Responsibilities:** derive milestones and effort measures from participant Runs. **Inputs:** Verifier Invocation stream, task-start events, effective Frozen Specification associations, commit timestamps, and effort-clock configuration. **Outputs:** `DerivedMetricRecord` values or `not reached` views. **Key rules:** the milestone is the first fully verified, Headline-Eligible invocation for the full Requirement 24.3 dimension key. The start event and break-counting rule are configurable. The default clock ends at the Milestone Run commit's committer timestamp, as Requirement 24.4 requires; Open Question 79 may later change that endpoint. Invalid timestamp order makes elapsed time missing without discarding counts. **Requirements:** 24.

### Expressibility and Coverage Matrix Service

**Responsibilities:** validate judgments, choose the latest effective judgment, build Track 7 coverage, and select Full Metric Comparison Tasks. **Inputs:** judgments and Corrections, Task and configuration versions. **Outputs:** latest-judgment view, Coverage Matrix, explicit exclusion reasons. **Key rules:** highest Results Store write sequence wins after Corrections; `not expressible` stays distinct from Tool failure; Full Metric Comparison requires both current cells to be `expressible`; version mismatches remain visible. **Requirements:** 25 and 29.

### Track 2–4 Metric Derivation

**Responsibilities:** derive Track-specific values without changing raw Run data. **Inputs:** normalized root goals, line classifications, Frozen Specification origin, rules and AoRTE sets. **Outputs:** versioned Derived Metric Records and report-ready partitions. **Key rules:** Track 2 applies one Borrow Attribution result to every root goal and annotation line and reports unattributed items. Track 3 derives separate rows and aggregates per Property Level and Integer Semantics. Track 4 computes Annotation Density from the three required annotation classes and computes proved fractions from the configured AoRTE Goal Set; zero denominators are unavailable, not zero. **Requirements:** 26–28.

### Change-request Coordinator and Maintenance Metrics

**Responsibilities:** validate ordered Change Request definitions, coordinate per-Tool applications, select pre/post/repaired commits, derive goal and diff deltas, and close the repair clock. **Inputs:** immutable Change Request records, effective Runs, Git ancestry and diffs, goal-matching rules, Test Vectors, and repair configuration. **Outputs:** Change Request definitions plus Derived Metric Records for applications and maintenance metrics. No new unlisted Results Store record type is introduced.

The coordinator takes the previous repaired commit as the next pre-change commit, verifies the post-change descendant and applicable Test Vectors, schedules a Cold Run, matches root goals, and classifies pre/post and repair diffs under the rule version in force. The repair endpoint is the first qualifying fully verified, Headline-Eligible Run before the configured deadline. At expiry it records unrepaired status and the latest available unresolved evidence. Stop/continue behavior remains approved configuration under Open Question 89; the default stops both Tool series. **Requirements:** 41–42 and 13.1.

### Gate Engine and Headline Eligibility

A Gate is a deterministic function of an effective Run Record, immutable referenced records, configuration, and artifacts. It returns zero or more `ExclusionFlag` values. A flag contains the closed reason code, Gate name, exact acceptance criterion, structured evidence, and record/artifact references.

Post-run Gates run after normalization in a fixed dependency graph. A Gate that cannot complete emits `gate-incomplete` unless a requirement assigns a more specific flag. Flags known at finalization are embedded in the Run Record. Later protocol changes, such as corrected training metadata, append a Correction Record that adds or removes an allowed flag with authorization and reason. Reports derive `HeadlineEligible` from the effective corrected view at a stated UTC time.

The closed reason-code enum is schema-constrained. Unknown values cannot be stored, including through corrections.

### Append-only Results Store

PostgreSQL exposes one security-definer procedure, `append_record`, and read-only views. Immutable tables deny update, delete, and truncate to application roles. The procedure has a fixed `search_path` containing only trusted schemas followed by `pg_temp`, and PUBLIC execute privilege is revoked, following the official [PostgreSQL guidance for security-definer functions](https://www.postgresql.org/docs/current/sql-createfunction.html).

The application, not PostgreSQL JSON machinery, validates the payload schema, produces canonical UTF-8 payload bytes, and computes:

```text
payload_hash = SHA-256("record-payload-v1\0" || canonical_payload_bytes)
```

The canonical encoder uses the same large-integer and decimal-string rules as the configuration lock. The append procedure stores those bytes verbatim in `bytea` or validated UTF-8 `text`; it may also store a derived `jsonb` copy for indexed queries, but that copy is not hashed and cannot replace the canonical bytes.

A singleton counter row is locked in the append transaction. The procedure computes the next gapless committed sequence, assigns the server UTC timestamp and UUIDv7 record ID, verifies the supplied payload hash against the stored bytes with a database digest function, inserts the row, and advances the counter. PostgreSQL 18 or later uses built-in `uuidv7()`; earlier supported servers receive an application-generated UUIDv7. A separate immutable idempotency index enforces unique `(record_type, idempotency_key)` and points to the record ID; the idempotency key is not a field of the scientific record envelope.

The envelope content hash covers a fixed binary encoding, not SQL-generated JSON:

```text
envelope_hash = SHA-256(
  "record-envelope-v1\0" ||
  length_prefixed(record_id_bytes) ||
  length_prefixed(record_type_utf8) ||
  length_prefixed(schema_version_utf8) ||
  uint64_be(write_sequence) ||
  int64_be(write_timestamp_utc_epoch_milliseconds) ||
  payload_hash_bytes
)
```

The stored envelope is:

```text
RecordEnvelope<T> {
  record_id,
  record_type,
  schema_version,
  write_sequence,
  write_timestamp_utc,
  canonical_payload_bytes,
  payload_hash,
  content_hash: envelope_hash
}
```

The application validates the returned canonical bytes, payload hash, and envelope hash after insertion. Integrity checks recompute both hash layers and verify that any query `jsonb` copy decodes to the same effective payload. Periodic checkpoint records contain the highest sequence and envelope hash, and may be signed and published so deletion of trailing records can be detected. This is the recommended answer to Open Question 34, not a substitute for database backups.

#### Corrections

A Correction Record references one original record and contains field-level JSON Pointers, original value hashes, replacement values, reason, corrector, and authorization. It cannot target envelope-assigned fields or Experimental Condition. Effective views fold Corrections in ascending write sequence; the highest sequence wins per field. A correction to a Correction Record is disabled by default. A new Correction should target the original record and supersede the field. Every display, export, and derivation carries the original values and complete applied correction chain.

#### Integrity checks

An integrity job verifies schemas, canonical hashes, sequence continuity, record references, correction targets, derived-metric provenance, artifact manifests, and artifact bytes. It compares the highest sequence with published checkpoints. It appends an integrity result as an audit/derived record rather than altering damaged records.

### Metric Derivation

Metric functions are pure over immutable effective records and a configuration lock. Each output includes source record IDs, applied Correction IDs, configuration ID/hash, function name/version, selection predicate, unit of observation, and unavailable-value counts. Recalculation appends a new Derived Metric Record.

`TaskOutcomeClassifier` applies this order:

1. `tool-error`, `run-timeout`, or `collection-failed` means no Task Outcome;
2. zero root goals adds `collection-failed` and means no Task Outcome;
3. every root goal's attempt tree proves its root and all applicable SPARK flow/initialization checks passed means fully verified;
4. otherwise, at least one root goal is not proved or one applicable check fails means partially verified.

Unavailable is represented by a tagged value with a reason, distinct from zero and not applicable.

Stability and performance statistics use one configured quantile method and sample coefficient-of-variation definition by default. A zero denominator yields unavailable. No NaN or infinity enters a stored metric.

### Reporting, Export, and the Never-pool Rule

The aggregation API requires a `ConditionSlice` constructed with one explicit Experimental Condition. Its constructor queries the selected Run IDs, accepts an empty selection when the caller supplied the condition explicitly, and rejects a nonempty selection containing more than one distinct condition. This lets a Tool side render count `0` as Requirement 46.11 requires without creating an unscoped slice. Grouping keys retain condition, Property Level, Track, Arm, environment combination, and any configured unit-of-observation key. Report templates cannot call a lower-level unscoped aggregation function.

A cross-condition report, if enabled under Open Question 15, contains separate `ConditionSlice` panels and may compare already-derived summaries side by side. It cannot pool source observations.

Reports apply Corrections and select the latest eligible Derived Metric according to the declared selection policy. Numeric metrics include count, min, Q1, median, Q3, max, mean, unit, omitted count, and a shared-axis plot. Categorical metrics include counts and percentages. Environment heterogeneity triggers the required split before statistics are computed.

Timing and performance report builders additionally require one `WorkerComparability` value and worker architecture per source partition. They project stored observations from non-comparable workers to an unavailable/not-comparable headline input without altering the Run or adding an Exclusion Flag. Every affected table reports omitted counts by comparability and architecture. Cross-Tool timing comparisons invoke the same-worker-or-approved-equivalent predicate and otherwise show `not_comparable` with each differing worker field.

Exports first materialize a consistent PostgreSQL snapshot, validate every record against the requested Export Schema, write CSV and JSON to temporary objects, re-import both, verify content hashes and cross-format field equality, then atomically publish both. Any failure publishes neither. Nested CSV values use schema-declared canonical JSON cells rather than ad hoc delimiters.

### Performance Measurement

The performance coordinator reserves one Hardware ID and configured cpuset per Task-version measurement series, builds each variant with explicit compiler/image settings, validates the Unverified Baseline against Test Vectors, runs warm-ups, then N measured repetitions. Each repetition executes the complete Workload, validates every output, and records wall-clock duration from the configured timing scope. Other activity on the host is measured through the worker registry, cgroup telemetry, and process telemetry.

A Solution commit qualifies through a fully verified, Headline-Eligible Run under an approved Experimental Condition and Property Level. The default is the Controlled Condition and functional correctness when the Task declares it, otherwise AoRTE. This is configuration under Open Question 95. Each `PerformanceRecord` references the qualifying Run and records its Experimental Condition and Property Level. Requirement 46.8 places the performance row only in the report section for that condition; no performance value crosses condition sections.

The recommended default blocks measurements when the baseline fails Test Vectors and runs with exclusive host reservation. Baseline language, overflow-check parity, N, warm-ups, timeout, noise threshold, measured commit selection, timing scope, cpuset, and qualifying condition/property remain approved configuration choices under Open Questions 92–100.

### Reproduction Planner

`reproduce(run_record_id)` performs these steps:

1. load the original record and apply its Correction chain;
2. resolve exact archived Task, source commit snapshot, platform image-manifest and optional index digests, Tool/Why3/Why3find/compiler versions, solver executable and runtime-closure hashes, drivers, settings, condition, Property Level, sweep flag, adapter, configuration lock, and required worker capabilities from the record;
3. verify every object's hash and availability without consulting current defaults;
4. for Mutation Runs, regenerate each mutant with the recorded generator/seed and compare every hash before execution;
5. evaluate every authorized worker against the recorded Linux architecture, image platform/digest, Solver, resource-control, protocol, and capability requirements; on macOS, provision an approved local provider only when policy permits;
6. create a Cold Run plan with the original settings, assign and persist a new `WorkerExecutionId`, and perform record-based pre-start checks;
7. execute on the selected Linux worker and append a new Run Record with `reproduction`, original-record reference, requester, applied Correction IDs, worker differences, and comparison results;
8. compare outcome, root Goal Outcomes, one-sided root goals, split-tree variation, wall time, and Solver CPU time; mark timing not comparable for a Worker Comparability or pairing mismatch or original cache availability.

The reproduction command is one CLI command on supported macOS and Linux Controller Hosts. It exits nonzero for refusal or mismatched outcomes but still stores the required record. If no worker qualifies, it starts no process and lists each evaluated worker and every missing capability.

### Requirement-to-component traceability

| Requirements | Primary design components |
|---|---|
| 1–3 | Corpus Registry, Task validator, Test Vector runner |
| 4–9 | Configuration Registry, Never-pool API, Controlled Strategy Executor, Solver Identity Service, Pre-start Checks, OCI Engine |
| 10–14 | Orchestrator, Cache Controller, Test runner, Results Store, Artifact Archive |
| 15–19 | Tool adapters, goal/attempt normalizers, sweep executor, encoding parser, process telemetry |
| 20–23 | Source analyzers, process tracer, line classifier, proof-state controller, environment collector |
| 24 | Effort Proxy Derivation |
| 25, 29 | Expressibility and Coverage Matrix Service |
| 26–28 | Track 2–4 Metric Derivation |
| 30–31 | Sign-off and Frozen Specification Service, specification extractor |
| 32–35 | Gate Engine, Test Vector service, Escape-Hatch detector, eligibility views |
| 36–38 | Participant, Assignment, and Pilot Services |
| 39–40 | Mutation Engine, control replay, goal matcher, stability derivation |
| 41–42 | Change-request Coordinator and Maintenance Metrics, goal matcher, diff classifier |
| 43–44 | Performance coordinator and statistics derivation |
| 45–47 | Snapshot exporter, Report Builder, ConditionSlice and goal-level report builder |
| 48 | Reproduction Planner, archive resolver, record-based pre-start checks |
| 49 | macOS Controller, Controller Diagnostic Service, Path Portability Service |
| 50 | Worker Protocol, Worker Client/Service, secure dispatch and Evidence Manifest verification |
| 51 | Local Worker Provider, Podman machine adapter, local-worker preflight probes |
| 52 | Worker Comparability classifier, metric eligibility projection, partitioned reports |
| 53 | Service Endpoint interface, object transport verification, operations reconciliation journal |
| 54 | Reproduction Worker Selector, local provisioning, worker-difference comparison |

## Data Models

### Common value types

All models are versioned and reject unknown fields.

```text
Hash = { algorithm: "sha256", hex: 64 lowercase hex chars }
UtcInstant = RFC 3339 UTC with millisecond precision
Unavailable<T> = { state: "value", value: T }
               | { state: "unavailable", reason_code, detail }
               | { state: "not_applicable", reason_code, detail }
SourceLocation = { repo_path, line, column: value|missing, end_line?, end_column? }
EvidenceRef = { record_id? , artifact_hash?, artifact_path?, json_pointer? }
VersionedRuleRef = { id, version, content_hash }
```

Enums are closed. Durations are integer milliseconds. CPU and wall clocks are tagged. IDs are opaque UUIDs; domain identifiers such as Task ID and Test Vector ID remain user-readable strings.

### Controller, worker, and endpoint models

```text
ControllerHostObservation {
  operating_system, macos_release, architecture,
  supported_pair, dependency_checks[], endpoint_checks[], worker_checks[]
}

ServiceEndpointDescriptor {
  endpoint_id, service_type, location_kind, transport,
  endpoint_identity, authenticated_peer_identity, credential_reference?
}

WorkerDescriptor {
  worker_identity, authorized_identity, endpoint, protocol_versions[],
  linux_kernel, architecture, virtualization_mode, emulation_mode,
  provider?, provider_version?, cpu_count, memory_bytes,
  shared_filesystem_mode, supported_image_platforms[], capabilities[]
}

WorkerComparability = native-linux-comparable
                    | approved-virtualized-comparable
                    | virtualized-not-comparable
                    | emulated-not-comparable
                    | unknown
```

`PathPortabilityRules` contains rule ID/version, Unicode normalization form, case-folding algorithm/version, POSIX segment constraints, Linux-incompatible-name rules, and executable-designation encoding. `PortableSnapshotManifest` stores original relative path, comparison key, byte hash, size, and executable designation for each file.

`WorkerTrustPolicy` contains approved protocol versions, authorized worker and Controller identities, CA/issuer and certificate-rotation references, revocation behavior, evidence-signature or rooted-hash mode, and request-replay policy. Secret values are structurally forbidden.

`WorkerProtocolEnvelope<T>` contains schema version, authenticated sender/receiver identities, `WorkerExecutionId`, Execution Plan hash, request sequence or nonce, UTC timestamp, and typed payload. `EvidenceManifest` contains schema version, worker identity, `WorkerExecutionId`, Execution Plan hash, terminal status, output object hashes, and signature metadata or rooted content hash. `WorkerDispatchState` in the mutable operations schema contains plan hash, state, lease, heartbeat sequence/time, cancellation state, and terminal-evidence digest.

`LocalWorkerProviderObservation` extends `WorkerDescriptor` with Controller macOS pair, provider name/version, guest kernel/architecture, allocated CPU/memory, shared-filesystem mode, and timestamped preflight results. No provider credentials enter this model.

### Corpus models

#### `TaskVersion`

Contains Task ID, version identifier, Track, all three specifications, both Tool Specifications' source/bundle references, Integer Semantics, Property Levels, Termination Scope, Interactive Proof and Escape Hatch policies, settings references by Tool/Condition, Test Vectors, Workload, Unverified Baseline, seed source, port direction, Track 2/7 feature tags, Track 7 concurrency properties, registration configuration reference, schema version, and semantic content hash. Test Vector inputs and expected values are typed JSON or content-addressed binary fixtures; exactly one expected output/error is present.

#### `ExperimentConfigurationVersion`

Contains explicit version, source YAML hash, canonical lock-document hash, schema version, approval states, every expanded policy described under the Configuration Registry, and registration timestamp. A subordinate reference is by ID, version, and hash, never a floating name.

#### `AdapterManifest`

Contains Tool/version match, adapter package hash, command/probe templates, capabilities, artifact definitions, normal statuses, option sources, cache and proof-state locations, controlled/out-of-the-box strategy modes, calibration rules, parser/rule references, source-file scope, and fixture-suite hash.

#### `ResolvedSolver` and `ControlledStrategyMode`

`ResolvedSolver` contains name, reported version, resolved executable path/hash, runtime-closure entries/hash, platform image-manifest digest, driver bundle, version-probe evidence, and actual-launch evidence. `ControlledStrategyMode` contains Tool/adapter version, mode kind, exact settings template, transformation/splitting policy, limit and calibration semantics, staged command plans, capability-fixture hash, and approval status.

### Protocol and review records

| Record | Required payload |
|---|---|
| `ParticipantMetadata` | anonymized Participant ID, Arm, per-language/tool experience values, both training-hour values, optional expert developer field, experience-scale rule reference |
| `AssignmentRecord` | Participant ID, ordered unique Task ID/Tool pairs, consecutive positions, assignment UTC time, randomization seed or explicit none, Counterbalancing Design/configuration reference |
| `TaskStartEvent` | Participant ID, Task ID/version if policy requires it, Tool, UTC start, source of event |
| `OrderDeviation` | Participant ID, Task ID, Tool, assigned and actual position, triggering invocation, UTC time |
| `SignOff` | Task ID/version, Neutral Specification hash, both Specification Hashes and commits, extraction-rule references, reviewer entries, UTC date, notes, derived status |
| `ExpressibilityJudgment` | Task/Tool/version, value, unexpressed constructs/properties, covered parts for partial value, rationale category/text, reviewer/community/date, configuration reference |
| `ChangeRequestRecord` | ID/version/series/position, source Task version, description, Neutral Specification change or unchanged marker, post-change Test Vectors, immutable pre/post/repaired commit links per Tool as separate append events or nested finalized fields |
| `SpecificationReviewAlert` | Task/version, Tool, Property Level, Run ID, failing Test Vector IDs, status only through Corrections or a separate resolution record |

A Change Request definition is immutable. Operational progress and application state are represented by `DerivedMetricRecord` payloads with a versioned `change_request_application` metric namespace, so a partially completed series never requires updating the definition and no unlisted Results Store record type is introduced.

### Run request and plan models

`RunRequest` contains request ID, requested Task version, Tool, commit, condition, Property Level, requester, run kind, Cold Run flag, optional Base Run/Mutation/Reproduction references, and no ad hoc proof setting fields.

`AssignedSettings` contains the complete solver list and executable/runtime-closure identities, per-goal limits and scope, controlled or out-of-the-box strategy mode, proof level/strategy, goal splitting, parallelism, calibration policy/hash, proof-state mode, every Proof-Affecting Switch, source of each value, and settings hash.

`ExecutionPlan` contains request and configuration references; `WorkerExecutionId`; assigned worker identity; adapter, platform image-manifest, optional image-index, source, solver-closure and driver hashes; exact staged argv/environment/mounts; cache and proof-state plan; process and run limits; tracer and cgroup policy; cpuset; test plan; expected artifact list; host reservation; generated configuration files and hashes; and a plan hash over canonical wire bytes. Local and remote dispatch transmit those exact bytes.

### `RunRecord`

The payload is intentionally nested but exported by a versioned schema:

```text
RunRecord {
  execution_id, request, run_kind,
  task: { id, version, content_hash, track },
  tool, property_level, requester, participant_id?, arm?,
  experimental_condition, pilot_status, solver_sweep,
  solution: { full_commit_hash, source_snapshot_hash, specification_hash,
              extraction_rules, frozen_specification?, sign_off? },
  configuration: { version, content_hash },
  controller_host?: ControllerHostObservation,
  worker: { worker_execution_id, authenticated_identity, assigned_identity,
            endpoint_identity, architecture, provider?, provider_version?,
            virtualization_mode, emulation_mode, comparability,
            undetermined_comparability_facts[], evidence_manifest_hash },
  execution_plan_hash, run_level_budget_ms,
  run_status, task_outcome?, exit_status?, signal?, interruption_reason?,
  timestamps: { verification_start, process_end, record_finalized },
  environment: EnvironmentRecord,
  solver_identity_checks[], pre_start_checks[],
  proof_cache: ProofCacheRecord,
  normalized_detail_objects: { goals_ref, attempt_trees_ref, flow_checks_ref,
                               solver_attempts_ref, solver_inputs_ref },
  goal_counts, category_counts, split_counts, split_tree_summary,
  timings: TimingRecord,
  test_vector_results[], test_build_environment,
  line_metrics, escape_hatches, interactive_proof,
  borrow_reasoning_metrics?, track_metrics?,
  effective_settings_evidence, effective_parallelism,
  concurrent_activity,
  artifact_manifest_ref, missing_artifacts[],
  mutation?, maintenance_context?, reproduction_comparison?,
  exclusion_flags[], eligibility_snapshot_at_finalization
}
```

`eligibility_snapshot_at_finalization` is an informational snapshot for audit and recovery. It is never authoritative. Every display, export, report, qualification check, and metric derives current `HeadlineEligible` from the immutable Run Record plus every applicable Correction available at the stated determination time, as Requirement 35.6 requires.

`EnvironmentRecord` distinguishes value, unavailable, and not applicable for Tool, Why3, Why3find, compilers, Solvers, platform image-manifest digest, optional multi-architecture index digest, Controller Host macOS release/architecture when applicable, authenticated worker identity, worker Linux kernel/architecture, provider and provider version, shared-filesystem mode, virtualization, emulation, Worker Comparability and undetermined facts, Hardware ID/attributes, assigned settings, effective strategy/calibration, commit, system, corpus, and configuration versions. Hardware attributes include architecture, virtualization, frequency governor, turbo/boost, SMT, and effective cpuset when configured.

`GoalRecord` represents one pre-transformation root goal and contains Root Goal ID, native ID, source location, enclosing item, label, category/mapping, Goal Outcome, cache origin, proof means, normalized root fingerprint, split-tree reference/summary, and evidence. Attempt-tree nodes contain parent/path, transformation, deterministic sibling index, post-split subgoal fingerprint, outcome, and Solver Attempt references.

`SolverAttempt` contains attempt ID, Root Goal ID, attempt-tree node ID, Solver executable and runtime-closure identity, driver, sequence, exact input reference, raw result, normalized Attempt Result, process result, declared limit/measure/scope, effective limit, calibration-data hash, time/resource values, proving flag, and evidence.

`TimingValue` contains value/unavailable state, milliseconds, resolution, source, clock type, and covered phases. `TimingRecord` contains Front End, Why3 generation, total Solver CPU, limited/interrupted Solver CPU, total CPU, wall clock, and every per-attempt value.

### `RefusedRunRecord`

Contains the full request as received, refusal UTC time, configuration version/hash, every failed Check Result, every not-evaluated check and dependency, no valid condition marker where applicable, and confirmation that no verification process started. The immutable idempotency index uses its request ID.

### `PerformanceRecord`

Contains Task version, variant, Solution commit or baseline source hash, qualifying Run ID with its Experimental Condition and Property Level, platform image-manifest digest, compiler/build settings, Controller Host observation when applicable, Worker Execution ID and authenticated worker identity, worker architecture/virtualization/emulation/Worker Comparability, provider details when local, Hardware ID/attributes and cpuset, N, warm-ups, per-repetition limit, workload version, every warm-up and measured repetition with per-input output checks, concurrent activity, status, and all refusal/invalid reasons. Statistics and baseline ratios are separate Derived Metric Records. Non-comparable repetitions remain stored but do not enter headline performance statistics.

### Evidence and classification models

- `ArtifactManifest`: Run ID, archive format version, entries, missing entries, source snapshot, generated configuration bundles, and manifest hash.
- `LineClassification`: per-file and per-line class/matches/origin, class totals, ambiguity/default totals, blank/comment totals, rules reference.
- `EscapeHatchInventory`: catalog reference, per-kind zero-inclusive counts, each location/extent/origin, declaration match, defects and unmatched declarations.
- `InteractiveProofInventory`: rules reference, label, per-goal transformations, unclassified transformations, proof-script paths and line counts.
- `ProofCacheRecord`: declared locations, start-state inspection, run state, per-goal origin, isolation actions, and evidence.
- `GoalMatchSet`: base/candidate Runs, matching-rule reference, pairs with method/score, unmatched sides, and ambiguity reasons.

### `DerivedMetricRecord`

Contains metric name/version, dimensions, value or distribution, unit, denominator and unavailable counts, source record IDs, applied Correction IDs, configuration/version/hash, selection predicate, generated UTC time, and artifact evidence where needed. Effort Proxies, stability rates, goal-time spreads, performance statistics/ratios, report-ready distributions, integrity results, and Change Request metrics use this envelope.

### `CorrectionRecord`

Contains target original record ID/type, ordered field corrections, expected original-value hash for conflict detection, new values, reason, corrector identity/type, authorization evidence, and any Exclusion Flags added or removed. Validation forbids absent targets, nonexistent fields, envelope fields, Experimental Condition, unknown exclusion reasons, missing reason/identity, and stale original-value hashes unless an explicit superseding correction references the current effective hash.

### Audit records

Rejected mutation/deletion requests and rejected correction attempts are append-only audit records with requester, target, requested operation, UTC time, and safe error detail. They contain field names but do not copy rejected personal values. They are included in integrity checks and administrative exports; whether they join the formal Results Store record list is an approval under Open Question 34.

## Open Question Dependencies

The design does not close the requirements document's Open Questions. The following defaults are recommended because they are conservative and configuration-driven:

| Open Questions | Design dependency and recommended default |
|---|---|
| 1–6 | Permit an explicit absent Tool Specification only after the expressibility/sign-off model is amended; experimenter-supplied Task versions; `not ported`; Task-wide feature tags plus optional per-Tool mapping; concurrency properties are named Neutral Specification clauses; concurrent Test Vectors use deterministic safety or bounded-schedule oracles. |
| 7–12, 16, 18–22 | Shared solver list, exact limits, strategy modes, and defaults are approved configuration. Controlled execution requires a capability-proven adapter mode, one Solver at a time, explicit per-call limits, and recorded effective limits/calibration. Forbid unclosed launcher/runtime identities and refuse undetermined pre-start values. |
| 8, 38, 43–45 | Record driver differences; default comparison does not require equal driver hashes. Root goals are the identity and common counting unit, with pre/post-split and attempt-tree data retained. Use separate Tool-native Sweeps with one complete attempt per root goal/Solver. Structural encoding counts require a registered language parser. |
| 13–15 | Hardware Class includes architecture, exact CPU model/core/SMT/memory/kernel/container-runtime/virtualization/governor/boost fields; timed work gets exclusive Linux hosts and may require a fixed cpuset. Cross-condition views use separate panels only. |
| 17, 23–24 | Study phase pins one configuration version. Environment records release plus full commit; list verification and test compiler versions separately. |
| 25–30 | Adapter fixtures define normal exits. Tool errors/timeouts have no Task Outcome and are excluded if a Gate cannot complete. Verification-only run budget. Cold proof cache for scored timing and final repair qualification; committed proof certificates/sessions are separate proof state. Reproduction tolerances are separate absolute-plus-relative values from the original configuration. |
| 31–35 | Corrections may change manually entered/derived fields and allowed flags, not measured raw evidence; public release applies a separate de-identification export policy. Latest compatible Derived Metric wins. Audit logs and signed sequence checkpoints join integrity checks. Metric values retain artifact provenance. |
| 36–47 | Versioned outcome map determines mixed attempts. Justified checks are not `proved`; allowed Escape Hatches can still yield fully verified only if the approved outcome map says so. Root-goal matching is conservative; split-tree variation is reported separately. Verification timing uses at least three Cold Runs per measured commit and reports distributions. |
| 48–55 | Include only declared solution source roots; put trusted escape hatch first; borrow rules combine syntax, labels, and reviewed tags; Track 3 uses separate Runs; Track 4 uses the three annotation classes and only flags out-of-range size; AoRTE mappings distinguish runtime-check preconditions where adapters support it. |
| 56–71 | Headline tables remain fully automatic. Unknown transformations are interactive and unclassified. Escape-Hatch declarations use overlap matching. Frozen-spec escape hatches must be declared and allowed. New extraction rules require sign-off. Expressibility judgments require the judged Tool community plus conflict review. Alerts and Gate-incomplete records remain visible. |
| 72–80 | Participant counts, Pilot membership, counterbalancing, tolerance, required metadata, and effort clocks are approved configuration. Default effort clock starts at the configured system-observed Task Start and ends at the Milestone commit's committer timestamp, as Requirement 24.4 states; Open Question 79 may change that endpoint. Refused requests do not count. Pilot reports ignore only the `pilot` flag when selecting otherwise eligible Runs. |
| 81–86 | Mutation counts and alternatives are approved configuration; each seed mutation changes one Solver at a time; query mutants execute directly after a mandatory unmutated control replay; source mutants are archived trees rather than Git commits; excluded/noncomparable mutants do not enter rates; report raw rates before adding stability categories. |
| 87–91 | Source tracks, patch authorship, repair budget, stop-after-unrepaired policy, Task version transitions, sign-off timing, and per-condition series are explicit. Default stops both Tool series after either side is unrepaired. |
| 92–100 | Baseline language is per Task; Workload is separate from Test Vectors; time computation only; measure the first fully verified automatic commit under the configured qualifying condition/property, defaulting to Controlled functional correctness or AoRTE when functional correctness is absent; exclusive host and optional fixed cpuset; noisy data is flagged, not discarded; pair baseline by measurement-series ID; include platform image-manifest digest and qualifying condition. |
| 101–106 | One quartile/CV policy; headline unit defaults to first eligible fully verified Run per Participant/Task/Tool/condition/property; split mixed configuration versions; no cross-Tool individual goal pairing without Neutral Specification anchors; exports include normalized nested records; concurrency profiles are pinned Task configuration. |
| 107–112 | Keep the minimum macOS support matrix, local-worker providers/versions, exact virtualized Hardware Class timing approval, worker authentication/trust mode, native arm64 versus emulated amd64 image coverage, and default Results Store/archive arrangement as separate `Approvable` configuration values. No provider, platform pair, timing approval, trust mechanism, image fallback, or PostgreSQL placement is inferred. Study operations refuse dependencies on proposed values; Pilot capability work may exercise proposed values with the Pilot flag. |

Any change to one of these decisions creates a new Experiment Configuration version and new derived metrics; it never rewrites existing Runs.

### Design-level questions to add to the requirements

**Scored proof-certificate mode.** Must a scored Creusot Cold Run use Why3find's default `-u` mode with committed `proof.json` hints, or `-f` reconstruction without hints? Must scored GNATprove Runs similarly ignore committed session/manifest hints, or may they use normal proof state while excluding only external caches? Requirements 11, 17, 19, 22, 39, and 48 depend on this distinction between Solution proof state and Proof Cache.

**Query-mutation control replay.** Must every Base Run used for query-level Mutations first replay its unmodified Solver Inputs through the direct executor, with the replay stored as a control Mutation Run that is reported but excluded from configured Mutation counts? When the control does not reproduce a proved Base attempt, must affected query mutations be excluded as not comparable? Requirements 39.4, 39.7, 39.10, and 40.1–40.7 depend on this.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Redundancy review

The acceptance-criteria prework identified pure invariants separately from examples, external integrations, smoke checks, and edge cases. The properties below consolidate overlapping invariants: one Task-registration property covers field, Track, and Test Vector validation; one outcome property covers fully verified, partially verified, and absent outcomes; one artifact property covers manifest set equality, hashes, and missing entries; and one report-partition property covers the repeated condition, Property Level, Arm, and environment separation rules. Formula properties retain zero-denominator behavior rather than duplicating it as separate properties. Control-replay comparability remains separate from mutation determinism and denominator arithmetic because neither implies that a direct replay reproduces a Tool-native attempt. External Tool behavior, process control, compiler behavior, and OCI isolation stay in integration tests.

### Property 1: Task registration is atomic and complete

For all submitted Task definitions and current configuration registries, registration succeeds if and only if every required common, Track-specific, Test Vector, vocabulary, and settings-reference constraint holds; on failure no Task version is stored and the diagnostics contain every independently detectable violation.

**Validates: Requirements 1.1, 1.2, 1.3, 1.6, 1.9, 1.10, 2.1, 2.2, 2.5, 2.6, 2.7, 3.1, 3.2, 3.5**

### Property 2: Task content addressing is deterministic and sensitive

For all valid Task definitions, canonicalizing the same semantic content produces the same Task content hash, and changing any field covered by the Task hash produces a different canonical preimage and, except for a cryptographic collision assumption, a different hash.

**Validates: Requirements 1.4, 1.5, 3.3**

### Property 3: Stored Task versions remain retrievable unchanged

For all Task-version histories, appending a valid new version preserves the original content and content hash of every earlier `(Task ID, version identifier)` and every Run, Base Run, Mutation Run, and Change Request reference resolves to exactly one stored allowed-Track Task version.

**Validates: Requirements 1.5, 1.7, 1.8**

### Property 4: Test result keys equal the Task's Test Vector keys

For all Task versions and each SPARK Solution, Creusot Solution, and baseline result set, the recorded Test Vector IDs are exactly the Task version's Test Vector IDs, with one result per ID and no extra result.

**Validates: Requirements 3.4, 12.2**

### Property 5: Test outcome and gate classification is exact

For all complete Test Vector result maps, a result is `pass` exactly when the observed value/error matches within its configured rule and limit; the `tests-failed` evidence is exactly the failed-ID set, the `tests-not-executed` evidence is exactly the missing or not-executed-ID set, and a Specification Review Alert exists exactly when the Run is fully verified and the failed-ID set is nonempty.

**Validates: Requirements 12.3, 12.5, 12.6, 32.1, 32.2, 32.3**

### Property 6: Experimental Conditions never pool

For all aggregate, comparison, derived-metric, and report-table source sets, construction succeeds only when all source Runs have one identical Experimental Condition; a mixed source set produces no aggregate/report/derived record and reports the exact count from each condition.

**Validates: Requirements 4.3, 4.4, 4.5, 27.1, 27.4, 46.3, 47.3**

### Property 7: Mutation conditions equal Base Run conditions

For all requested Mutation Runs, the request can pass condition validation only when its Experimental Condition equals its Base Run's Experimental Condition.

**Validates: Requirements 4.6**

### Property 8: Assigned Settings are determined only by Run kind and immutable inputs

For all Run requests, resolving Assigned Settings selects the original Run Record values for a Reproduction, the Base Run values changed only by the Mutation for a Mutation Run, and the referenced configuration-lock values plus explicit pinned defaults for every other Run; supplied extra or different settings cause refusal.

**Validates: Requirements 8.1, 8.2, 8.3, 8.6**

### Property 9: Controlled solver identity acceptance is exact

For all pairs of successfully probed solver identity sets, the controlled identity check passes if and only if the Shared Solver Set is nonempty, every Solver has an expected executable and runtime-closure identity, both Tools resolve every Solver, and each pair has equal name, reported version, executable hash, and runtime-closure hash equal to the expected identity; every mismatch or unresolved closure appears in refusal evidence.

**Validates: Requirements 7.3, 7.5, 7.6, 7.8**

### Property 10: Solver driver bundle hashes cover their complete import closure

For all acyclic or cyclic driver import graphs, hashing terminates, visits each reachable driver file exactly once, is independent of traversal order, and changes when any reachable file's bytes or import membership changes.

**Validates: Requirements 7.7, 18.5, 18.8**

### Property 11: Append-only writes preserve every prior record

For all Results Store histories and valid record appends, the new state contains every prior record's stored canonical payload bytes byte-for-byte with the same identifier, sequence, timestamp, payload hash, and envelope hash, plus exactly one new record; modify, overwrite, delete, and truncate requests do not alter that state.

**Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.7**

### Property 12: Record envelopes have unique contiguous identities and valid hashes

For all committed Results Store histories, record IDs are unique, write sequences are exactly `1..N`, write timestamps are UTC values, recomputing each payload hash from the stored canonical payload bytes yields its stored payload hash, and recomputing the fixed binary envelope layout yields its stored content hash.

**Validates: Requirements 13.2, 13.6, 13.10**

### Property 13: Correction folding is deterministic and non-destructive

For all valid Correction chains, the original record remains unchanged and the effective value of each corrected field is the replacement from the highest-write-sequence applicable Correction; displays, exports, and derivations contain the original value and all applied Correction IDs, while forbidden field corrections are rejected.

**Validates: Requirements 4.7, 13.4, 13.5, 13.9, 35.6, 45.7, 48.10**

### Property 14: One execution produces one terminal record

For all execution IDs and all retry, worker-restart, refusal, completion, timeout, and error event sequences, the Results Store contains exactly one terminal `RunRecord` or exactly one `RefusedRunRecord` for that execution, never both, and a refused execution contains no verification-process start event.

**Validates: Requirements 10.4, 10.7**

### Property 15: Proof Cache state follows evidence precedence

For all declared-cache inspections and raw cache-use evidence, state is `available` when any content or reused goal is observed; otherwise it is `unknown` when a location is undeclared or uninspectable; otherwise it is `not available`. Runs in the first two states are excluded exactly from the metrics and selections named by the cache policy.

**Validates: Requirements 11.1, 11.3, 11.4, 11.6**

### Property 16: Artifact manifests are exact and content-addressed

For all archived run trees, the manifest's observed entries are exactly the successfully archived files, each recorded byte size and hash equals the file bytes, each absent required artifact appears exactly once as missing, and changing or removing an object is detected by integrity checking.

**Validates: Requirements 14.4, 14.5, 14.6, 14.8**

### Property 17: Task Outcome classification is total and mutually exclusive over classifiable Runs

For all normalized Runs, exactly one of these holds: no Task Outcome when status is tool-error/run-timeout, collection failed, or the root-goal set is empty; fully verified when every root goal is proved through its attempt tree and every applicable SPARK flow/initialization check passes; partially verified when at least one root goal is not proved or one applicable check fails. A Run can never be both fully and partially verified.

**Validates: Requirements 15.3, 15.4, 15.6, 15.9**

### Property 18: Goal identity is deterministic for unchanged verification inputs

For all pairs of normalized Runs with the same Solution commit, platform image-manifest digest, Property Level, and recorded Prover Settings, equal normalized pre-transformation root keys produce identical Root Goal IDs, source locations, and categories, independent of raw output order or result-dependent split-tree shape; a changed split tree alone does not change root identity.

**Validates: Requirements 15.1, 15.2**

### Property 19: Goal categories form a complete partition

For all successfully normalized root-goal lists, every pre-transformation root goal belongs to exactly one Goal Category, the configured root-goal total equals the number of Root Goal Records, category counts sum to that total, empty categories have zero, and SPARK-only categories are not applicable for Creusot; post-split leaf counts and tree shapes are separate values and do not alter the partition.

**Validates: Requirements 16.1, 16.2, 16.3, 16.4**

### Property 20: Solver Sweep completeness and Unique Solver Counts agree with the attempt matrix

For all Tool-native Solver Sweep result matrices with at least one non-interrupted attempt for every applicable root-goal/Solver pair, each Solver's Unique Solver Count equals the number of root goals it proved that no other listed Solver proved, and the two no-Solver-proved counts partition the remaining root goals as internally proved or not proved. Any missing pair makes all Unique Solver Counts unavailable.

**Validates: Requirements 17.3, 17.4, 17.5, 17.9**

### Property 21: Solver attribution includes every successful prover

For all normalized attempt sets, the attributed Solver set of a proved goal is exactly the set of its attempts with normalized result `proved`; if that set is empty, attribution names only the adapter-reported non-Solver means or is unavailable when evidence is insufficient.

**Validates: Requirements 17.1, 17.2, 17.8**

### Property 22: Encoding counts follow the registered parser and pairability predicate

For all valid generated Solver Input syntax trees, printing and parsing preserve the counted assertions, quantified formulas, and declared symbols, byte size equals the encoded byte length, and cross-Tool values pair if and only if all required solver identity, input-language, and counting-rule fields match.

**Validates: Requirements 18.2, 18.3, 18.4, 18.5, 18.8**

### Property 23: Missing Solver Inputs have one unambiguous interpretation

For all goals and attempts, an attempt without an archived Solver Input has unavailable encoding measures and a missing-artifact entry, while a goal with no Solver Attempt is omitted from encoding measures and counted separately without a missing-artifact entry.

**Validates: Requirements 18.6, 18.7**

### Property 24: Timing totals and comparability are consistent

For all finite process/attempt timing records, total CPU and Solver CPU values equal the sums over their defined process sets, the limited/interrupted Solver subset is no greater than total Solver CPU, every value carries unit/resolution/source/clock metadata, and cross-Tool values are comparable if and only if their covered phases and clock types are equal.

**Validates: Requirements 19.2, 19.3, 19.4, 19.5, 19.6, 19.7**

### Property 25: Line classification is a complete disjoint partition

For all parsed source files and versioned classification rules, every nonblank, non-comment-only line receives exactly one final Line Class; ambiguity chooses the highest precedence while retaining all matches, unmatched lines receive the default, and class/origin totals plus blank/comment counts agree with the source line set.

**Validates: Requirements 20.1, 20.5, 20.6, 20.7, 20.8, 20.9**

### Property 26: Escape-Hatch declaration matching and gates are exact

For all catalog kinds, detected Escape Hatches, and declaration entries, per-kind counts include zeros; a detection is declared exactly when a nondefective same-kind declaration satisfies the configured range predicate; unmatched declarations and undeclared detections are exact set differences; and the undeclared/forbidden flags contain every and only applicable detection.

**Validates: Requirements 21.5, 21.6, 21.7, 21.9, 21.10, 34.1, 34.2, 34.3, 34.4**

### Property 27: Interactive-proof labeling is deterministic

For all classified transformations and proof scripts, the label is `interactive` exactly when at least one Participant-applied transformation or applicable proof-script line exists, `fully automatic` exactly when none exists and detection completed, and `undetermined` when required rules/evidence cannot be resolved; unknown transformations count as Participant-applied and unclassified.

**Validates: Requirements 22.1, 22.3, 22.4, 22.5, 22.6, 22.7, 33.1, 33.2**

### Property 28: Specification hashing ignores only nonselected edits

For all source trees resolved under one extraction-rule version, edits confined to content outside selected elements and declared specification dependencies preserve the Specification Hash; any addition, removal, or semantic change to a selected element or declared dependency that survives configured canonicalization changes the canonical extracted specification and, subject to the hash collision assumption, its hash; unresolved selected dependencies fail extraction.

**Validates: Requirements 31.1, 31.2, 31.3, 31.4**

### Property 29: Frozen Specification association selects the newest equal hash

For all Runs and previously recorded Frozen Specifications of the same Task version and Tool, an equal hash associates the Run with the matching Frozen Specification having highest write sequence; no equal hash yields `invalid-specification` with an exact element diff against the latest Frozen Specification; later Sign-Offs do not change prior associations.

**Validates: Requirements 31.5, 31.6, 31.7, 31.8**

### Property 30: Sign-Off status and freezing follow reviewer decisions

For all structurally valid Sign-Offs, status is rejected if any decision is rejected, otherwise incomplete if either community lacks approval, otherwise complete approving; Frozen Specifications are created exactly for complete approving Sign-Offs and contain the signed hashes and commits.

**Validates: Requirements 30.3, 30.4, 30.5, 30.6, 30.8**

### Property 31: Exclusion reason codes and Headline Eligibility form a closed policy

For all Runs and Correction prefixes, every Exclusion Flag reason belongs to the fixed enum, `HeadlineEligible` holds exactly when the effective flag set is empty, and every headline metric uses only eligible source Runs and eligible derived provenance while exports retain both eligible and excluded Runs.

**Validates: Requirements 35.1, 35.2, 35.3, 35.4, 35.6, 35.7, 35.8**

### Property 32: Latest Expressibility Judgment controls coverage and exclusion

For all judgment histories, the latest value for a Task version and Tool is the corrected judgment with highest write sequence; Coverage Matrix inclusion requires both latest values to be expressible, and not-expressible pairs contribute to neither partially verified counts nor Tool-failure counts.

**Validates: Requirements 25.4, 25.5, 25.7, 25.8, 29.1, 29.2, 29.3, 29.4, 29.5, 29.6**

### Property 33: Participant, assignment, order, and Pilot policies are deterministic

For all corrected Participant Metadata, assignments, and invocation histories, unequal-training flags follow the configured absolute-difference threshold; unassigned flags reflect exact Task/Tool membership; Order Deviations occur exactly when an earlier position has not started; and Pilot Runs are flagged and excluded from every non-Pilot report.

**Validates: Requirements 36.4, 36.6, 37.2, 37.3, 37.4, 38.1, 38.2, 38.4, 38.5**

### Property 34: Effort Proxies select one milestone per complete dimension key

For all invocation histories, the Milestone Run is the earliest fully verified Headline-Eligible invocation for its complete Participant/Task version/Tool/Frozen Specification/condition/property key; counts include exactly preceding invocations of that key, each invocation contributes to at most one key, and keys without a milestone are `not reached`.

**Validates: Requirements 24.2, 24.3, 24.4, 24.5, 24.6, 24.7**

### Property 35: Track-specific formulas preserve partitions and bounds

For all valid Track 2, 3, and 4 normalized inputs, Borrow Reasoning and unattributed counts equal their item partitions; Track 3 aggregates contain one Property Level and one Integer Semantics per row; and every available proved fraction or Annotation Density equals its stated numerator divided by its nonzero denominator and lies in its mathematical range.

**Validates: Requirements 26.1, 26.2, 26.4, 26.5, 26.6, 27.1, 27.4, 27.5, 28.1, 28.2, 28.4, 28.5**

### Property 36: Mutation regeneration is deterministic and nontrivial

For all Base Runs, supported Mutation kinds, seeds, and generator versions, repeated generation produces identical mutated bytes, hashes, source maps, and solver seed values; a source mutation or query rewrite whose relevant hashes all equal the Base inputs is classified invalid as a no-op.

**Validates: Requirements 39.2, 39.3, 39.4, 39.8, 39.10, 39.12, 48.8, 48.9**

### Property 37: Stability metrics are bounded and handle missing denominators

For all Mutation Run populations, Stability Rate and per-goal proved fractions use exactly valid, applicable, unflagged Runs; every available fraction lies in `[0,1]`; a zero denominator is unavailable; unmatched goals are omitted and counted; and spread statistics are unavailable with fewer than two samples.

**Validates: Requirements 40.2, 40.3, 40.4, 40.6, 40.7, 40.8**

### Property 38: Change Request goal deltas form exact partitions

For all pre-change and post-change goal sets with a `GoalMatchSet`, matched broken goals, new proved goals, new not-proved goals, and removed goals are disjoint and their unions equal the applicable matched/unmatched sets; unavailable Run states produce no numeric delta.

**Validates: Requirements 42.1, 42.3, 42.4**

### Property 39: Repair selection chooses the first qualifying Run or the deadline state

For all Change Request execution histories, the repaired commit is selected from the first descendant Run before the budget that is fully verified and Headline Eligible; if none exists by the deadline, status is unrepaired and the recorded unresolved goals come from the latest qualifying outcome-bearing Run before that deadline.

**Validates: Requirements 41.2, 41.4, 41.5, 42.6, 42.7, 42.8**

### Property 40: Performance repetitions and statistics use exactly the valid measured sample

For all Performance Records, execution keys equal the Cartesian product of repetitions and Workload inputs; warm-ups precede measured repetitions and never enter statistics; any declared failure makes the record invalid; and statistics use exactly measured repetitions of valid records.

**Validates: Requirements 43.3, 43.4, 43.6, 43.7, 43.10, 44.1, 44.5**

### Property 41: Performance ratios and noisy flags are mathematically consistent

For all valid positive performance samples and same-series valid baselines, each ratio equals variant median divided by baseline median, coefficient of variation uses the configured sample formula, and a value over the noise threshold marks both statistics and every derived ratio; no valid baseline yields no numeric ratio.

**Validates: Requirements 44.2, 44.3, 44.4, 44.6, 44.7**

### Property 42: JSON export round trips without changing Run Records

For all valid Run Records, serializing under the declared JSON Export Schema and importing again produces a record whose canonical recomputed content hash equals the stored content hash.

**Validates: Requirements 45.1, 45.3, 45.4, 45.6**

### Property 43: CSV and JSON exports are fieldwise consistent

For all export snapshots and records, typed import under the corresponding schemas gives every CSV field the same effective value as JSON, unavailable and not-applicable markers remain distinct from zero and empty, and both formats contain exactly the snapshot's record IDs and hashes.

**Validates: Requirements 45.1, 45.2, 45.3, 45.5, 45.7**

### Property 44: Export publication is atomic

For all export snapshots and injected serialization or schema failures, either both validated CSV and JSON objects become visible or neither does; a partial export pair is never published.

**Validates: Requirements 45.8**

### Property 45: Report distributions use exact partitions and availability sets

For all report source populations, each numeric statistic equals the configured calculation over exactly the available observations in one Tool/Track/condition/Property Level/Arm/environment group; categorical counts sum to the group's observation count; and an empty Tool side has count zero with all non-count values unavailable.

**Validates: Requirements 46.1, 46.2, 46.3, 46.4, 46.6, 46.7, 46.9, 46.10, 46.11, 47.1, 47.3, 47.5, 47.6, 47.7**

### Property 46: Reproduction plans depend only on the effective original record

For all reproducible original Run Records and arbitrary current configuration changes, the Reproduction plan, expected pre-start values, Tool inputs, settings, and immutable object references are functions only of the corrected original record and its recorded dependencies.

**Validates: Requirements 48.1, 48.2, 48.6, 48.10, 48.11**

### Property 47: Reproduction comparison is an exact record diff

For all original and reproduced Run Records, the outcome match flag equals outcome equality, differing and one-sided root-goal lists equal the set/map difference of Root Goal IDs and outcomes, timing differences equal reproduced minus recorded milliseconds, and tolerance decisions follow the original recorded tolerance policy.

**Validates: Requirements 48.3, 48.4, 48.7**

### Property 48: Query-mutation comparability follows control replay

For all Base Runs and query-level Mutation series, a root-goal/Solver pair enters query-mutation stability metrics if and only if its unmodified control replay through the direct executor reproduces the proved Base attempt under the same Solver identity and effective limits; failed controls make exactly their affected mutations not comparable, and control Runs enter neither configured Mutation counts nor Stability Rate denominators.

**Validates: Requirements 39.4, 39.7, 39.10, 40.1, 40.2, 40.3, 40.5, 40.7**

### Property 49: Portable paths are collision-safe and round-trip exactly

For all corpus objects and source snapshots, the versioned path-portability canonicalization reports exactly every path that violates the relative POSIX and Linux-name rules and every pair whose original names collide under configured case folding or Unicode normalization; for all accepted snapshots, a Controller-to-worker-to-Controller round trip preserves every original path identity, file byte sequence, content hash, and executable-file designation.

**Validates: Requirements 49.5, 49.6, 49.7**

### Property 50: Worker dispatch and evidence are cryptographically bound

For all dispatch and returned-evidence messages, acceptance occurs if and only if the authenticated worker identity is authorized and assigned, the `WorkerExecutionId` is known, the immutable Execution Plan hash matches, every referenced input and output object hash and image/configuration digest matches, and the Evidence Manifest signature or rooted hash verifies; any mismatch is rejected and never starts or finalizes an execution.

**Validates: Requirements 50.3, 50.4, 50.5, 50.6, 50.7, 50.8, 50.9, 50.10**

### Property 51: Worker Comparability classification is total and mutually exclusive

For all worker observations and approved configuration versions, exactly one Worker Comparability value is assigned; emulation yields `emulated-not-comparable`, qualifying exact approved virtualization yields `approved-virtualized-comparable`, other known virtualization yields `virtualized-not-comparable`, qualifying native Linux yields `native-linux-comparable`, and every remaining or undetermined case yields `unknown` with all undetermined facts recorded.

**Validates: Requirements 52.1, 52.2, 52.3, 52.4, 52.5, 52.6**

### Property 52: Non-comparable workers preserve function but never enter headline timing

For all Runs and Performance Records whose Worker Comparability is `virtualized-not-comparable`, `emulated-not-comparable`, or `unknown`, non-timing values remain eligible whenever every other headline rule passes, no Exclusion Flag is added solely for comparability, all timing/performance observations remain stored but none enters headline timing/performance statistics, partitions never pool different comparability values or architectures, and cross-Tool timing is comparable only for the same worker or approved equivalent workers.

**Validates: Requirements 52.7, 52.8, 52.9, 52.10, 52.11, 52.12, 52.13, 52.14**

### Property 53: Worker reconciliation is idempotent and conflict-safe

For all repeated, reordered, interrupted, and resumed status or terminal-evidence sequences, messages with one `WorkerExecutionId` and Execution Plan hash reconcile to one Run request and at most one `RunRecord`; repeating compatible evidence has no additional effect, while a different plan hash or incompatible terminal result is rejected and leaves earlier immutable records unchanged.

**Validates: Requirements 53.3, 53.4, 53.5, 53.6**

### Property 54: macOS reproduction selects only compatible authorized workers

For all supported macOS reproduction requests and available-worker sets, selection succeeds exactly for an authenticated authorized worker that satisfies every Linux architecture, image platform/digest, Solver, resource-control, protocol, and recorded capability requirement; the execution settings remain a function only of the corrected original record, worker differences are recorded, timing comparability follows Requirement 52, and an empty compatible set yields complete per-worker refusal evidence without process start.

**Validates: Requirements 54.1, 54.2, 54.3, 54.4, 54.5, 54.6**

## Error Handling

### Error taxonomy

| Error class | System response |
|---|---|
| Invalid corpus, configuration, participant, review, or protocol record | Reject atomically. Return all independently detectable field errors. Store only a required rejected-request audit record; never store a partial domain record. |
| Failed Pre-start Check | Start no verification process. Append one `RefusedRunRecord` with all failures and dependency-blocked checks. |
| No capability-proven Controlled Strategy, unequal solver runtime closure, unsupported platform manifest, host-policy mismatch, or unavailable required tracer/cgroup controller | Refuse before verification. Preserve every probe and capability-fixture reference. Never fall back to stock strategy, an image index, a different architecture, or polling. |
| Missing image, commit, solver, driver, cache isolation, host capability, or component version | Treat as a Pre-start failure when the requirement demands refusal. Never fall back to a newer image, another binary, an abbreviated commit, or current configuration. |
| Tool non-normal exit or signal | Stop all descendants, record `tool-error`, retain no Task Outcome, archive all available evidence, and continue collection where safe. |
| Run-level wall-clock expiry | Stop all descendants, record `run-timeout`, retain no Task Outcome, and archive partial evidence. |
| Test build/vector failure | Record every vector result. Continue remaining vectors after an individual failure. Add the applicable test Gate flags; do not overwrite verification outcomes. |
| Collector parse error or unknown status | Preserve raw bytes and every successfully parsed value, mark affected values unavailable, and add `collection-failed` when the requirements make the result unclassifiable. Never map an unknown value to the closest known enum. |
| Specification extraction has an unresolved selected dependency or lacks name-resolved evidence | Record the Specification Hash as missing and add `invalid-specification`; syntax-only Rust evidence is accepted only in Pilot capability Runs. |
| Query-mutation control replay mismatch | Keep the control and mutant records, mark the affected root-goal/Solver mutations not comparable, and exclude them from stability denominators without altering the Base Run. |
| Missing expected artifact | Add a missing manifest entry and `incomplete-artifacts`. A missing Solver Input also makes its encoding measures unavailable. |
| Incomplete environment or Gate evidence | Use `incomplete-environment`, another required specific flag, or `gate-incomplete` according to Gate precedence. |
| Artifact object write failure | Retry idempotently by hash. If still failing, retain the staging journal, mark incomplete artifacts when a record can be committed, and alert the operator. Never publish a manifest that claims the bytes exist. |
| Results Store transaction failure | Roll back the append and counter together, keep the execution journal, and retry with the same idempotency key. Do not launch the Tool again merely because finalization failed. |
| Worker or scheduler interruption | Recover and reconcile by Worker Execution ID and plan hash. Resume the matching execution or accept one compatible terminal evidence set. Dispatch a replacement only after reconciliation proves no matching execution can continue. Never create a second terminal record. |
| Unsupported macOS Controller pair or failed bootstrap dependency | Report the detected and supported pairs or dependency versions, include one corrective action per failure, and start no Run. |
| Nonportable or colliding Controller path | Reject the containing corpus object or snapshot before dispatch and report every original path, canonical comparison form, violated rule, and collision counterpart. |
| Worker authentication, authorization, replay, assignment, or plan-hash failure | Refuse dispatch or reject returned evidence, record authenticated/authorized/assigned identities and expected/observed hashes without secret material, and start or finalize no execution from the failed message. |
| Local worker preflight capability failure | Refuse functional execution when a required sharing, isolation, resource, or platform capability is absent. If only timing comparability fails, continue functional execution with the exact non-comparable classification. |
| Transported object hash mismatch | Reject the object, record expected and observed hashes and source endpoint, and treat the object as absent for downstream artifact/record requirements. |
| Reconciliation conflict | Reject different plan hashes or incompatible terminal results for one Worker Execution ID, preserve earlier immutable records, and append/report integrity-review evidence. |
| No compatible reproduction worker | Append one `RefusedRunRecord` containing every evaluated worker and each missing capability; do not change recorded settings or start a process. |
| Integrity mismatch | Never repair in place. Append an integrity finding, quarantine affected derived/report operations, and require restoration or an authorized Correction where correction can represent the issue. |
| Report/export serialization failure | Publish no output for the request. Report every affected record ID and keep temporary outputs inaccessible or delete them safely. |
| Reproduction dependency or regenerated-mutation mismatch | Refuse before process start and append one `RefusedRunRecord` listing every missing or mismatched object. |

### Diagnostic structure

Every user-visible error has a stable code, plain message, field or component path, safe submitted value where disclosure is allowed, expected constraint, and Evidence References. Participant-metadata unknown-field errors report field names but not their values. Tool stdout/stderr remains in the Artifact Archive and is linked rather than copied into database error text.

### Cleanup and retry behavior

- Process cleanup targets a cgroup or process group, not a remembered PID alone.
- Object uploads and record appends are idempotent by content hash and execution/request ID.
- Retries never weaken checks or substitute dependencies.
- The orchestrator uses bounded retries for transient storage/runtime API failures. Tool verification itself is not retried automatically because another execution is another Run.
- Temporary source, home, cache, and output directories are deleted only after their required bytes and manifests are durable. Cleanup failure is logged without changing scientific results.

## Testing Strategy

### Unit tests

Unit tests cover strict schemas, enum and cross-field validators, canonical JSON, content hashes, configuration expansion, setting resolution, Gate predicates, outcome maps, cache-state classification, goal/category grouping, interval overlap, line precedence, declaration matching, correction folding, matching scores, statistics, report selection, CSV codecs, and comparison functions.

Specific example and edge tests cover:

- empty Tasks, zero goals, zero executable lines, zero stability denominator, and 0/1 timing samples;
- UTC and deadline boundaries;
- missing versus not-applicable versus numeric zero;
- an unknown tool status, Goal label, transformation, Escape Hatch declaration, and schema field;
- one-sided Track results and one-sided Solver Sweep populations;
- every Pre-start refusal code and Gate reason;
- supported and unsupported macOS release/architecture pairs, dependency diagnostics, and endpoint redaction;
- case-folding and Unicode-normalization collisions, POSIX path violations, Linux-incompatible names, and executable-bit round trips;
- worker comparability precedence, unknown-fact reporting, timing input projection, and cross-Tool worker pairing;
- worker protocol schema-version, identity, authorization, replay, hash, Evidence Manifest, cancellation, and reconciliation failures;
- task-error, signal, timeout, partial artifact, and test-continue behavior.

### Property-based tests

Hypothesis is the recommended library. Each design property is implemented by one property test with at least 100 generated examples; state-machine properties for the Results Store, protocol histories, and run finalization use Hypothesis rule-based state machines. Cryptographic sensitivity tests assert distinct canonical preimages and use SHA-256 collision resistance as an assumption rather than trying to prove collision freedom.

Every test includes a comment in this exact form:

```python
# Feature: spark-creusot-controlled-benchmark, Property 12: Record envelopes have unique contiguous identities and valid hashes
```

The suite sets `@settings(max_examples=100)` or higher for every property. Parsers, canonicalizers, goal matchers, mutation rewriters, correction chains, aggregators, and export codecs use recursive generators that include Unicode, empty collections, large integers within schema bounds, reordered maps, nested source structures, malformed neighboring inputs, and boundary timestamps. Failing examples remain in Hypothesis's example database and are promoted to regression tests.

### macOS controller and worker protocol tests

Platform-independent tests use a fake macOS host probe, fake local-worker provider, fake authenticated worker, in-memory operations journal, and fake endpoint clients. They cover diagnostics, controller-only process-role denial, path portability, byte-identical local/remote plans, worker authorization, plan/input/evidence/output hash binding, cancellation, lease expiry, heartbeat ordering, idempotent reconciliation, conflict rejection, comparability classification, timing projection, and reproduction worker selection.

macOS integration tests run on declared supported arm64 and x86_64 hosts when available. Podman machine tests are marked `podman_machine` and skip with an exact missing release/architecture/provider/capability reason. They exercise create/start/stop/inspect/connect; path, bind-mount, executable-bit, Unicode and case round trips; guest monotonic clock; cgroup/resource controls; native platform and configured Apple Silicon amd64 emulation. Remote-worker tests are marked `remote_worker` and use short-lived test certificates to verify mutual authentication, authorization, rotation/revocation references, replay rejection, interrupted transport, and terminal evidence verification. Secrets exist only in test fixtures' temporary credential stores and never in asserted records.

Fault-injection tests restart the local VM or sever worker connectivity after dispatch, then verify reconciliation by Worker Execution ID and plan hash, one terminal record, and rejection of conflicting evidence. Transport tests corrupt each object after send and verify receiver-side hash rejection. Reproduction tests change the available-worker set and current defaults, then assert record-driven settings, complete missing-capability refusal evidence, recorded worker differences, and Requirement 52 timing comparability.

### Adapter golden-file tests

Each `(Tool version, adapter version)` has immutable fixture bundles produced by its pinned container. Fixtures cover:

- fully proved, partially proved, zero-goal/error, timeout, and abnormal exit;
- every raw Solver/Why3 status and every mapped Goal Category;
- sequential versus parallel Solvers, interrupted losing attempts, internal/trivial proof, and Solver Sweep;
- split and unsplit goals;
- cache miss, session/cache hit, forced reconstruction, and indeterminate cache evidence;
- all expected Raw Artifact kinds, a missing artifact, malformed artifact, and Unicode path;
- all configured specification, proof annotation, flow, Escape Hatch, and interactive-proof constructs;
- Test Vector pass, mismatch, expected error, timeout, and compilation failure.

Golden tests compare the complete normalized model and provenance references. Updating a golden bundle requires an explicit adapter-version or fixture-version change and review of the semantic diff.

### Real pinned-container integration tests

CI has a fast suite with parser/golden tests and a gated integration suite that pulls the exact image digests and solver payloads. The integration suite verifies:

1. GNATprove and Creusot version probes, exact command shapes, and normal exit-status maps.
2. `gnatprove.out`, SARIF, `.spark` capability if present, Coma, `proof.json`, Why3 sessions/proof files, root-goal discovery, attempt-tree shape, and actual Solver Input discovery for each pinned version.
3. Controlled Strategy fixtures for both Creusot modes and explicit GNATprove settings, including a negative stock-Why3find calibration case; controlled solver resolution in both images; executable, runtime-closure and driver hashes; version-query timeout; launcher-based solver handling; and a deliberately mismatched closure.
4. Declared versus effective time/resource limits, Why3find calibration hashes/scaling, cgroup v2 process-tree accounting, tracer completeness for short processes, tracer overhead, effective parallelism, cpuset enforcement, and run-budget cleanup.
5. Cold Run isolation with deliberately prepopulated GNATprove and Why3find caches, committed `proof.json`/session state, `-u` and `-f`, and rejected replay switches.
6. Tool-native Solver Sweeps over every root-goal/Solver pair without cancellation, plus any adapter claiming direct-execution equivalence.
7. Compilation and execution of shared Test Vectors in both languages.
8. Name-resolved specification extraction, line classification, Escape-Hatch catalog/tool-output cross-checking, and interactive-proof detection against real syntax.
9. Source and SMT-LIB mutations, unmutated control replay, parse validation, direct execution, noncomparable controls, and deterministic regeneration.
10. Offline participant builds with allowed vendored dependencies, rejected `build.rs`/procedural macros/external Ada commands, and proof-output isolation between container stages.
11. Reproduction from an archived Run after the current default configuration has changed.

The current online documentation cannot establish `.spark` compatibility, so the first pinned GNATprove image must pass a capability test before the adapter declares those files machine-readable.

### Store, archive, and fault-injection tests

A disposable PostgreSQL instance tests database privileges, fixed security-definer `search_path`, rollback-safe sequence allocation, concurrent append serialization, idempotency keys, verbatim canonical payload bytes, payload and binary-envelope hashes, UUIDv7 generation on supported server versions, correction chains, snapshots, and attempted update/delete/truncate operations. The operations-schema suite tests durable Worker Execution IDs and plan hashes, monotonic heartbeat/lease state, terminal-evidence digest uniqueness, restart reconciliation, and conflicting-evidence quarantine. Artifact tests use filesystem and S3-compatible backends and inject short writes, duplicate uploads, permission errors, missing objects, bit corruption, manifest corruption, Parquet detail-object corruption, worker interruption between object upload and record append, and receiver-side transport corruption.

A model-based test compares the real store with a simple in-memory append/correction model across generated operations. Backup/restore tests verify that record hashes, sequence checkpoints, and artifact manifests survive restoration.

### Report and export tests

Synthetic datasets deliberately mix conditions, Property Levels, Arms, Tool versions, images, unavailable values, Pilot Runs, Reproductions, interactive Runs, Corrections, and Expressibility values. Tests assert that every required split happens before aggregation. Statistical outputs are compared with an independent reference implementation on fixed samples and generated samples.

JSON exports are parsed back through their published schemas and rehashed. CSV exports are parsed using schema-declared types and compared fieldwise with JSON. Publication-failure tests inject one invalid record and verify that neither format becomes visible.

Report rendering has structural tests for required tables and accessibility tests for labels, units, shared axes, and unavailable reasons. Plot pixel snapshots are secondary; table data is the authoritative assertion target.

### End-to-end protocol scenarios

End-to-end tests exercise one small Task per relevant Track through registration, Sign-Off, frozen-spec enforcement, Participant assignment, a normal Run, Solver Sweep, Mutation series, Change Request, performance measurement, report/export, integrity check, and reproduction. Negative scenarios combine multiple Pre-start failures to verify complete diagnostics and no process launch.

A macOS-controller end-to-end scenario performs corpus and protocol operations locally, validates a portable source snapshot, dispatches the same plan through local and remote fake Linux workers, interrupts and reconciles one execution, verifies non-comparable timing filtering, and reproduces the Run on a different compatible worker. No scientific executable is available in the Controller process namespace, so an accidental local launch fails the scenario immediately.

The production study runs a Pilot before main-study collection. Pilot results validate adapter, provider, protocol, path-portability, and configuration choices but do not replace automated integration tests and cannot enter main-study metrics.
