# Implementation Plan: Execute SPARK/Creusot Study

## Overview

This plan implements and executes the `execute-spark-creusot-study` overlay in Python under `src/scbench/study/`, using the existing `scbench` services rather than redesigning them. Tasks are ordered by dependency and execution risk. Real release and capability work appears before corpus expansion because it can invalidate assumptions about tool commands, artifacts, shared Solvers, and proof-state behavior.

Every task is required. A task that needs unavailable real infrastructure must append the exact blocked prerequisite, continue independent work, and remain incomplete until its done condition is genuinely met. Synthetic fixtures and fake adapters may test code but cannot satisfy phase gates or study cells. Targeted tests run after ordinary subtasks; broad suites run only at explicit phase checkpoints.

## Tasks

- [x] 1. Reconcile the current harness and Base_Specification
  - [x] 1.1 Record the verified repository baseline
    - Store the 432 collected, 410 passed, 21 external-prerequisite skipped, and 1 failed baseline with command, environment, timestamp, and output artifact references.
    - Confirm Base Tasks 1–35 complete and Task 36 in progress; confirm the absent concrete application factory, placeholder release manifest, synthetic fixture flags, and absent real benchmark programs.
    - **Done:** a content-hashed baseline record reproduces every supplied current-state fact without changing the base spec or git history.
    - _Requirements: 1.1, 1.2, 1.7, 1.8_

  - [x] 1.2 Fix the Property 45 empty-Arm regression
    - Update `scbench.reports.builder` so an Arm with no Runs emits count zero, unavailable statistics, and the expected empty `SharedAxisPlot`.
    - Add a focused regression test in `tests/property/test_report_distributions.py` and run that file plus directly affected report tests.
    - **Done:** the formerly failing property test passes and the empty-Arm row remains schema-valid.
    - _Requirements: 1.3, 1.9_

  - [x] 1.3 Audit requirement-to-code traceability
    - Implement or run a reconciliation audit over the Base requirements, source modules, tests, fixture metadata, task markers, and runtime wiring.
    - Classify each criterion as implemented, partial, missing, unreachable, or dead code with file/record evidence.
    - **Done:** every audited criterion has exactly one classification and evidence; no unclassified criterion remains.
    - _Requirements: 1.4, 1.5_

  - [x] 1.4 Reconcile task and PBT metadata
    - Correct stale task markers, PBT status metadata, or test annotations found by the audit without changing scientific behavior.
    - Run affected metadata/spec validation and property tests.
    - **Done:** task markers, property numbers, test comments, and actual implementation/test state agree.
    - _Requirements: 1.6, 1.7_

  - [x] 1.5 Generate the Reconciliation_Report
    - Write the report to the study artifact area with current tests, traceability classifications, synthetic-fixture limitations, external prerequisites, missing wiring, and hashes.
    - **Done:** report schema validates and every baseline/audit finding is linked.
    - _Requirements: 1.8, 1.10_

  - [x] 1.6 Evaluate the Reconcile exit gate
    - Run all currently available unit/property/integration/e2e tests; classify unavailable PostgreSQL, Podman, pinned-image, and scored-Linux tests as skips, never passes.
    - Validate the base and new spec documents and append a `PhaseGateRecord`.
    - **Done:** zero available failures, consistent metadata, valid formats, and a passing Reconcile gate; otherwise the gate remains blocked with exact failures.
    - _Requirements: 1.2, 1.9, 1.10, 1.11_

