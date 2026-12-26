# Design Document

## Overview

`execute-spark-creusot-study` is a study-execution overlay on the existing `scbench` harness. The normative harness behavior remains defined by `.kiro/specs/spark-creusot-controlled-benchmark/{requirements,design,tasks}.md`. This design adds study policy, real release locks, a concrete service composition, corpus content, phase gates, matrix planning, batch execution, analysis, and packaging. It does not replace adapters, stores, workers, Gates, metrics, reports, exports, or reproduction services already designed and implemented by the base feature.

The overlay follows five rules:

1. **Real evidence is mandatory at study gates.** Fake adapters and representative parser fixtures remain useful for harness tests but cannot satisfy a phase gate, capability, matrix cell, or report.
2. **Study policy freezes before outcomes.** The 112 Base_Specification Open Questions, Study_Profile, final configuration, matrix, and Analysis_Plan become immutable before Main_Study outcomes are examined.
3. **Every planned cell terminates explicitly.** A valid result or one structured terminal disposition completes a cell. Unknown, missing, pending, and indefinitely blocked cells do not.
4. **Independent work continues.** A failed dependency blocks only its dependent cells. The BatchExecutor continues other ready cells and records the dependency chain.
5. **No silent relaxation.** Exact controlled alignment is attempted first. A documented deviation creates a separate visible partition and is never described or pooled as exact.

### Normative dependencies and verified starting point

The overlay imports the base schemas, record types, adapters, worker protocol, immutable Results_Store, artifact archive, Gates, metrics, reports, and reproduction behavior. It starts from the user-verified repository state: Base Tasks 1–35 complete, Task 36 in progress, one available Property 45 failure, 21 external-prerequisite skips, no concrete application factory, placeholder release manifest, synthetic adapter fixtures, and no real benchmark programs. The Reconcile phase records that baseline before changes.

### Study deliverables

The final deliverables are a Decision_Ledger, Study_Profile, Release_Lock, approved Study_Configuration_Lock, frozen corpus and automated specification records, Pilot and Main run estimates, Analysis_Plan, Study_Matrix, Batch_Manifest, Completion_Ledger, immutable records and Raw_Artifacts, Track reports, CSV/JSON exports, integrity results, reproduction comparisons, and a Reproduction_Package.

## Architecture

### Overlay on existing services

```mermaid
flowchart TB
    CLI[Existing scbench CLI] --> FACTORY[scbench.study.app:create_services]
    FACTORY --> BASE[Existing scbench service graph]
    FACTORY --> DL[DecisionLedgerService]
    FACTORY --> CB[StudyConfigBuilder]
    FACTORY --> ASC[AutomatedSpecificationChecker]
    FACTORY --> RM[ToolReleaseManager]
    FACTORY --> MP[StudyMatrixPlanner]
    FACTORY --> BE[BatchExecutor]
    FACTORY --> CL[CompletionLedger]
    FACTORY --> AP[AnalysisPipeline]
    FACTORY --> RP[ReproductionPackager]
    BASE --> STORE[(PostgreSQL 18 Results Store)]
    BASE --> ARCHIVE[(FS or S3-compatible archive)]
    BASE --> WORKERS[Authenticated Linux workers]
    DL --> CB
    RM --> CB
    ASC --> MP
    CB --> MP
    MP --> BE
    BE --> CL
    CL --> AP
    AP --> RP
    STORE --> CL
    ARCHIVE --> RP
```

`create_services()` constructs current base interfaces and adds study services. The default development composition uses PostgreSQL 18, a filesystem content-addressed archive, the existing worker client, and Compose-compatible service definitions runnable through Docker Compose or Podman Compose. S3-compatible storage is selected through the existing archive configuration. Scientific processes still execute only on authenticated Linux workers; macOS remains a Controller.

### Phase state machine

```mermaid
stateDiagram-v2
    [*] --> Reconcile
    Reconcile --> Decide: gate passed
    Decide --> WireUp: gate passed
    WireUp --> RealTools: gate passed
    RealTools --> VerticalSlice: gate passed
    VerticalSlice --> Corpus: gate passed
    Corpus --> Pilot: gate passed
    Pilot --> MainStudy: gate passed and operator approves estimate
    MainStudy --> Analyze: matrix complete and integrity passes
    Analyze --> Complete: package and reproductions verify
    state Reconcile {
      [*] --> Active
      Active --> Blocked: unmet gate
      Blocked --> Active: dependency resolved
    }
```

A `PhaseGateEvaluator` appends a `PhaseGateRecord` on every evaluation. A failed gate leaves the phase blocked and preserves all completed evidence. The next phase cannot start, except that implementation work with no scientific dependency may continue. Within Pilot and Main Study, a blocked cell does not block independent cells.

### Study profile integration

`StudyProfileAdapter` is injected at four existing extension points:

1. **Pre-start and post-run Gates:** participant, assignment, unequal-training, and Pilot-participant checks return `not_applicable(profile_override)` rather than an Exclusion_Flag. Every other Gate runs unchanged.
2. **Qualification and association:** `AutomatedSpecificationChecker` supplies the approved specification-freeze association where base services expect Sign_Off/Frozen_Specification evidence. No reviewer Sign_Off is created. The association references the automated check record and all frozen input hashes.
3. **Metrics and reports:** Arm, Participant, Effort_Proxy, Verifier_Invocation effort, repair elapsed time, and repair invocation count dimensions are removed by a profile-aware projection before report selection. Existing raw fields remain unchanged where base schemas require them; profile reports label them not applicable.
4. **Track 6:** the existing maintenance derivation is called with a projection that retains broken/new/removed goals, Line_Class diffs, and Specification_Hash changes and omits elapsed repair time and invocation counts.

