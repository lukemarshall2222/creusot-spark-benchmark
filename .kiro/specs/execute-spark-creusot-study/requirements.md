# Requirements Document

## Introduction

This specification defines a study-execution overlay that takes the existing `scbench` harness from its current synthetic-fixture state to a completed SPARK-versus-Creusot study. The overlay depends normatively on `.kiro/specs/spark-creusot-controlled-benchmark/requirements.md`, `design.md`, and `tasks.md`. It does not restate or redesign the harness. Where this document conflicts with the base study profile, the explicit overrides in this document apply only to this study.

The current baseline is: base Tasks 1–35 complete; Task 36 in progress; 432 tests collected, 410 passed, 21 explicitly skipped because PostgreSQL, Podman, pinned images, or a scored Linux worker were unavailable, and one Property 45 failure in `scbench.reports.builder`; no concrete `SCBENCH_APPLICATION_FACTORY`; placeholder release manifest; synthetic GNATprove and Creusot fixtures without pinned-binary or capability evidence; and no real Ada or Rust benchmark programs.

## Scope and Study Profile

The study uses reference solutions only. Participant, Arm, assignment, training, effort-proxy, verifier-invocation effort, and repair-time mechanisms remain part of the base harness but are disabled for this Study_Profile. Track 6 retains broken, new, and removed goal counts, line changes by Line_Class, and Specification_Hash changes.

The study replaces reviewer Sign_Off with an automated clause-mapping, positive-test, and negative-mutant check. The absence of independent specification review is reported as a threat to validity. Every other base Gate remains enabled. Synthetic or fake-adapter evidence may test harness code but cannot satisfy any phase, capability, study-cell, or report exit gate.

The study is complete only when every frozen Study_Matrix cell has a valid immutable result or exactly one terminal Cell_Disposition: not expressible, partially expressible, excluded, timeout, tool error, unsupported capability, or not applicable due to a recorded dependency. Unknown, missing, blocked without a terminal dependency decision, and pending are incomplete.

## Glossary

- **Study_Overlay**: The feature specified here, implemented as a layer over `scbench` and the base controlled-benchmark specification.
- **Base_Specification**: The existing `spark-creusot-controlled-benchmark` requirements, design, and tasks documents.
- **Study_Profile**: The immutable declaration of study-specific overrides, enabled Gates, disabled participant dimensions, and Track 6 metric reductions.
- **Decision_Ledger**: The immutable set of 112 Decision_Records, one for each numbered Open Question in the Base_Specification.
- **Decision_Record**: A resolution containing question number, decision, rationale, evidence or source, affected configuration fields, and decision date.
- **Study_Configuration**: The fully approved Experiment_Configuration used by this study.
- **Study_Configuration_Lock**: The canonical immutable bytes and content hash of the Study_Configuration.
- **Application_Factory**: The concrete `scbench.study.app:create_services` callable selected through `SCBENCH_APPLICATION_FACTORY`.
- **Real_Evidence**: Evidence produced by publicly retrievable pinned tool binaries inside content-hashed images, with provenance and successful capability probes.
- **Synthetic_Evidence**: Evidence produced by fake adapters, representative parser fixtures, test doubles, or fixtures whose `pinned_binary_capture` or `capability_evidence` is false.
- **Release_Lock**: The immutable record of tool, dependency, compiler, Solver, image, platform, archive, index, tag, and commit identities and hashes.
- **Automated_Specification_Check_Record**: The immutable result and frozen hashes of clause mapping, shared positive Test_Vectors, and clause-targeted negative-mutant checks for one Task version.
- **Clause_Map**: A total mapping from every Neutral_Specification clause ID to corresponding SPARK and Creusot Tool_Specification clause IDs.
- **Negative_Mutant**: A deliberately wrong implementation targeting one mapped functional clause, with an expected Tool check and clause.
- **Controlled_Alignment_Deviation**: A frozen record of reproducible evidence that exact controlled alignment failed and of the closest approved alignment used instead.
- **Alignment_Class**: Either exact or deviated, with deviated results partitioned from exact results.
- **Study_Matrix**: The immutable set of planned Task, Tool, Experimental_Condition, Property_Level, and study-operation cells.
- **Study_Matrix_Cell**: One planned unit in the Study_Matrix.
- **Cell_Disposition**: The single terminal state of a Study_Matrix_Cell.
- **Batch_Manifest**: The immutable dependency graph and idempotency identity of a study batch.
- **Completion_Ledger**: The effective mapping from every Study_Matrix_Cell to one valid result or one terminal Cell_Disposition.
- **Run_Estimate_Record**: An immutable estimate containing exact planned logical-record counts, Solver-attempt counts, performance repetitions, expected CPU hours, expected wall hours, storage, assumptions, and source measurements.
- **Analysis_Plan**: The immutable, pre-main-study selection, aggregation, effect-size, exclusion, and presentation policy.
- **Reproduction_Package**: The content-addressed package of sources, locks, image retrieval metadata, commands, schemas, manifests, records, reports, and reproduction comparisons.
- **Phase_Gate_Record**: An immutable evaluation of a phase exit gate, including unmet conditions and evidence.
- **Reference_Solution**: The frozen SPARK or Creusot implementation used for the study, rather than Participant-written code.
- **Pilot**: The preliminary execution of the five specified Tasks whose results tune and freeze main-study settings and remain excluded from main headline results.
- **Main_Study**: The execution of the frozen Study_Matrix after operator approval and Analysis_Plan lock.
- **Terminal_Dependency**: A recorded dependency outcome that makes a cell not applicable or unsupported without leaving the cell pending.