- [x] 2. Implement Study_Profile overrides and resolve all decisions
  - [x] 2.1 Implement study data models and profile projection
    - Add `StudyProfile`, `DecisionRecord`, `StudyConfigurationLock`, and profile-aware Gate/report/maintenance projections under `src/scbench/study/`.
    - Disable only participant/Arm/assignment/training/effort and repair-time behavior; preserve all other Gates.
    - Add unit and Property 2 tests.
    - **Done:** registry-difference tests prove only the declared behavior is disabled.
    - _Requirements: 2.5, 2.6, 2.7, 2.8_

  - [x] 2.2 Implement `DecisionLedgerService`
    - Validate exactly questions 1–112, uniqueness, required fields, evidence URLs/refs, affected paths, dates, and absence of proposed/TBD values.
    - Add Property 1 and malformed-ledger tests.
    - **Done:** ledgers with any gap, duplicate, empty field, or proposed value are rejected with complete diagnostics.
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 2.3 Author all 112 Decision_Records
    - Expand the grouped design policy into one dated record per Base Open Question.
    - Cite the Base design recommendation or conservative rationale and exact configuration fields for every record.
    - **Done:** the immutable ledger covers 1–112 exactly once and validates through `DecisionLedgerService`.
    - _Requirements: 2.1, 2.3, 2.4_

  - [x] 2.4 Implement `StudyConfigBuilder`
    - Overlay the Study_Profile and Decision_Ledger on the base configuration without mutating base records.
    - Encode both conditions, property levels, cvc5/Z3 candidate policy, automatic-only proofs, cache/proof-state policy, mutation counts, performance defaults, and reproduction sampling.
    - Add lock determinism and approval tests.
    - **Done:** canonical lock generation is deterministic and no `Approvable` field remains proposed.
    - _Requirements: 2.9–2.24_

  - [x] 2.5 Validate profile integration with existing Gates and reports
    - Run targeted pre-start, Gate, metric, Track 6, report, and export tests using the new profile.
    - **Done:** disabled dimensions are not required, all non-overridden Gate tests still pass, and Track 6 output contains only the selected maintenance fields.
    - _Requirements: 2.5–2.8_

  - [x] 2.6 Evaluate the Decide exit gate
    - Freeze Decision_Ledger, Study_Profile, and provisional Study_Configuration_Lock; append hashes and a `PhaseGateRecord`.
    - **Done:** exactly 112 approved decisions, schema-valid configuration, zero proposed values, and all three immutable hashes exist; otherwise remain blocked.
    - _Requirements: 2.25_

- [x] 3. Wire the concrete study application and durable services
  - [x] 3.1 Implement `scbench.study.app:create_services`
    - Compose existing Results_Store, archive, registries, worker client, orchestrator, Gates, metrics, reports, exports, integrity, and reproduction services plus the new study services.
    - Register it as the documented `SCBENCH_APPLICATION_FACTORY` value.
    - Add import, interface-resolution, and no-test-double smoke tests.
    - **Done:** every required interface resolves from one factory invocation.
    - _Requirements: 3.1, 3.2, 3.8_

  - [x] 3.2 Add PostgreSQL 18 and archive service composition
    - Add Docker/Podman Compose definitions for PostgreSQL 18 and filesystem archive, with an S3-compatible profile, health checks, volumes, and nonsecret environment references.
    - Add reproducible start/stop/init commands to the study CLI.
    - **Done:** a clean service stack becomes healthy and reports expected versions and endpoint identities.
    - _Requirements: 3.3_

  - [x] 3.3 Apply and verify migrations
    - Run immutable Results_Store and mutable operations migrations on a clean database through the concrete factory.
    - Verify privileges, sequence behavior, idempotency constraints, and schema version.
    - **Done:** all PostgreSQL integration tests pass on PostgreSQL 18.
    - _Requirements: 3.4_

  - [x] 3.4 Implement backup/restore and persistence smoke
    - Create records and artifacts, back up services, restore into a clean composition, and compare record hashes, sequences, Correction chains, manifests, and object hashes.
    - **Done:** restored integrity output matches the source and no required object is missing.
    - _Requirements: 3.5_

  - [x] 3.5 Wire worker and Controller diagnostics
    - Expose existing Linux worker and macOS Controller diagnostic results through the concrete factory and study CLI.
    - Add a harmless capability-run submit/status/cancel path.
    - **Done:** diagnostics and capability lifecycle use real composed services and persist/reload records.
    - _Requirements: 3.6, 3.9_

  - [x] 3.6 Add continuous-integration workflows
    - Add unit/property jobs and gated PostgreSQL, worker, container, and real-tool jobs with exact prerequisite skip reasons.
    - **Done:** workflow validation passes and no gated skip is reported as success evidence for a phase gate.
    - _Requirements: 3.7, 3.10_

  - [x] 3.7 Evaluate the Wire Up exit gate
    - From clean services run initialize, harmless capability submit/query/cancel, persistence reload, export, backup/restore, and integrity commands using `scbench.study.app:create_services`.
    - **Done:** all checks pass with real service identities; unavailable dependencies remain exact blocked records and the phase remains blocked until resolved.
    - _Requirements: 3.8, 3.9, 3.10_