The override is schema-checked, content-hashed, and referenced by every study record. It cannot disable settings, environment, artifact, collection, test, interactive-proof, Escape_Hatch, specification, Pilot-run, reproduction, or integrity Gates.

### Real tool release strategy

Initial candidates are not successful pins. The `ToolReleaseManager` verifies them in the Real Tools phase:

- GNATprove 16.2.0 from the [Alire stable index entry](https://raw.githubusercontent.com/alire-project/alire-index/stable-1.4.0/index/gn/gnatprove/gnatprove-16.2.0.toml). The entry publishes Linux amd64 SHA-256 `dd9f64eb8c42cbac6344564e9197c2d4b4a7180db5aecbe7313c8a68f2099597` and Linux arm64 SHA-256 `b8da8c81429a1a5b85d1fa01e120044010ef9ba0739f9510aaad621d0fbcc2fa`.
- Creusot [v0.16.0](https://github.com/creusot-rs/creusot/releases/tag/v0.16.0), whose release page identifies tag commit prefix `bd2a1c6`; the Release_Lock records the full resolved tag object and commit.
- Alire [v2.1.1](https://github.com/alire-project/alire/releases/tag/v2.1.1) is the initial package-manager candidate; the Release_Lock records the full tag commit, installer archive identities, and the exact Alire index commit.

The manager downloads into a quarantined content-addressed cache, verifies publisher hashes, computes local hashes, resolves tags to full commits, captures dependency lockfiles, and builds platform-specific images. Every Why3, Why3find, rustc, GNAT, C compiler, solver, driver, base image, OS package snapshot, and build script enters the Release_Lock. A candidate advances only after the capability matrix and minimal harness program succeed. Otherwise its failure remains immutable and a new candidate is evaluated.

Content from the linked official project sources was rephrased for compliance with licensing restrictions.

### Controlled alignment negotiation

For each candidate release pair:

1. Build one shared read-only Solver payload containing candidate cvc5 and Z3 versions.
2. Probe both Tool images with the exact adapter settings and resolve executable, runtime closure, reported version, driver, and effective limit evidence.
3. Try the full set `{cvc5, Z3}` with identical binaries, one sequential attempt, identical per-call wall or CPU limits, no unapproved scaling, and root goals as the count unit.
4. Remove only a Solver that fails exact compatibility and retry the largest common subset. At least one exact Solver is required for `AlignmentClass.EXACT`.
5. If no exact nonempty subset works, append the reproducible capability failures and require an explicit `ControlledAlignmentDeviation` that names the closest settings and scope.
6. Stamp every controlled cell with the negotiation record and `exact` or `deviated`. Report builders partition before aggregation.

Solver Sweeps make one logical seed-change mutation run per configured seed; each run contains attempts for every applicable Solver. This preserves the required 18 mutation runs per base proof: 3 identifier renames + 3 declaration reorders + 3 query renames + 3 assertion shuffles + 5 seed-change runs + 1 alternate-version run. Per-Solver attempts remain separately recorded.

### Automated specification checking

For a Task version, `AutomatedSpecificationChecker.check()` performs:

1. Validate stable, unique Neutral_Specification clause IDs and a total `ClauseMap` to both Tool specifications.
2. Build both Reference_Solutions and execute the exact shared positive Test_Vectors.
3. For every mapped functional clause and Tool, build at least one `NegativeMutant` whose mutation manifest names the target clause and expected Tool check.
4. Verify each mutant under a cold automatic run and require rejection at the expected clause/check. A Tool crash, unrelated failed check, test-only failure, or Synthetic_Evidence is not acceptance.
5. Re-run a deterministic sample to detect unstable mutant attribution.
6. Freeze neutral, SPARK, Creusot, ClauseMap, Test_Vector, mutant source, expected-check, adapter, Release_Lock, and result hashes in an `AutomatedSpecificationCheckRecord`.

A not-expressible or partially-expressible judgment may terminate affected Tool cells before this check, but it must identify the unrepresentable clauses and evidence. The final reports disclose that automated checks are not independent expert review.

### Corpus layout

```text
study/
  profile.yaml
  decisions/001.yaml ... 112.yaml
  releases/release-lock.json
  configuration/study-config.yaml
  analysis/analysis-plan.yaml
  corpus/
    track1/{T1-BINARY-SEARCH,T1-INSERTION-SORT,T1-BINARY-HEAP,T1-EUCLIDEAN-GCD}/
    track2/{T2-LIST-REVERSE,T2-BST-INSERT,T2-MUTATE-WHILE-ITERATING,T2-RETURN-MUTABLE-REFERENCE,T2-DOUBLY-LINKED-LIST}/
    track3/{T3-FIELD-CARRY-NORMALIZE,T3-SHA256-ROUND,T3-CHACHA20-QUARTER-ROUND,T3-BOUNDED-INTEGER-PARSE}/
    track4/{T4-MESSAGE-DECODER,T4-RING-BUFFER}/
    track7/{T7-BOUNDED-PRODUCER-CONSUMER-QUEUE,T7-SHARED-COUNTER}/
  track5/stability-plan.yaml
  track6/
    T1-BINARY-SEARCH/change-01..03/
    T2-BST-INSERT/change-01..03/
    T3-BOUNDED-INTEGER-PARSE/change-01..03/
    T4-RING-BUFFER/change-01..03/
  pilot/pilot-matrix.json
  main/study-matrix.json
  batches/batch-manifest.json
  completion/completion-ledger.json
  package/reproduction-package-manifest.json
```

Each base Task directory contains `task.yaml`, `neutral.md`, `clause-map.yaml`, `spark/` with `.ads/.adb` project sources and specifications, `creusot/` with `Cargo.toml`, locked vendored dependencies and Rust sources, `tests/`, `negative-mutants/`, `workload/`, `baseline/`, `expressibility/`, and generated immutable hash manifests. Track 4 line counts are checked independently for each Tool implementation.

### Track 6 change requests

| Task | Position | Stable ID | Tool-neutral change |
|---|---:|---|---|
| T1-BINARY-SEARCH | 1 | CR-BS-FIRST | Return the first matching index when duplicates exist. |
| T1-BINARY-SEARCH | 2 | CR-BS-INSERTION | Return a tagged insertion point when the value is absent. |
| T1-BINARY-SEARCH | 3 | CR-BS-SUBRANGE | Search only a validated half-open bounded subrange. |
| T2-BST-INSERT | 1 | CR-BST-REJECT-DUP | Reject duplicate keys without changing the tree. |
| T2-BST-INSERT | 2 | CR-BST-UPDATE | Update the value associated with an existing key. |
| T2-BST-INSERT | 3 | CR-BST-MEMBER | Add and use a membership-query contract in insertion. |
| T3-BOUNDED-INTEGER-PARSE | 1 | CR-PARSE-PLUS | Permit one leading plus sign. |
| T3-BOUNDED-INTEGER-PARSE | 2 | CR-PARSE-HEX | Add explicit hexadecimal parsing mode. |
| T3-BOUNDED-INTEGER-PARSE | 3 | CR-PARSE-UNDERSCORE | Permit underscore separators only between digits. |
| T4-RING-BUFFER | 1 | CR-RING-PEEK | Add a non-removing peek operation. |
| T4-RING-BUFFER | 2 | CR-RING-BULK | Add atomic bounded bulk enqueue. |
| T4-RING-BUFFER | 3 | CR-RING-OVERWRITE | Add configured overwrite-on-full behavior. |

Each change includes updated neutral clauses, ClauseMap, both Tool specifications, positive vectors, negative mutants, and workload where behavior changes. The same sequence runs for both Tools and both conditions. Only the Study_Profile maintenance metrics are derived.

### Decision Ledger policy template

The service creates 112 individual DecisionRecords. The table groups records that share a policy but does not merge records.

| Questions | Decided policy | Conservative rationale |
|---|---|---|
| 1 | Allow explicit absent Tool specification only with a terminal ExpressibilityJudgment; automated freeze covers representable clauses. | Avoid fabricated specifications. |
| 2–6 | Experimenter-supplied immutable semantic versions; reject no-change versions; use `not ported`; Task-wide feature tags with per-Tool mappings; concurrency properties are named neutral clauses; concurrent tests use deterministic safety/bounded-schedule oracles. | Makes corpus identity and partial expression explicit. |
| 7–12 | Probe cvc5+Z3, use largest exact nonempty common subset; record drivers; one sequential attempt and per-call limit; no uncontrolled parallelism; OOTB defaults come from real pinned evidence. | Maximizes alignment and timing interpretability. |
| 13–16 | Exact native Linux HardwareClass, exclusive timing host, separate cross-condition panels, complete solver runtime closure plus post-run launch verification and bounded version query. | Prevents environment and wrapper ambiguity. |
| 17–24 | One frozen configuration per phase; settings keyed by PropertyLevel; reject unlisted proof-affecting switches and conflicting solution settings; refuse undetermined pre-start identities; store release plus commit IDs and distinct verifier/test compilers. | Eliminates implicit settings. |
| 25–30 | Real fixtures define normal exits; tool errors/timeouts are terminal non-outcomes; interruption reconciles by execution ID; verification-only budget; cold external caches with one probe-selected committed-proof-state policy; absolute+relative reproduction tolerances from the original lock and full outcome/test/goal comparison. | Preserves evidence and comparability. |
| 31–35 | Corrections cannot alter raw measured evidence or condition; public package uses pseudonymous/nonparticipant data; latest compatible derived metric by lock; audit/checkpoint records join integrity checks; metric provenance names source artifacts. | Protects append-only evidence. |
| 36–40 | Versioned mixed-attempt outcome map; justified/assumed checks are not proved; root goals are common unit; SPARK flow checks stay separate; uncategorized goals remain visible and trigger review above a frozen Pilot threshold. | Avoids favorable reinterpretation. |
| 41–47 | Conservative fingerprint/source-map goal matching; unmatched means not proved for stability sensitivity plus separate count; sweeps are separate; one attempt per Solver/root; parser-backed encoding metrics; explicit phase boundaries; three cold timing repeats per measured commit unless Pilot increases them. | Keeps comparisons reproducible. |
| 48–55 | Include declared solution roots only; trusted escape hatch has highest line precedence; borrow attribution combines syntax/labels/reviewed tags; separate Track 3 Runs; three annotation classes; Track 4 size outside bounds is terminal excluded for this study; AoRTE mapping distinguishes runtime-check preconditions; report escape-hatch density. | Tightens corpus comparability. |
| 56–64 | Fully automatic only and InteractiveProof forbidden; unknown transformations are interactive; catalog completeness is required; exact declaration locations; no study-authored escape hatches; allowances only for pinned adapter-declared axioms; canonical extraction ignores layout/comments; one approved automated check replaces reviewer sign-off and is version/rule specific. | Minimizes trusted proof surface. |
| 65–71 | New frozen specification supersedes earlier one for new cells; Expressibility requires evidence from real Tool behavior; neutral parts use clause IDs; tests run with runtime checks enabled and defined error vocabulary; mutation and maintenance tests use version-appropriate vectors; alerts cover functional-correctness failures and safety expected-errors; incomplete Gates terminate as excluded. | Makes failures actionable and bounded. |
| 72–80 | No Participants or Arms; Pilot membership is matrix-based; Pilot reports ignore only Pilot flag; no counterbalancing; assignments absent; training absent; effort metrics absent; task-start and cross-condition effort policies not applicable. | Applies the reference-solution Study_Profile. |
| 81–86 | Eighteen logical mutations per base proof as specified; five seed-change runs exercise all applicable Solvers; one compatible alternate version; direct execution after control replay; source mutants are archived snapshots; excluded mutants stay outside rates; report raw rates without categorical stability claims. | Balances cost and diagnostic value. |
| 87–91 | Exact Track 5/6 sets in this spec; tool-neutral prewritten functional patches, then reference repairs; 60-minute provisional repair budget used only as execution timeout, not a reported metric; stop both sides if dependency prevents sequence continuation; behavior changes create new Task versions and automated checks; run both conditions. | Keeps sequences symmetric. |
| 92–100 | Baseline plain Rust for algorithm/borrow, C for crypto/AoRTE unless justified; separate workloads; computation-only wall time; first eligible automatic commit; Pilot selects N/warm-ups/limit/noise from provisional 30/5; same-series baseline; comparable optimization and explicit overflow policy; failing baseline blocks performance; performance image digest and exclusive host required. | Makes performance interpretation explicit. |
| 101–106 | One quantile/CV policy; first eligible fully verified reference Run per cell; split configuration versions; aggregate cross-Tool goals only; exports include nested normalized detail; concurrency profiles and schedules are pinned per Task. | Avoids unsupported generalization. |
| 107–112 | Support current repository-tested macOS arm64/x86_64 pairs only after diagnostics; Podman machine is control/development provider; main timing only native Linux; mTLS with configured identities and signed/rooted evidence; prefer native image architecture and allow emulation only for non-timing capability work; PostgreSQL 18 plus filesystem archive is default local composition with S3-compatible production option. | Separates control convenience from scientific timing. |

Each grouped row expands to one immutable record per question with the affected field paths and dated evidence. No record may retain `proposed`, `TBD`, or an empty source.

### Provisional planning estimate

The planning matrix contains 21 base verification property cells before Tool and condition expansion:

- Track 1: 4
- Track 2: 5
- Track 3: 4 Tasks × 2 Property_Levels = 8
- Track 4: 2
- Track 7: 2

Main verification is `21 × 2 Tools × 2 conditions = 84` logical Runs. Up to 84 logical Solver_Sweep Runs are added. Stability is `8 Tasks × 2 Tools × 2 conditions × 18 = 576` Mutation Runs, plus 32 control replay Runs, assuming one control per Track-5 Task/Tool/condition base proof and reuse across its query mutations. Maintenance is `4 Tasks × 3 changes × 2 Tools × 2 conditions × 2 commits = 96` Runs. Performance is `17 unique base Tasks × 2 conditions × 4 variants = 136` PerformanceRecords. Therefore:

```text
provisional_main_records = 84 + 84 + 576 + 32 + 96 + 136 = 1008
```

Not-expressible, unsupported, and not-applicable cells keep disposition records and matrix completeness but reduce launched processes. The Pilot adds 24 verification cells plus applicable sweeps, stability, controls, and performance; Pilot records are excluded from the 1008 and from main results. Reproduction size is computed after valid Run count: `min(100, max(20, round(0.10 × eligible_runs)))`, capped by the available eligible population.

`RunEstimateRecord` calculates:

```text
solver_attempts = Σcells Σgoals applicable_solvers × attempts_per_solver
verification_cpu_hours = Σoperation_classes count × pilot_p50_or_p95_solver_cpu_ms / 3_600_000
wall_hours = Σbatches critical_path_ms(parallelism, dependencies, pilot_p50_or_p95_wall_ms) / 3_600_000
performance_repetitions = Σperformance_records (warmups + N) × workload_input_count
performance_wall_hours = Σrecords pilot_duration_per_repetition_ms × (warmups + N) / 3_600_000
storage_bytes = Σrecord_classes count × pilot_p50_or_p95_record_bytes + Σattempts pilot_input_artifact_bytes
```

The provisional estimate states assumptions rather than inventing durations. The Pilot estimate uses conservative fixture-free capability bounds where no Real_Evidence exists. The final estimate substitutes observed p50 and p95 phase, attempt, mutation, repetition, and storage distributions and records configured worker parallelism. Operator approval references the final exact record.

### Batch execution and completion

`StudyMatrixPlanner` expands corpus, profile, capabilities, conditions, property levels, and operation plans into stable cell IDs. `BatchExecutor` topologically schedules ready cells, persists an idempotency key before dispatch, and delegates scientific work to the existing orchestrator. A retry always creates a new Run linked to the cell and earlier attempts. Reconciliation uses existing Worker_Execution_ID and Execution_Plan behavior.

A blocked cell records every unsatisfied dependency. When a dependency terminates, the planner either releases the cell or assigns `not_applicable_dependency`/`unsupported_capability` with evidence. `CompletionLedger` enforces exactly one effective terminal disposition per cell and rejects unknown, pending, or conflicting terminal states. Integrity must pass over all referenced records and artifacts before Main Study can exit.

### Analysis and reporting

`AnalysisPipeline` reads only the frozen Analysis_Plan and Completion_Ledger. It uses existing report and export services, adding Study_Profile projections, AlignmentClass partitions, cell-disposition tables, matrix denominators, automated-specification threats, and package links. It never pools conditions, properties, exact/deviated alignment, WorkerComparability partitions, or configuration versions.

Default analysis is descriptive: count, min, quartiles, median, max, mean where required by the base reports, paired task-level differences/ratios with uncertainty intervals defined before Main Study, and complete categorical counts. Inferential tests appear only if preregistered before Main outcomes.

The reproduction sampler hashes the eligible Run ID list plus Analysis_Plan hash, then allocates the bounded target across Tool, condition, Track, and available terminal-outcome strata. Empty strata are reported. The package manifest includes public retrieval URLs and expected/observed hashes but does not redistribute a dependency when its license or publisher terms require retrieval from the source.

## Components and Interfaces

### `DecisionLedgerService`

- `create(records) -> DecisionLedger`
- `validate_complete(ledger) -> ValidationResult`
- `freeze(ledger) -> ArtifactRef`

It requires exactly questions 1–112 once each, validates evidence and field paths, rejects proposed values, and exposes a configuration overlay consumed by `StudyConfigBuilder`.

### `StudyConfigBuilder`

- `build(base_lock, profile, decisions, release_lock, pilot_tuning) -> StudyConfigurationLock`
- `validate_approved(lock) -> ValidationResult`

It applies Study_Profile overrides without mutating the Base configuration, resolves every `Approvable` field, embeds corpus and operation policies, and emits canonical bytes through the existing configuration lock service.

### `AutomatedSpecificationChecker`

- `check(task_version, release_lock, clause_map, mutants) -> AutomatedSpecificationCheckRecord`
- `associate(run_request, approved_record) -> SpecificationAssociation`

It uses existing Test_Vector, cold-run, normalization, and goal-location services. Only Real_Evidence can produce `approved`. The association replaces Sign_Off/Frozen_Specification association only under this Study_Profile.

### `ToolReleaseManager`

- `resolve_candidate(candidate) -> RetrievedRelease`
- `build_images(release_lock) -> ImageSet`
- `capture_capabilities(image_set) -> CapabilityMatrix`
- `freeze(release_lock, capabilities) -> ReleaseLock`

It verifies public inputs and hashes, invokes existing image/adapter capture code, and refuses synthetic evidence at phase gates.

### `StudyMatrixPlanner`

- `plan(profile, config, corpus, capabilities) -> StudyMatrix`
- `estimate(matrix, observations, percentile) -> RunEstimateRecord`
- `batch(matrix) -> BatchManifest`

It generates deterministic cell IDs and formulas from frozen inputs. It never silently removes unsupported cells; it plans them and lets the CompletionLedger carry a terminal disposition.

### `BatchExecutor`

- `ready_cells(manifest, completion) -> list[StudyMatrixCell]`
- `submit(cell) -> ExecutionRef`
- `reconcile(cell) -> CellProgress`
- `continue_independent() -> BatchProgress`

It uses existing orchestrator and worker services. It stores blocked reasons, continues independent work, and treats retries as new Runs.

### `CompletionLedger`

- `record_result(cell_id, record_id) -> CompletionLedger`
- `record_terminal(cell_id, disposition) -> CompletionLedger`
- `validate_complete(matrix) -> ValidationResult`

It uses append-only events and an effective view. A cell may have execution history but exactly one effective terminal value.

### `AnalysisPipeline`

- `lock_plan(plan) -> AnalysisPlan`
- `render(plan, ledger) -> AnalysisOutputs`
- `sample_reproductions(plan, eligible_runs) -> list[RunId]`

It calls existing condition-safe report/export APIs and adds study partitions and threats.

### `ReproductionPackager`

- `build(inputs, analysis_outputs, comparisons) -> ReproductionPackageManifest`
- `verify(manifest) -> IntegrityResult`

It uses content-addressed objects, references every record/schema/hash, verifies public retrieval metadata, and publishes only after all required objects pass.

## Data Models

```text
StudyProfile {
  profile_id, version, base_spec_hashes,
  reference_solutions_only: true,
  disabled_gates[], disabled_dimensions[],
  automated_specification_check: true,
  track6_metric_projection[],
  enabled_gate_set[], content_hash
}

DecisionRecord {
  question_number: 1..112, decision, rationale,
  evidence_sources[], affected_config_paths[], decided_at, content_hash
}

StudyConfigurationLock {
  base_configuration_hash, study_profile_hash,
  decision_ledger_hash, release_lock_hash,
  canonical_lock_ref, all_fields_approved: true, content_hash
}

ClauseMap {
  task_id, task_version,
  entries[{neutral_clause_id, spark_clause_ids[], creusot_clause_ids[]}],
  content_hash
}

NegativeMutant {
  mutant_id, task_id, tool, target_neutral_clause_id,
  source_ref, mutation_description, expected_check,
  expected_source_location, content_hash
}

AutomatedSpecificationCheckRecord {
  task_id, task_version, release_lock_hash,
  neutral_hash, spark_spec_hash, creusot_spec_hash,
  clause_map_hash, test_vector_hash, negative_mutant_set_hash,
  positive_results[], mutant_results[], evidence_refs[],
  status: approved | rejected | terminal_expressibility,
  content_hash
}

ControlledAlignmentDeviation {
  deviation_id, release_lock_hash, exact_attempts[],
  failed_capabilities[], closest_alignment,
  affected_tasks_or_all, evidence_refs[], approved_at, content_hash
}

PhaseGateRecord {
  phase, evaluation_number, status: passed | blocked,
  criteria[], unmet[], evidence_refs[], evaluated_at, content_hash
}

RunEstimateRecord {
  phase: pilot | main, matrix_hash, logical_counts,
  solver_attempt_formula, performance_repetition_formula,
  p50_cpu_hours, p95_cpu_hours, p50_wall_hours, p95_wall_hours,
  storage_p50_bytes, storage_p95_bytes,
  parallelism, assumptions[], observation_refs[], content_hash
}

AnalysisPlan {
  plan_id, configuration_hash, matrix_hash,
  selections[], exclusions[], partitions[], units[],
  descriptive_statistics[], paired_effect_sizes[],
  inferential_analyses[], reproduction_sampling,
  locked_before_main_outcomes: true, content_hash
}

StudyMatrixCell {
  cell_id, task_id, task_version, tool?, condition?, property_level?,
  operation, alignment_class?, dependencies[], required_capabilities[],
  idempotency_key, matrix_hash
}

BatchManifest {
  batch_id, matrix_hash, cells[], dependency_edges[],
  execution_priority[], generated_at, content_hash
}

CellDisposition {
  cell_id,
  kind: valid_result | not_expressible | partially_expressible |
        excluded | timeout | tool_error | unsupported_capability |
        not_applicable_dependency,
  record_ids[], gate_evidence[], dependency_ids[], detail, decided_at
}

CompletionLedger {
  matrix_hash, events[], effective_dispositions_by_cell,
  complete, unknown_count, pending_count, content_hash
}

ReproductionPackageManifest {
  package_version, study_configuration_hash, decision_ledger_hash,
  release_lock_hash, analysis_plan_hash, matrix_hash,
  batch_manifest_hash, completion_ledger_hash,
  objects[], external_retrievals[], schemas[], commands[],
  reports[], exports[], reproduction_comparisons[], content_hash
}
```

All models reject unknown fields, use existing canonical hashing, distinguish unavailable from not applicable, and reference immutable records and archive objects rather than copying mutable paths.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Redundancy review

The prework classified real binaries, external services, and timing execution as integration tests rather than properties. The properties below consolidate redundant invariants: Decision coverage includes uniqueness and required fields; matrix completeness includes terminal dependency propagation; batch idempotency includes retries and recovery; specification approval combines mapping, positive tests, negative mutants, hashes, and Real_Evidence; report partitioning combines condition, property, alignment, and Pilot separation; package integrity includes required roles and content hashes. Concrete corpus IDs, known regression behavior, release retrieval, service startup, and real-tool execution remain example, smoke, or integration tests.

### Property 1: Every Base Open Question is resolved exactly once

For all Decision_Ledgers accepted for study configuration, the set of question numbers is exactly the integers 1 through 112, every number occurs once, every record has a nonempty decision, rationale, evidence source, affected configuration path, and date, and no decision or affected `Approvable` field remains proposed.

**Validates: Requirements 2.1, 2.2, 2.3, 2.25**

### Property 2: Study_Profile disables only the declared base behavior

For all base Gate and report-dimension registries, applying the Study_Profile removes exactly Participant, Arm, assignment, training, Effort_Proxy, Verifier_Invocation effort, repair elapsed time, and repair invocation count behavior, substitutes automated specification association, retains the declared Track 6 metrics, and leaves every other Gate enabled.

**Validates: Requirements 2.5, 2.6, 2.7, 2.8**

### Property 3: Synthetic evidence cannot satisfy a scientific gate

For all evidence objects and every Real Tools, Vertical Slice, Corpus, Pilot, Main Study, analysis, capability, or matrix gate, an evidence object can contribute a passing result only if its provenance resolves to pinned public inputs and both `pinned_binary_capture` and `capability_evidence` are true; Synthetic_Evidence contributes no passing result.

**Validates: Requirements 4.5, 4.6, 4.9, 4.10**

### Property 4: Controlled alignment deviation follows failed exact attempts

For all controlled-alignment negotiations, an exact result is labeled exact if and only if both Tools use one nonempty identical Solver subset with identical executable identities and effective limits, while a deviated result exists only after reproducible exact-attempt failures and is never included in an exact partition.

**Validates: Requirements 2.13, 2.14, 5.5, 5.6, 5.7, 5.8, 5.9**

### Property 5: Automated specification freeze requires complete real checks

For all Task versions, an Automated_Specification_Check_Record has status approved if and only if every functional neutral clause maps to both Tool specifications, both Reference_Solutions pass every shared positive Test_Vector, every mapped functional clause has an applicable Negative_Mutant per Tool that real verification rejects at the expected clause/check, and the record freezes all required hashes.

**Validates: Requirements 5.2, 6.14, 6.15, 6.16, 6.18, 6.19**

### Property 6: Corpus manifests contain exactly the specified stable IDs

For all frozen corpus manifests, Track 1, Track 2, Track 3, Track 4, and Track 7 ID sets equal the sets in Requirements 6.1–6.4 and 6.12, the Track 5 and Track 6 input sets equal Requirements 6.5 and 6.6, and every Track 3 Task has exactly both Property_Levels while every Track 4 Task has only AoRTE.

**Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.12**

### Property 7: Every Track 6 series has the same three ordered changes

For all Track 6 matrix expansions, each specified Task has exactly positions 1, 2, and 3 with the stable changes in Requirements 6.8–6.11, and both Tools and both conditions receive the same ordered Change_Request versions.

**Validates: Requirements 6.7, 6.8, 6.9, 6.10, 6.11**

### Property 8: Run estimates equal the frozen planning formulas

For all Pilot and Main matrices and observation summaries, every Run_Estimate_Record's logical counts, Solver attempts, repetitions, CPU hours, wall hours, and storage equal the design formulas evaluated over the referenced frozen inputs; for the fully applicable provisional Main matrix, the logical-record count is `84 + 84 + 576 + 32 + 96 + 136 = 1008`.

**Validates: Requirements 7.4, 7.5, 7.9, 8.3**

### Property 9: The Pilot verification matrix has exactly 24 cells

For all Pilot plans, expanding the five fixed Tasks, applicable Property_Levels, two Tools, and two conditions produces exactly 24 verification cells and no other verification Task.

**Validates: Requirements 7.1, 7.2, 7.3**

### Property 10: Analysis and study locks precede Main outcome access

For all study event histories, no Main scientific process starts without matching operator approval of the frozen estimate, matrix, configuration, and Analysis_Plan, and no Main outcome is read for analysis before the Analysis_Plan and Study_Configuration_Lock timestamps and hashes are final.

**Validates: Requirements 7.10, 8.4, 9.1**

### Property 11: Batch execution is idempotent and append-only

For all repeated, reordered, retried, and interrupted batch event sequences, compatible submissions for one cell and idempotency key resolve to one execution identity, an authorized retry creates a distinct immutable Run without replacing earlier Runs, and a replacement dispatch occurs only after reconciliation of the previous Worker_Execution_ID and Execution_Plan hash.

**Validates: Requirements 8.2, 8.5, 8.6, 8.7**

### Property 12: Blocked cells do not stop independent work

For all Batch_Manifest dependency graphs and progress states, every ready unblocked cell remains schedulable when another cell is blocked, and a terminal unsupported or not-applicable dependency converts each dependent cell to exactly one evidence-backed terminal disposition rather than leaving the dependent cell pending.

**Validates: Requirements 3.10, 5.11, 7.12, 8.8, 8.9**

### Property 13: Completion is a total single-valued mapping

For all frozen Study_Matrices and Completion_Ledgers, completion is true if and only if every cell maps to exactly one valid immutable result or one allowed terminal Cell_Disposition and no cell is unknown, missing, pending, nonterminal blocked, or assigned conflicting terminal values.

**Validates: Requirements 8.14, 8.15, 8.16**

### Property 14: Pilot observations never enter Main headline results

For all report selections containing Pilot and Main records, every Main headline input is a non-Pilot record and every Pilot record remains available only in Pilot outputs and tuning provenance.

**Validates: Requirements 7.7, 9.3**

### Property 15: Report aggregation preserves all required partitions

For all report input populations, each numeric or categorical aggregate contains one Experimental_Condition, one Property_Level where applicable, one Alignment_Class, one WorkerComparability/architecture partition where timing applies, and one compatible configuration version; mixed populations are split or rejected and exact/deviated values are never pooled.

**Validates: Requirements 5.8, 9.2, 9.3, 9.4, 9.5**

### Property 16: Reproduction sampling is deterministic, bounded, and stratified

For all eligible Run populations and a fixed Analysis_Plan hash, repeated sampling returns the same IDs, selects `min(100, max(20, round(0.10 × eligible_count)))` subject to available population size, and represents both Tools, both conditions, every Track, and every available terminal-outcome stratum whenever the target size permits.

**Validates: Requirements 2.23, 9.8, 9.9, 9.10**

### Property 17: Reproduction packages are complete and content-addressed

For all published Reproduction_Packages, the manifest contains every role required by Requirement 9.12, every embedded object hash equals its bytes, every external retrieval records expected and observed identity, and changing, removing, or substituting any required object makes verification fail.

**Validates: Requirements 9.7, 9.12, 9.13, 9.15**

### Property 18: Every phase gate reflects its measurable exit criteria

For all phase states and evidence sets, a PhaseGateRecord is passed if and only if every exit criterion for that phase is satisfied; otherwise it is blocked, lists every unmet criterion and evidence dependency, and cannot authorize the next scientific phase.

**Validates: Requirements 1.11, 2.25, 3.9, 4.10, 5.10, 6.20, 7.11, 8.16, 9.14**

## Error Handling

| Failure | Study behavior |
|---|---|
| Available test failure | Block Reconcile; record exact test and output. External skips remain skips. |
| Missing or duplicate Decision_Record | Reject the ledger and list missing/duplicate question numbers. |
| Proposed configuration value | Reject configuration freeze and identify every field path. |
| Application factory or service startup failure | Block Wire Up; preserve diagnostics; continue checks independent of the service. |
| Public release retrieval or hash mismatch | Reject candidate bytes, retain expected/observed identities, and evaluate a new candidate only under a new Release_Lock. |
| Real capability failure | Store the probe and artifact evidence. Do not substitute synthetic fixtures. |
| Exact alignment failure | Retry the largest exact common Solver subset; permit a deviation only after frozen reproducible failure evidence. |
| Clause map, positive test, or mutant failure | Reject automated approval; record exact clause, Tool, check, and evidence. |
| Not/partially expressible Task | Create the terminal disposition and preserve the representable clause subset. Do not fabricate code or results. |
| Service, worker, image, or capability unavailable | Block only dependent cells, continue ready cells, and require a terminal dependency disposition before phase completion. |
| Tool timeout or error | Preserve the immutable Run and artifacts and assign the corresponding terminal cell disposition. |
| Batch interruption | Reconcile by existing execution identity and plan hash before replacement. |
| Conflicting terminal cell events | Reject the newer conflict from the effective CompletionLedger and append integrity-review evidence. |
| Estimate or approval mismatch | Start no Main process and identify every mismatched hash. |
| Analysis plan mutation after lock | Reject the mutation; a changed plan requires a new study version and no reuse of the completion claim. |
| Report partition violation | Publish no affected aggregate and identify the mixed dimensions. |
| Package or artifact integrity failure | Publish no final completion claim; retain the failed object and expected/observed hashes. |

No handler fabricates a successful result, reclassifies a skip as a pass, weakens a Base Gate, overwrites an immutable record, or hides a terminal outcome.

## Testing Strategy

### Unit and example tests

Unit tests cover DecisionRecord schema and numbering, profile projections, release-lock completeness, alignment-subset selection, ClauseMap validation, NegativeMutant coverage, matrix expansion, estimate formulas, terminal-state folding, report partitions, sampling, and package manifests. A focused regression test creates an Arm with no Runs and requires the empty SharedAxisPlot.

Concrete examples validate all exact Task ID sets, 12 Change_Request definitions, the 24-cell Pilot matrix, provisional N=30/warm-ups=5, and the 1008-record fully applicable Main estimate.

### Property-based tests

Hypothesis implements each property above with at least 100 examples. Every test includes:

```python
# Feature: execute-spark-creusot-study, Property N: <property title>
```

State-machine tests cover DecisionLedger construction, batch submission/retry/recovery, CompletionLedger folding, phase transitions, and locked AnalysisPlan behavior. Generators include missing dependencies, unsupported capabilities, not-expressible cells, mixed partitions, empty strata, Unicode artifact paths, and corrupted package objects.

### Integration tests

PostgreSQL/archive integration tests exercise clean migration, concrete factory loading, record persistence, export, integrity, backup, and restore. Worker tests exercise controller diagnostics, capability submission/query/cancel, interruption recovery, and blocked-cell continuation. These tests use the concrete `scbench.study.app:create_services`, not mocks, for the Wire Up exit gate.

### Real-tool tests

Real-tool jobs are gated on public release retrieval and Linux worker capabilities. They build pinned images, capture provenance, execute minimal Ada and Rust programs, validate Solver identity and effective limits, and capture Real_Evidence. Golden fixtures without pinned-binary/capability evidence remain parser regression inputs only.

The vertical-slice test executes T1-BINARY-SEARCH through both Tools and conditions, automated specification checking, tests, sweeps, mutations/control replay, performance, reports/exports, integrity, and reproduction. No corpus-wide execution begins before this test passes or records terminal capability dispositions approved by the phase gate.

### Corpus and study execution tests

Each corpus Task must compile or terminate with a real Expressibility disposition, pass shared positive vectors, reject all applicable negative mutants at expected clauses, validate workloads and baselines, and produce a stable hash manifest. Track 4 additionally enforces the 1–3 KLOC bound.

Pilot and Main checkpoints compare planned cells with CompletionLedger entries, recalculate estimates independently, and run full record/artifact integrity. The final test rebuilds the ReproductionPackage manifest from source records and reproduces the deterministic stratified sample.

## Requirement Traceability

| Requirements | Primary components |
|---|---|
| 1 | Reconciliation audit, report regression, PhaseGateEvaluator |
| 2 | DecisionLedgerService, StudyProfileAdapter, StudyConfigBuilder |
| 3 | Application factory, Compose services, migrations, diagnostics, CI |
| 4 | ToolReleaseManager, ReleaseLock, real capability matrix |
| 5 | Binary-search vertical slice, alignment negotiation |
| 6 | Corpus manifests, AutomatedSpecificationChecker, Track 6 definitions |
| 7 | Pilot matrix, RunEstimateRecord, configuration and AnalysisPlan locks |
| 8 | StudyMatrixPlanner, BatchExecutor, CompletionLedger |
| 9 | AnalysisPipeline, report/export services, reproduction sampler and packager |