## Requirements

## Phase 1: Reconcile

### Requirement 1: Reconcile the current harness

**User Story:** As a study operator, I want the current repository reconciled against the Base_Specification, so that real-tool work begins from a tested and accurately documented harness.

#### Acceptance Criteria

1. THE Study_Overlay SHALL record the verified baseline of 432 collected tests, 410 passes, 21 externally constrained skips, and one Property 45 failure before reconciliation changes begin.
2. WHEN the reconciliation suite runs, THE Study_Overlay SHALL classify every skipped test by its unavailable prerequisite and SHALL exclude each skip from the passed count.
3. WHEN an Arm has no Runs in a headline-table group, THE Study_Overlay SHALL require `scbench.reports.builder` to emit the expected empty SharedAxisPlot and count-zero row.
4. THE Study_Overlay SHALL audit Base_Specification acceptance criteria against source modules, tests, configuration, fixtures, and executable wiring.
5. THE Study_Overlay SHALL classify each audited behavior as implemented, partial, missing, unreachable, or dead code with evidence references.
6. THE Study_Overlay SHALL reconcile task completion markers and Property-Based-Test metadata with the actual test and implementation state.
7. THE Study_Overlay SHALL preserve Base Tasks 1–35 as complete and SHALL preserve Base Task 36 as in progress until its broad-suite exit condition passes.
8. THE Study_Overlay SHALL produce a Reconciliation_Report containing code traceability, test results, external prerequisites, synthetic-fixture limitations, placeholder release data, and missing application wiring.
9. IF an available unit, property, integration, or end-to-end test fails, THEN THE Study_Overlay SHALL record the Reconcile phase as blocked with each failing test identifier.
10. IF a test requires unavailable PostgreSQL, Podman, pinned images, or a scored Linux worker, THEN THE Study_Overlay SHALL record the test as externally blocked with the exact prerequisite.
11. WHEN the Reconcile phase exits, THE Study_Overlay SHALL require zero failures among available tests, valid Base and overlay spec formats, consistent task and PBT metadata, and a content-hashed Reconciliation_Report.

## Phase 2: Decide

### Requirement 2: Freeze study decisions and approved configuration

**User Story:** As a study designer, I want every policy decision resolved and frozen before real study execution, so that outcomes cannot influence the protocol.

#### Acceptance Criteria