- [x] 4. Pin, build, and probe real public tools
  - [x] 4.1 Implement `ToolReleaseManager` and `ReleaseLock`
    - Resolve public URLs, publisher hashes, full tag/index commits, dependency graph, image bases, compilers, Why3/Why3find, Solvers, drivers, and platform identities.
    - Add lock-completeness, hash-mismatch, and candidate-fallback tests.
    - **Done:** incomplete or mismatched locks are rejected and every reachable dependency has a content identity.
    - _Requirements: 4.1, 4.2, 4.3, 4.11_

  - [x] 4.2 Verify initial public candidates
    - Retrieve Alire v2.1.1 metadata, the stable-index GNATprove 16.2.0 entry and Linux archives, and the Creusot v0.16.0 tag through public sources.
    - Verify publisher and locally computed hashes and record full commits; never mark a candidate successful before capabilities pass.
    - **Done:** retrieval records contain expected/observed hashes and full public provenance, or immutable terminal failure evidence.
    - _Requirements: 4.1, 4.2, 4.11_

  - [x] 4.3 Build pinned Tool images and shared Solver payload
    - Build platform-specific GNATprove and Creusot images and a shared cvc5/Z3 candidate payload from the ReleaseLock.
    - Rebuild from a clean cache and compare input closure and resulting manifests.
    - **Done:** reproducible build records and image/platform hashes exist, or exact reproducibility blockers are recorded.
    - _Requirements: 4.3, 4.4_

  - [x] 4.4 Capture real golden fixtures
    - Execute actual pinned binaries for success, failure, timeout, cache, split, sweep, source-analysis, test, mutation, and artifact scenarios.
    - Set `pinned_binary_capture` and `capability_evidence` only from successful real probes; retain synthetic fixtures solely for parser tests.
    - Add Property 3 provenance tests.
    - **Done:** fixture manifests link commands, inputs, outputs, images, Tools, Solvers, and hashes.
    - _Requirements: 4.5, 4.6, 4.7, 4.9_

  - [x] 4.5 Update adapters from observed behavior
    - Change manifests/parsers/commands only where real fixtures demonstrate the pinned behavior; add regression fixtures for every change.
    - Run targeted adapter golden and container tests.
    - **Done:** each updated behavior cites Real_Evidence and all directly affected tests pass.
    - _Requirements: 4.7, 4.8_

  - [x] 4.6 Build and execute the real capability matrix
    - Probe execution, parsing, Solver identity, limits, extraction, artifacts, cache isolation, sweeps, mutations, test/performance builds, and reproduction for both adapters.
    - **Done:** every capability has one real pass/fail/unsupported result and evidence; no synthetic result counts.
    - _Requirements: 4.8, 4.9_

  - [x] 4.7 Evaluate the Real Tools exit gate
    - Run minimal Ada and Rust programs through the concrete factory and authenticated Linux worker using the pinned images.
    - **Done:** both programs execute and produce real immutable evidence, fixtures/capabilities are frozen, and images are publicly rebuildable; otherwise the phase remains blocked with exact candidate/capability reasons.
    - _Requirements: 4.10, 4.11_

- [x] 5. Build and execute the binary-search vertical slice
  - [x] 5.1 Implement automated specification models and checker
    - Add `ClauseMap`, `NegativeMutant`, `AutomatedSpecificationCheckRecord`, association adapter, and the real-evidence approval predicate.
    - Add Properties 5 and 6.14/6.19-focused tests.
    - **Done:** approval occurs only for total mappings, passing shared tests, expected real mutant rejection, and complete frozen hashes.
    - _Requirements: 5.2, 6.14–6.19_

  - [x] 5.2 Create the complete T1-BINARY-SEARCH Task
    - Write numbered neutral clauses, SPARK `.ads/.adb` project, Creusot `Cargo.toml` and Rust code, shared tests, one negative mutant per functional clause per Tool, workload, plain-Rust baseline, and expressibility records.
    - **Done:** both implementations build with real Tools, corpus schema validates, and no placeholder file remains.
    - _Requirements: 5.1_

  - [x] 5.3 Pass and freeze the binary-search automated check
    - Execute positive vectors and every negative mutant through real pinned adapters; freeze all input/result hashes.
    - **Done:** an approving record exists or affected cells have terminal real Expressibility dispositions; synthetic evidence is rejected.
    - _Requirements: 5.2, 6.18, 6.19_

  - [x] 5.4 Implement and test controlled alignment negotiation
    - Attempt exact cvc5+Z3, then the largest exact common nonempty subset; record executable/closure/driver/effective-limit evidence.
    - Implement `ControlledAlignmentDeviation` and exact/deviated report partitioning; add Property 4 tests.
    - **Done:** negotiation produces exact alignment or a frozen reproducible deviation and no mixed aggregate passes validation.
    - _Requirements: 5.5–5.9_

  - [x] 5.5 Execute all four verification cells
    - Run both Tools under Controlled and Out_Of_The_Box conditions with tests, artifacts, normalization, and all Gates.
    - **Done:** every Tool×condition cell has a valid Run or one allowed terminal disposition.
    - _Requirements: 5.3, 5.10_

  - [x] 5.6 Execute the full vertical pipeline
    - Run Solver Sweeps, source/query mutations, control replay, performance, report/export, integrity, and one reproduction under both applicable conditions.
    - **Done:** all applicable stages have immutable records and the reproduction matches outcomes.
    - _Requirements: 5.4, 5.10_

  - [x] 5.7 Evaluate the Vertical Slice exit gate
    - Verify four terminal verification cells, condition representation in every applicable stage, alignment labels, integrity, and reproduction.
    - **Done:** gate passes; otherwise record blocked dependencies and continue only independent corpus preparation.
    - _Requirements: 5.10, 5.11_

- [ ] 6. Build the exact corpus with real programs and evidence
  - [x] 6.1 Build remaining Track 1 Tasks
    - Implement T1-INSERTION-SORT, T1-BINARY-HEAP, and T1-EUCLIDEAN-GCD with all required neutral/spec/reference/test/mutant/workload/baseline/expressibility artifacts.
    - Run targeted real builds, positive tests, and schema validation.
    - **Done:** each Task has nonplaceholder Ada and Cargo projects and a complete hash manifest.
    - _Requirements: 6.1, 6.13–6.16_

  - [ ] 6.2 Build Track 2 Tasks
    - Implement all five stable IDs with ownership/borrow-focused neutral clauses, both real reference solutions where expressible, shared tests, negative mutants, workloads, plain-Rust baselines, and evidence-backed Expressibility judgments.
    - **Done:** each Tool side builds/checks or has one terminal real Expressibility disposition.
    - _Requirements: 6.2, 6.13–6.17_

  - [ ] 6.3 Build Track 3 Tasks
    - Implement all four stable IDs with distinct AoRTE and functional-correctness specifications/runs, shared edge vectors, clause mutants, workloads, and C baselines unless justified otherwise.
    - **Done:** eight task-property definitions validate and both Tool sides have real code or terminal dispositions.
    - _Requirements: 6.3, 6.13–6.17_

  - [ ] 6.4 Build Track 4 Tasks
    - Implement 1–3 KLOC T4-MESSAGE-DECODER and T4-RING-BUFFER Reference_Solutions per Tool, AoRTE specs, shared malformed-input vectors, clause mutants, workloads, and C baselines.
    - **Done:** measured executable-line counts are within bounds and all artifacts validate.
    - _Requirements: 6.4, 6.13–6.17_

  - [ ] 6.5 Build Track 7 Tasks
    - Implement bounded producer-consumer queue and shared counter neutral concurrency clauses, pinned execution profiles/schedules, Tool specs/reference solutions where expressible, deterministic safety vectors, mutants, workloads, and expressibility evidence.
    - **Done:** each Tool side has validated real artifacts or one terminal Expressibility disposition.
    - _Requirements: 6.12–6.17_

  - [x] 6.6 Create Track 5 and Track 6 source plans
    - Freeze the exact eight-task stability set and four-task maintenance set.
    - Implement all 12 concrete Change_Request patches with updated clauses, maps, tests, mutants, and workloads as applicable.
    - Add Properties 6 and 7 tests.
    - **Done:** exact-set and ordered-series validators pass for both Tools and conditions.
    - _Requirements: 6.5–6.11_

  - [ ] 6.7 Validate all corpus manifests
    - Run corpus schema, path portability, build-policy, baseline, workload, line-count, and stable-hash checks.
    - **Done:** every Task version has a complete manifest and no placeholder, unresolved path, or missing required artifact remains.
    - _Requirements: 6.13, 6.20_