1. THE Study_Overlay SHALL store exactly one Decision_Record for each Base_Specification Open Question numbered 1 through 112.
2. THE Study_Overlay SHALL reject a Decision_Ledger containing a duplicate, missing, or out-of-range question number.
3. THE Study_Overlay SHALL require every Decision_Record to contain a decision, rationale, evidence or source, affected configuration fields, and date.
4. THE Study_Overlay SHALL use the Base_Specification design's recommended default when a recommendation exists and the most conservative feasible option otherwise.
5. THE Study_Overlay SHALL define a Study_Profile that disables Participant, Arm, assignment, training, Effort_Proxy, Verifier_Invocation effort, and repair-time behavior.
6. THE Study_Overlay SHALL define the Track 6 metric set as broken, new, and removed Proof_Goals, Line_Class additions and deletions, and Specification_Hash changes.
7. THE Study_Overlay SHALL replace Sign_Off and Frozen_Specification approval for this Study_Profile with Automated_Specification_Check_Record approval and association.
8. THE Study_Overlay SHALL keep every other Gate and test in the Base_Specification enabled.
9. THE Study_Overlay SHALL define both Controlled_Condition and Out_Of_The_Box_Condition for every applicable Task, Tool, and Property_Level.
10. THE Study_Overlay SHALL define the exact corpus, Property_Levels, Solver_Sweeps, Track 5 mutations and seeds, Track 6 Change_Requests, performance policy, and reproduction policy.
11. THE Study_Overlay SHALL define headline results as fully automatic and SHALL forbid Interactive_Proof in the study corpus.
12. THE Study_Overlay SHALL forbid study-authored assume, trusted, unsafe, and unverified regions while permitting only adapter-declared axioms in pinned Tool or library code.
13. THE Study_Overlay SHALL declare cvc5 and Z3 as the initial controlled Solver candidates, subject to real compatibility probes.
14. THE Study_Overlay SHALL require the exact controlled Shared_Solver_Set to be the largest exact common subset of the candidates with at least one Solver.
15. THE Study_Overlay SHALL configure one Solver_Attempt per Solver and root Proof_Goal in each Solver_Sweep.
16. THE Study_Overlay SHALL configure pre-transformation root Proof_Goals as the common counting unit.
17. THE Study_Overlay SHALL configure sequential Solver attempts and exclusive native Linux timing workers for main-study timing.
18. THE Study_Overlay SHALL configure external Proof_Caches as cold and SHALL select one consistent committed-proof-state policy from real capability evidence.
19. THE Study_Overlay SHALL select the first fully verified automatic Reference_Solution commit for performance measurement.
20. THE Study_Overlay SHALL default Unverified_Baselines to plain Rust for algorithm and borrow Tasks and C for crypto and AoRTE components unless a Task records a justified alternative.
21. THE Study_Overlay SHALL configure each Track 5 base proof with 3 source identifier renames, 3 declaration reorders, 3 query symbol renames, 3 assertion shuffles, 5 Solver seeds per applicable Solver, and 1 alternative Solver version, yielding 18 configured mutations before not-applicable filtering.
22. THE Study_Overlay SHALL set provisional performance values to 30 measured repetitions and 5 warm-ups until Pilot evidence freezes replacements.
23. THE Study_Overlay SHALL configure the main reproduction sample as 10 percent of eligible Run_Records, rounded by the Analysis_Plan, with a minimum of 20 and maximum of 100.
24. THE Study_Overlay SHALL default analysis to descriptive distributions and paired effect sizes and SHALL permit inferential claims only when preregistered in the Analysis_Plan.
25. WHEN the Decide phase exits, THE Study_Overlay SHALL require 112 complete Decision_Records, zero proposed configuration values, schema validation success, and immutable hashes for the Decision_Ledger, Study_Profile, and Study_Configuration_Lock.

## Phase 3: Wire Up

### Requirement 3: Wire executable study services

**User Story:** As a study operator, I want a concrete application composition and reproducible services, so that commands operate on durable real services rather than test doubles.

#### Acceptance Criteria

1. THE Study_Overlay SHALL provide `scbench.study.app:create_services` as a concrete Application_Factory loadable through `SCBENCH_APPLICATION_FACTORY`.
2. THE Application_Factory SHALL compose the Results_Store, Raw_Artifact archive, configuration registry, corpus registry, worker client, orchestrator, Gates, metric derivation, reports, exports, integrity service, and reproduction service.
3. THE Study_Overlay SHALL provide reproducible PostgreSQL 18 and filesystem-or-S3 archive startup for development and study operation.
4. THE Study_Overlay SHALL apply every Results_Store and operations migration to a clean PostgreSQL 18 instance.
5. THE Study_Overlay SHALL execute a backup-and-restore smoke check that preserves record hashes, write sequences, Correction chains, artifact manifests, and object hashes.
6. THE Study_Overlay SHALL expose Linux Execution_Worker and macOS Controller diagnostics through the composed services.
7. THE Study_Overlay SHALL provide continuous-integration jobs for available unit and property tests and gated jobs for PostgreSQL, worker, container, and real-tool tests.
8. WHEN command smoke testing runs, THE Study_Overlay SHALL use the concrete Application_Factory and SHALL prohibit mock or fake service substitution.
9. WHEN the Wire Up phase exits, THE Study_Overlay SHALL require a clean setup to initialize services, submit, query, and cancel a harmless capability execution, persist and reload records, export records, restore a backup, and pass integrity checks.
10. IF a required service or worker is unavailable, THEN THE Study_Overlay SHALL record an exact blocking prerequisite and SHALL continue independent Wire Up checks.