- [ ] 7. Run automated checks and freeze the corpus
  - [ ] 7.1 Execute shared positive tests and negative mutants
    - Run both Reference_Solutions and every applicable clause mutant using Real_Evidence and cold automatic proofs.
    - **Done:** every functional clause has pass/rejection evidence or affected Tool cells have terminal Expressibility dispositions.
    - _Requirements: 6.14–6.19_

  - [ ] 7.2 Freeze automated check records and corpus hashes
    - Store approved records with neutral/SPARK/Creusot/map/test/mutant/result hashes and ReleaseLock association.
    - **Done:** every corpus Task/Tool pair resolves to an approving association or one terminal Expressibility disposition.
    - _Requirements: 6.17–6.19_

  - [ ] 7.3 Evaluate the Corpus exit gate
    - Validate exact Track sets, Track 4 size, property levels, all schemas, automated records, dispositions, and manifests.
    - **Done:** all corpus cells are frozen and the gate passes; failed checks remain blocked without fabricated approval.
    - _Requirements: 6.20_

- [ ] 8. Finalize stability, maintenance, and matrix planning
  - [ ] 8.1 Implement exact Track 5 mutation expansion
    - Plan 3 identifier renames, 3 declaration reorders, 3 query renames, 3 assertion shuffles, 5 seed-change runs, and 1 alternate-version run per base proof plus reusable controls.
    - Add mutation cardinality and Property 8 formula tests.
    - **Done:** each applicable base proof has exactly 18 mutation cells before not-applicable filtering.
    - _Requirements: 2.21, 8.1, 8.11_

  - [ ] 8.2 Validate Track 6 series execution plans
    - Expand each of 12 changes to both Tools, conditions, post-change and repaired commits; project metrics through Study_Profile.
    - **Done:** expansion yields 96 fully applicable maintenance Runs and no elapsed-time/invocation metric field.
    - _Requirements: 2.6, 6.7–6.11, 8.12_

  - [ ] 8.3 Implement `StudyMatrixPlanner`, `BatchManifest`, and estimates
    - Generate deterministic cell IDs, dependencies, capabilities, priorities, idempotency keys, and formulas; add Properties 8, 9, 11–13 tests.
    - **Done:** input reordering preserves matrix/manifest hashes and independent reference expansion agrees.
    - _Requirements: 7.3–7.5, 8.1–8.3, 8.14, 8.15_

  - [ ] 8.4 Generate and validate the provisional Main matrix
    - Confirm 84 verification, up to 84 sweeps, 576 mutations, 32 controls, 96 maintenance, and 136 performance records for the fully applicable planning case, totaling 1008.
    - **Done:** all cells are represented even when expected to terminate without process execution.
    - _Requirements: 8.1, 8.3_