## Phase 4: Real Tools

### Requirement 4: Pin and validate publicly retrievable real tools

**User Story:** As an independent reproducer, I want every Tool and dependency pinned from public inputs with real capability evidence, so that no synthetic fixture can stand in for study execution.

#### Acceptance Criteria

1. THE Study_Overlay SHALL evaluate GNATprove 16.2.0 from the Alire index and Creusot v0.16.0 as initial release candidates without treating either candidate as a successful pin before capability testing.
2. THE Study_Overlay SHALL record the Alire release version, Alire index commit, release tag commit, archive URL, archive hash, and retrieved-content hash used for each Tool.
3. THE Study_Overlay SHALL pin Why3, Why3find, Rust, GNAT, compilers, Solvers, Solver_Drivers, operating-system packages, image bases, image platforms, and build inputs by version and content identity.
4. THE Study_Overlay SHALL build content-hashed GNATprove and Creusot images and a shared Solver payload from the Release_Lock.
5. THE Study_Overlay SHALL capture golden fixtures from actual pinned binaries with command, environment, image, Tool, dependency, Solver, source, and artifact provenance.
6. THE Study_Overlay SHALL mark Real_Evidence with `pinned_binary_capture: true` and `capability_evidence: true` only after the corresponding real probe succeeds.
7. THE Study_Overlay SHALL update adapter behavior only from observed Real_Evidence of the pinned versions.
8. THE Study_Overlay SHALL produce a capability matrix covering execution, parsing, Solver identity, effective limits, source extraction, artifacts, cache isolation, sweeps, mutations, test builds, performance builds, and reproduction.
9. IF evidence is Synthetic_Evidence, THEN THE Study_Overlay SHALL reject the evidence from every Real Tools exit criterion and later study gate.
10. WHEN the Real Tools phase exits, THE Study_Overlay SHALL require both real adapters to execute minimal programs through the harness, real fixture and capability hashes to be stored, and both images to be reproducible from public inputs.
11. IF a release candidate or dependency is unavailable or incompatible, THEN THE Study_Overlay SHALL record the public retrieval or capability failure and SHALL evaluate another publicly retrievable candidate under a new Release_Lock.

## Phase 5: Vertical Slice

### Requirement 5: Prove the complete pipeline with binary search

**User Story:** As a study designer, I want one complete real binary-search slice before corpus expansion, so that the highest-risk integration failures are found early.

#### Acceptance Criteria

1. THE Study_Overlay SHALL implement T1-BINARY-SEARCH with numbered Neutral_Specification clauses, SPARK and Creusot Tool_Specifications, both Reference_Solutions, shared positive Test_Vectors, clause-targeted Negative_Mutants, Workload, and required Unverified_Baseline.
2. THE Study_Overlay SHALL run the automated specification check for T1-BINARY-SEARCH before verification cells execute.
3. THE Study_Overlay SHALL execute T1-BINARY-SEARCH with both Tools under both Experimental_Conditions.
4. THE Study_Overlay SHALL execute applicable tests, artifact collection, normalization, Gates, Solver_Sweeps, source and query mutations, control replay, performance, reports, exports, integrity checks, and reproduction for the vertical slice.
5. WHEN controlled alignment is attempted, THE Study_Overlay SHALL first attempt identical shared Solver binaries and effective limits for both Tools.
6. IF exact controlled alignment succeeds, THEN THE Study_Overlay SHALL label the Controlled_Condition cells as exact.
7. IF exact controlled alignment fails reproducibly, THEN THE Study_Overlay SHALL freeze one Controlled_Alignment_Deviation containing every failed attempt, observed limitation, closest alignment, scope, and hash.
8. WHILE a Controlled_Alignment_Deviation applies, THE Study_Overlay SHALL label results as deviated and SHALL partition them from exact-alignment results.
9. THE Study_Overlay SHALL prohibit a deviated result from being described as exact.
10. WHEN the Vertical Slice phase exits, THE Study_Overlay SHALL require all four Tool-by-condition verification cells to have terminal dispositions, both conditions to be represented in every applicable pipeline stage, and the reproduced sample to match recorded outcomes.
11. IF a vertical-slice dependency blocks one operation, THEN THE Study_Overlay SHALL record the blocked cell and SHALL continue every independent operation.