- [ ] 9. Execute the fixed Pilot and freeze final protocol
  - [ ] 9.1 Generate the exact Pilot matrix
    - Include the five required Tasks, both Tools, both conditions, both ChaCha property levels, and applicable other levels.
    - Add Property 9 tests.
    - **Done:** matrix contains exactly 24 verification cells plus dependency-linked applicable operations.
    - _Requirements: 7.1–7.3_

  - [ ] 9.2 Calculate and store the provisional Pilot estimate
    - Compute logical Runs, attempts, repetitions, p50/p95 planning bounds, CPU/wall hours, storage, assumptions, and parallelism before dispatch.
    - **Done:** formula recalculation equals every stored count and operator can inspect the estimate artifact.
    - _Requirements: 7.4, 7.5_

  - [ ] 9.3 Execute Pilot verification and sweeps
    - Run all 24 verification cells and applicable Solver Sweeps through the real service composition.
    - **Done:** every cell has a valid result or allowed terminal disposition and Pilot flags exclude it from Main headlines.
    - _Requirements: 7.3, 7.6, 7.7_

  - [ ] 9.4 Execute Pilot stability and performance
    - Run applicable Track 5 mutations/controls and performance variants with provisional N=30 and 5 warm-ups.
    - **Done:** operations have terminal dispositions and observed duration/attempt/storage/repetition distributions.
    - _Requirements: 7.6, 7.8_

  - [ ] 9.5 Tune and freeze final Study_Configuration and Analysis_Plan
    - Apply the preregistered tuning rules to observed p50/p95 distributions; freeze limits, repetitions, parallelism, mutation/sample counts, descriptive/paired analyses, and reproduction policy before Main outcome access.
    - Add Property 10 and plan-immutability tests.
    - **Done:** no proposed fields remain and both locks have immutable hashes/timestamps before Main execution.
    - _Requirements: 7.8–7.10, 9.1, 9.2_

  - [ ] 9.6 Evaluate the Pilot exit gate
    - Recompute the final run/hour/storage estimate, verify all Pilot terminal dispositions and Pilot exclusion, and append the gate record.
    - **Done:** Pilot gate passes with complete budget table and frozen hashes; dependency-blocked cells have terminal reasons.
    - _Requirements: 7.9–7.12_

- [ ] 10. Freeze the final Main estimate and operator approval
  - [ ] 10.1 Regenerate the final Study_Matrix and Batch_Manifest
    - Use frozen corpus, capabilities, Study_Configuration, and Analysis_Plan; verify deterministic hashes and complete dependency graph.
    - **Done:** matrix/manifest hashes are stable and every planned operation has a cell.
    - _Requirements: 8.1, 8.2_

  - [ ] 10.2 Compute exact Main cost and storage estimates
    - Store exact logical counts, Solver attempts, performance repetitions, p50/p95 CPU and wall hours, storage, and parallelism from Pilot observations.
    - **Done:** an independent formula implementation reproduces all fields and the 1008 fully applicable planning count is explained against actual applicability.
    - _Requirements: 8.3_

  - [ ] 10.3 Record operator approval
    - Create an immutable approval referencing exact estimate, matrix, manifest, Study_Configuration, ReleaseLock, corpus hash, and AnalysisPlan.
    - **Done:** pre-start tests prove Main processes cannot launch with absent or mismatched approval.
    - _Requirements: 8.4, 9.1_

- [ ] 11. Execute the resumable Main Study batches
  - [ ] 11.1 Implement and validate `BatchExecutor` and `CompletionLedger`
    - Add persisted ready/blocked/running/terminal states, dependency propagation, idempotent submissions, retry-as-new-Run, and worker reconciliation.
    - Add Properties 11–13 and blocked-continuation tests.
    - **Done:** generated state-machine tests preserve one effective terminal disposition per cell and continue independent work.
    - _Requirements: 8.5–8.9, 8.14, 8.15_

  - [ ] 11.2 Run base verification and Solver Sweep batches
    - Execute every applicable Task/Tool/condition/property verification and sweep cell with progress exports.
    - **Done:** all such cells have valid records or terminal dispositions; missing/unknown is zero for this batch.
    - _Requirements: 8.10_

  - [ ] 11.3 Run Track 5 stability batches
    - Execute all configured source/query/seed/version mutations and controls, respecting not-applicable capabilities and exact/deviated partitions.
    - **Done:** every stability cell is terminal and control dependencies are explicit.
    - _Requirements: 8.11_

  - [ ] 11.4 Run Track 6 maintenance batches
    - Execute all three changes in order for each Task, Tool, and condition; collect broken/new/removed goals, line diffs, and Specification_Hash changes only.
    - **Done:** every maintenance cell is terminal and both Tools used identical change versions.
    - _Requirements: 8.12_

  - [ ] 11.5 Run performance batches
    - Execute all applicable variants and final repetitions on timing-comparable native Linux workers with exclusive reservations.
    - **Done:** every performance cell has a valid PerformanceRecord or terminal disposition, with output checks and comparability evidence.
    - _Requirements: 8.13_