## Phase 6: Corpus

### Requirement 6: Build and freeze the exact study corpus

**User Story:** As an analyst, I want a fixed, fully evidenced corpus covering Tracks 1–7, so that the study matrix has stable and reviewable inputs.

#### Acceptance Criteria

1. THE Study_Overlay SHALL include Track 1 Tasks T1-BINARY-SEARCH, T1-INSERTION-SORT, T1-BINARY-HEAP, and T1-EUCLIDEAN-GCD.
2. THE Study_Overlay SHALL include Track 2 Tasks T2-LIST-REVERSE, T2-BST-INSERT, T2-MUTATE-WHILE-ITERATING, T2-RETURN-MUTABLE-REFERENCE, and T2-DOUBLY-LINKED-LIST.
3. THE Study_Overlay SHALL include Track 3 Tasks T3-FIELD-CARRY-NORMALIZE, T3-SHA256-ROUND, T3-CHACHA20-QUARTER-ROUND, and T3-BOUNDED-INTEGER-PARSE with AoRTE and functional-correctness Property_Levels.
4. THE Study_Overlay SHALL include Track 4 Tasks T4-MESSAGE-DECODER and T4-RING-BUFFER with AoRTE as the only Property_Level and 1,000-to-3,000 executable-line Reference_Solutions per Tool.
5. THE Study_Overlay SHALL define the Track 5 input set as T1-BINARY-SEARCH, T1-INSERTION-SORT, T2-LIST-REVERSE, T2-BST-INSERT, T3-SHA256-ROUND, T3-CHACHA20-QUARTER-ROUND, T4-MESSAGE-DECODER, and T4-RING-BUFFER under both Experimental_Conditions.
6. THE Study_Overlay SHALL define the Track 6 input set as T1-BINARY-SEARCH, T2-BST-INSERT, T3-BOUNDED-INTEGER-PARSE, and T4-RING-BUFFER.
7. THE Study_Overlay SHALL define exactly three ordered Change_Requests for each Track 6 Task and SHALL apply the same tool-neutral sequence to both Tools and both Experimental_Conditions.
8. THE Study_Overlay SHALL define the T1-BINARY-SEARCH changes as first-occurrence semantics, insertion-point result, and bounded-subrange search.
9. THE Study_Overlay SHALL define the T2-BST-INSERT changes as duplicate rejection, existing-value update, and a membership-query contract used by insertion.
10. THE Study_Overlay SHALL define the T3-BOUNDED-INTEGER-PARSE changes as leading-plus support, hexadecimal mode, and underscore separators with placement rules.
11. THE Study_Overlay SHALL define the T4-RING-BUFFER changes as peek, bulk enqueue, and configurable overwrite-on-full behavior.
12. THE Study_Overlay SHALL include Track 7 Tasks T7-BOUNDED-PRODUCER-CONSUMER-QUEUE and T7-SHARED-COUNTER.
13. THE Study_Overlay SHALL require every base Task to contain numbered neutral clauses, both Tool_Specifications, both Reference_Solutions or a terminal Expressibility disposition, shared Test_Vectors, clause-targeted Negative_Mutants, Workload, applicable Unverified_Baseline, mutation inputs, and Expressibility records.
14. THE Study_Overlay SHALL require a Clause_Map to cover every functional Neutral_Specification clause exactly once for each Tool representation.
15. THE Study_Overlay SHALL require shared positive Test_Vectors to pass both Reference_Solutions before corpus freeze.
16. THE Study_Overlay SHALL require at least one Negative_Mutant per mapped functional clause per Tool and SHALL require each mutant to be rejected at the expected clause or check.
17. IF a Tool cannot express a Task or clause, THEN THE Study_Overlay SHALL store not expressible or partially expressible with Tool-version, construct, rationale, evidence, and affected matrix cells.
18. WHEN an Automated_Specification_Check_Record passes, THE Study_Overlay SHALL freeze the hashes of the neutral, SPARK, and Creusot specifications, Clause_Map, Test_Vectors, and Negative_Mutants.
19. IF any required mapping, positive test, or applicable negative-mutant check fails, THEN THE Study_Overlay SHALL refuse an approving Automated_Specification_Check_Record.
20. WHEN the Corpus phase exits, THE Study_Overlay SHALL require every corpus schema to validate, every Task and Tool cell to have an approving automated check or terminal Expressibility disposition, and every corpus object to have a frozen content hash.