- [ ] 12. Close the Main Study matrix and verify integrity
  - [ ] 12.1 Complete the matrix and dependency dispositions
    - Resolve all remaining blocked cells from terminal dependencies; reject conflicting dispositions; generate the effective CompletionLedger.
    - **Done:** 100 percent of frozen cells has exactly one terminal value and unknown/pending/nonterminal blocked counts are zero.
    - _Requirements: 8.9, 8.14, 8.15_

  - [ ] 12.2 Evaluate the Main Study exit gate
    - Run full record, sequence, reference, manifest, artifact, and transported-object integrity checks and freeze the CompletionLedger hash.
    - **Done:** integrity passes and the Main gate is passed; otherwise no analysis completion claim is permitted.
    - _Requirements: 8.16_

- [ ] 13. Analyze and publish reports and exports
  - [ ] 13.1 Implement Study_Profile analysis projections and partitions
    - Add condition/property/alignment/configuration/worker partitions, terminal-disposition denominators, and automated-check associations to existing report builders.
    - Add Properties 14 and 15 tests.
    - **Done:** mixed partitions are split or rejected and Pilot records never enter Main headlines.
    - _Requirements: 9.2–9.5_

  - [ ] 13.2 Generate all Track reports
    - Produce Track 1–7 reports with descriptive distributions, preregistered paired effect sizes, expressibility, exclusions, terminal outcomes, and alignment labels.
    - Include threats covering automated-not-independent review, Reference_Solution bias, Tool/Why3/driver versions, hardware/virtualization, corpus size, and terminal outcomes.
    - **Done:** every planned report section exists and reconciles to CompletionLedger counts.
    - _Requirements: 9.3–9.6_

  - [ ] 13.3 Generate CSV/JSON exports and artifact manifests
    - Use existing atomic exporter and archive manifest services for all required records/detail objects.
    - **Done:** both formats pass schema round trips and fieldwise checks; manifest covers every required raw artifact and report input.
    - _Requirements: 9.7_

  - [ ] 13.4 Evaluate the analysis-output gate
    - Verify locked-plan compliance, partitioning, denominators, threats, exports, and hashes.
    - **Done:** outputs pass or the gate remains blocked with exact missing/corrupt object evidence.
    - _Requirements: 9.14, 9.15_

- [ ] 14. Reproduce a stratified sample and build the package
  - [ ] 14.1 Implement deterministic stratified sampling
    - Hash the eligible population with AnalysisPlan identity; apply 10%, minimum 20, maximum 100 and available-population cap; stratify across Tool, condition, Track, and available terminal outcome classes.
    - Record empty strata and deterministic reallocation.
    - Add Property 16 tests.
    - **Done:** repeated sampling returns identical IDs and satisfies all feasible strata.
    - _Requirements: 9.8–9.10_

  - [ ] 14.2 Reproduce the selected sample
    - Execute each selected reproduction from recorded dependencies and store outcome, per-goal, worker/timing-comparability, and missing-dependency comparisons.
    - **Done:** every selected Run has one terminal reproduction comparison.
    - _Requirements: 9.11_

  - [ ] 14.3 Implement and build `ReproductionPackager`
    - Package or reference sources, locks, public retrieval metadata, image identities, commands, schemas, matrix/manifest/ledger, reports, exports, artifacts, and comparisons.
    - Add Property 17 corruption/completeness tests.
    - **Done:** manifest contains every required role and resolves every internal/external object.
    - _Requirements: 9.12, 9.13_

  - [ ] 14.4 Verify and publish the Reproduction_Package
    - Rehash every included object, verify external expected/observed identities, and run package reconstruction smoke commands.
    - **Done:** integrity passes and package publication is atomic; any failure prevents publication and final completion.
    - _Requirements: 9.13, 9.15_

- [ ] 15. Complete the study
  - [ ] 15.1 Evaluate the Analyze exit gate
    - Verify every required report/export/manifest/package object and every sample comparison; generate the completion statement enumerating all Cell_Disposition counts.
    - Add Property 18 phase-gate tests.
    - **Done:** Analyze gate passes with no missing or corrupt object and no unreported matrix disposition.
    - _Requirements: 9.14, 9.15_

  - [ ] 15.2 Final study completion checkpoint
    - Run the complete available unit, property, PostgreSQL, worker, container, real-tool, vertical-slice, corpus, Pilot, Main, report/export, integrity, and reproduction-package suites.
    - Record exact infrastructure skips; a skipped required scientific prerequisite keeps completion blocked.
    - **Done:** all phase gates are passed, all required scientific tests executed rather than skipped, CompletionLedger is complete, final hashes verify, and the study is declared complete without modifying the base spec or git history.
    - _Requirements: 1.11, 2.25, 3.9, 4.10, 5.10, 6.20, 7.11, 8.16, 9.14_