## Phase 7: Pilot

### Requirement 7: Execute the five-task Pilot and freeze study settings

**User Story:** As a study designer, I want a fixed Pilot to tune resource settings before the Main_Study, so that final settings are evidence-based and outcome-independent.

#### Acceptance Criteria

1. THE Study_Overlay SHALL define the Pilot Task set as T1-BINARY-SEARCH, T2-LIST-REVERSE, T3-CHACHA20-QUARTER-ROUND, T4-RING-BUFFER, and T7-SHARED-COUNTER.
2. THE Study_Overlay SHALL include both Property_Levels for T3-CHACHA20-QUARTER-ROUND and each applicable Property_Level for every other Pilot Task.
3. THE Study_Overlay SHALL plan both Tools and both Experimental_Conditions for every Pilot property cell, yielding 24 Pilot verification cells.
4. BEFORE Pilot execution starts, THE Study_Overlay SHALL store a provisional Run_Estimate_Record with logical-record count, Solver-attempt count, performance repetitions, expected CPU hours, expected wall hours, storage, assumptions, and configured parallelism.
5. THE Study_Overlay SHALL derive estimate counts from the frozen Pilot matrix, Solver_Sweeps, applicable Track 5 mutations and controls, performance variants, repetitions, and configured parallelism.
6. THE Study_Overlay SHALL execute Pilot Solver_Sweeps, stability operations, and performance operations where the Pilot Task and capability matrix make them applicable.
7. THE Study_Overlay SHALL keep every Pilot result out of Main_Study headline results.
8. WHEN Pilot execution completes, THE Study_Overlay SHALL use observed phase-duration, Solver-attempt, mutation, performance, and storage distributions to select final limits, repetitions, parallelism, mutation counts, and sample sizes.
9. WHEN Pilot execution completes, THE Study_Overlay SHALL store a recomputed final Run_Estimate_Record using observed p50 and p95 durations.
10. BEFORE Main_Study outcomes are read, THE Study_Overlay SHALL freeze the Study_Configuration_Lock and Analysis_Plan with content hashes.
11. WHEN the Pilot phase exits, THE Study_Overlay SHALL require all 24 Pilot verification cells and every applicable Pilot operation to have terminal dispositions, the budget table to be complete, zero proposed configuration values, and immutable Study_Configuration_Lock and Analysis_Plan hashes.
12. IF a Pilot cell is blocked by a recorded dependency, THEN THE Study_Overlay SHALL continue independent Pilot cells and SHALL require a terminal dependency disposition before phase exit.

## Phase 8: Main Study

### Requirement 8: Execute and complete the frozen Main_Study matrix

**User Story:** As a study operator, I want a resumable and accountable Main_Study batch, so that interruptions and unsupported cells do not hide incomplete work.

#### Acceptance Criteria