## Notes

- All tasks and test tasks are required.
- Targeted tests follow ordinary code changes. Broad suites run at phase exit gates and the final checkpoint.
- A blocked real-infrastructure task records exact dependency evidence and remains incomplete; independent tasks continue.
- Fake adapters and synthetic fixtures never satisfy scientific done conditions.
- The base `spark-creusot-controlled-benchmark` spec is a normative dependency and is not edited by this plan.
- Main timing uses exclusive timing-comparable native Linux workers. macOS and local VMs remain control/development environments.
- The provisional fully applicable Main count is 1008 logical Run/Performance records before reproduction. Terminal dispositions preserve matrix completeness while reducing launched processes.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3"] },
    { "id": 2, "tasks": ["1.4", "1.5"] },
    { "id": 3, "tasks": ["1.6"] },
    { "id": 4, "tasks": ["2.1", "2.2"] },
    { "id": 5, "tasks": ["2.3", "2.4"] },
    { "id": 6, "tasks": ["2.5"] },
    { "id": 7, "tasks": ["2.6"] },
    { "id": 8, "tasks": ["3.1", "3.2"] },
    { "id": 9, "tasks": ["3.3", "3.5", "3.6"] },
    { "id": 10, "tasks": ["3.4"] },
    { "id": 11, "tasks": ["3.7"] },
    { "id": 12, "tasks": ["4.1"] },
    { "id": 13, "tasks": ["4.2"] },
    { "id": 14, "tasks": ["4.3"] },
    { "id": 15, "tasks": ["4.4", "4.6"] },
    { "id": 16, "tasks": ["4.5"] },
    { "id": 17, "tasks": ["4.7"] },
    { "id": 18, "tasks": ["5.1", "5.2", "5.4"] },
    { "id": 19, "tasks": ["5.3"] },
    { "id": 20, "tasks": ["5.5"] },
    { "id": 21, "tasks": ["5.6"] },
    { "id": 22, "tasks": ["5.7"] },
    { "id": 23, "tasks": ["6.1", "6.2", "6.3", "6.4", "6.5", "6.6"] },
    { "id": 24, "tasks": ["6.7"] },
    { "id": 25, "tasks": ["7.1"] },
    { "id": 26, "tasks": ["7.2"] },
    { "id": 27, "tasks": ["7.3"] },
    { "id": 28, "tasks": ["8.1", "8.2", "8.3"] },
    { "id": 29, "tasks": ["8.4"] },
    { "id": 30, "tasks": ["9.1", "9.2"] },
    { "id": 31, "tasks": ["9.3"] },
    { "id": 32, "tasks": ["9.4"] },
    { "id": 33, "tasks": ["9.5"] },
    { "id": 34, "tasks": ["9.6"] },
    { "id": 35, "tasks": ["10.1"] },
    { "id": 36, "tasks": ["10.2"] },
    { "id": 37, "tasks": ["10.3"] },
    { "id": 38, "tasks": ["11.1"] },
    { "id": 39, "tasks": ["11.2"] },
    { "id": 40, "tasks": ["11.3", "11.4", "11.5"] },
    { "id": 41, "tasks": ["12.1"] },
    { "id": 42, "tasks": ["12.2"] },
    { "id": 43, "tasks": ["13.1"] },
    { "id": 44, "tasks": ["13.2", "13.3"] },
    { "id": 45, "tasks": ["13.4"] },
    { "id": 46, "tasks": ["14.1"] },
    { "id": 47, "tasks": ["14.2"] },
    { "id": 48, "tasks": ["14.3"] },
    { "id": 49, "tasks": ["14.4"] },
    { "id": 50, "tasks": ["15.1"] },
    { "id": 51, "tasks": ["15.2"] }
  ]
}
```