1. THE Study_Overlay SHALL generate an immutable Study_Matrix covering every planned Task, Tool, Experimental_Condition, Property_Level, Solver_Sweep, Track 5 stability, Track 6 maintenance, performance, and reproduction operation.
2. THE Study_Overlay SHALL generate a content-hashed Batch_Manifest containing each cell's dependencies, idempotency key, required capability, and execution priority.
3. BEFORE Main_Study execution starts, THE Study_Overlay SHALL store an exact Run_Estimate_Record containing logical Run and Performance_Record counts, Solver-attempt counts, performance repetitions, expected CPU hours, expected wall hours, storage, p50 and p95 assumptions, and parallelism.
4. THE Study_Overlay SHALL require an immutable operator-approval record referencing the exact Run_Estimate_Record, Batch_Manifest, Study_Configuration_Lock, and Analysis_Plan before Main_Study process execution.
5. THE Study_Overlay SHALL execute batch cells idempotently and SHALL associate repeated compatible submissions with one cell execution identity.
6. WHEN an execution retry is authorized, THE Study_Overlay SHALL store the retry as a new Run and SHALL preserve the earlier Run.
7. WHEN execution is interrupted, THE Study_Overlay SHALL reconcile by Worker_Execution_ID and Execution_Plan hash before dispatching replacement work.
8. IF a cell dependency is unresolved, THEN THE Study_Overlay SHALL record the cell as blocked and SHALL continue every independent ready cell.
9. IF a dependency terminates as unsupported or not applicable, THEN THE Study_Overlay SHALL convert each dependent blocked cell to exactly one terminal dependency disposition with evidence.
10. THE Study_Overlay SHALL execute base verification and Solver_Sweeps for every applicable base property cell.
11. THE Study_Overlay SHALL execute configured Track 5 source/query mutations, Solver seeds, alternative Solver versions, and control replays for every applicable base proof.
12. THE Study_Overlay SHALL execute the three ordered Change_Requests for each Track 6 Task, Tool, and Experimental_Condition and SHALL collect only the Study_Profile's maintenance metrics.
13. THE Study_Overlay SHALL execute all applicable performance variants and repetitions on timing-comparable workers.
14. THE Completion_Ledger SHALL map every frozen Study_Matrix_Cell to exactly one valid immutable result or one terminal Cell_Disposition.
15. IF a Study_Matrix_Cell has unknown, missing, pending, or nonterminal blocked status, THEN THE Study_Overlay SHALL report Main_Study completion as false.
16. WHEN the Main Study phase exits, THE Study_Overlay SHALL require 100 percent matrix disposition coverage, zero unknown or pending cells, successful record and artifact integrity checks, and an immutable Completion_Ledger hash.

## Phase 9: Analyze

### Requirement 9: Produce locked analysis, reports, exports, and reproduction package

**User Story:** As an independent reviewer, I want complete partitioned outputs and a reproducible evidence package, so that every conclusion can be traced and checked.

#### Acceptance Criteria

1. BEFORE any Main_Study outcome is inspected for analysis, THE Study_Overlay SHALL lock the Analysis_Plan.
2. THE Analysis_Plan SHALL define selection, exclusions, units of observation, condition and property partitions, alignment partitions, descriptive distributions, paired effect sizes, and any preregistered inferential analyses.
3. THE Study_Overlay SHALL produce a report for every Track and SHALL separate every Experimental_Condition, Property_Level, and Alignment_Class required by the Study_Matrix.
4. THE Study_Overlay SHALL report Expressibility values, terminal Cell_Dispositions, Gate exclusions, unavailable values, and population denominators next to study results.
5. THE Study_Overlay SHALL label exact and deviated controlled results visibly and SHALL prohibit pooled statistics across Alignment_Classes.
6. THE Study_Overlay SHALL report threats to validity covering absent independent specification review, Reference_Solution bias, Tool and version differences, Why3 and Solver_Driver differences, hardware and virtualization, corpus size, and terminal outcomes.
7. THE Study_Overlay SHALL produce versioned CSV and JSON exports, report files, and one content-hashed artifact manifest covering every exported record and required Raw_Artifact.
8. THE Study_Overlay SHALL select a deterministic stratified reproduction sample equal to 10 percent of eligible Run_Records subject to a minimum of 20 and maximum of 100.
9. THE Study_Overlay SHALL stratify the reproduction sample across both Tools, both Experimental_Conditions, every Track, and every available terminal outcome class.
10. IF a requested stratum has no eligible Run_Record, THEN THE Study_Overlay SHALL record the absent stratum and SHALL allocate remaining sample positions deterministically among available strata.
11. THE Study_Overlay SHALL reproduce every selected Run_Record and SHALL store outcome, per-goal, timing-comparability, and dependency comparisons.
12. THE Reproduction_Package SHALL contain source snapshots, Study_Profile, Decision_Ledger, Study_Configuration_Lock, Analysis_Plan, Release_Lock, image and public retrieval metadata, commands, schemas, Batch_Manifest, Completion_Ledger, result IDs, reports, exports, artifact manifests, and reproduction comparisons.
13. THE Reproduction_Package SHALL verify every contained or referenced content hash before publication.
14. WHEN the Analyze phase exits, THE Study_Overlay SHALL require every report, export, manifest, and package object to exist and verify, every selected reproduction to have a comparison, and the completion statement to enumerate every Cell_Disposition in the Completion_Ledger.
15. IF an analysis input or package object is missing or fails integrity verification, THEN THE Study_Overlay SHALL publish no final completion claim and SHALL record the failed object and dependency.
