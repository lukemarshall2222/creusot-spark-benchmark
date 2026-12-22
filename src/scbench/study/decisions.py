"""Complete Decision_Ledger validation and the approved 112-record policy."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from pydantic import ValidationError

from scbench.study.models import (
    DecisionLedger,
    DecisionRecord,
    ValidationDiagnostic,
    ValidationResult,
)

_FORBIDDEN = re.compile(r"\b(?:tbd|proposed|placeholder)\b", re.IGNORECASE)
_EVIDENCE_REF = re.compile(r"^(?:https://|[A-Za-z0-9_.-]+:|\.?\.?/|\.kiro/|study/).+")
_CONFIG_PATH = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+|\[[0-9]+\])+$")


class DecisionLedgerValidationError(ValueError):
    def __init__(self, diagnostics: tuple[ValidationDiagnostic, ...]) -> None:
        self.diagnostics = diagnostics
        super().__init__("; ".join(f"{item.path}: {item.message}" for item in diagnostics))


class DecisionLedgerService:
    """Validate all independent ledger failures and freeze canonical ordering."""

    expected_questions = frozenset(range(1, 113))

    def validate_complete(
        self, records: Iterable[DecisionRecord | Mapping[str, Any]]
    ) -> ValidationResult:
        submitted = tuple(records)
        diagnostics: list[ValidationDiagnostic] = []
        valid_records: list[DecisionRecord] = []
        observed_numbers: list[int] = []
        for index, submitted_record in enumerate(submitted):
            raw = (
                submitted_record.model_dump(mode="python")
                if isinstance(submitted_record, DecisionRecord)
                else dict(submitted_record)
            )
            number = raw.get("question_number")
            if isinstance(number, int) and not isinstance(number, bool):
                observed_numbers.append(number)
                if number not in self.expected_questions:
                    diagnostics.append(ValidationDiagnostic(
                        code="out-of-range-question",
                        path=f"records[{index}].question_number",
                        message=f"question number {number} is outside 1..112",
                    ))
            for field_name in ("decision", "rationale"):
                value = raw.get(field_name)
                if isinstance(value, str):
                    match = _FORBIDDEN.search(value)
                    if match:
                        diagnostics.append(ValidationDiagnostic(
                            code="forbidden-placeholder-word",
                            path=f"records[{index}].{field_name}",
                            message=f"forbidden word {match.group(0)!r}",
                        ))
            evidence_sources = raw.get("evidence_sources", ())
            if isinstance(evidence_sources, (list, tuple)):
                for evidence_index, source in enumerate(evidence_sources):
                    if not isinstance(source, str):
                        continue
                    if not source.strip() or _EVIDENCE_REF.fullmatch(source) is None:
                        diagnostics.append(ValidationDiagnostic(
                            code="invalid-evidence-source",
                            path=f"records[{index}].evidence_sources[{evidence_index}]",
                            message="evidence must be a nonempty URL or stable repository reference",
                        ))
                    match = _FORBIDDEN.search(source)
                    if match:
                        diagnostics.append(ValidationDiagnostic(
                            code="forbidden-placeholder-word",
                            path=f"records[{index}].evidence_sources[{evidence_index}]",
                            message=f"forbidden word {match.group(0)!r}",
                        ))
            affected_paths = raw.get("affected_config_paths", ())
            if isinstance(affected_paths, (list, tuple)):
                for path_index, path in enumerate(affected_paths):
                    if not isinstance(path, str):
                        continue
                    if not path.strip() or _CONFIG_PATH.fullmatch(path) is None:
                        diagnostics.append(ValidationDiagnostic(
                            code="invalid-config-path",
                            path=f"records[{index}].affected_config_paths[{path_index}]",
                            message="affected path must be an exact dot-separated configuration path",
                        ))
                    match = _FORBIDDEN.search(path)
                    if match:
                        diagnostics.append(ValidationDiagnostic(
                            code="forbidden-placeholder-word",
                            path=f"records[{index}].affected_config_paths[{path_index}]",
                            message=f"forbidden word {match.group(0)!r}",
                        ))
            try:
                record = DecisionRecord.model_validate(raw)
            except ValidationError as error:
                for issue in error.errors():
                    field = ".".join(str(part) for part in issue["loc"])
                    diagnostics.append(ValidationDiagnostic(
                        code=str(issue["type"]),
                        path=f"records[{index}].{field}",
                        message=str(issue["msg"]),
                    ))
                continue
            valid_records.append(record)

        counts = Counter(observed_numbers)
        for number in sorted(self.expected_questions - set(observed_numbers)):
            diagnostics.append(ValidationDiagnostic(
                code="missing-question",
                path=f"questions.{number}",
                message=f"question {number} is missing",
            ))
        for number, count in sorted(counts.items()):
            if count > 1:
                diagnostics.append(ValidationDiagnostic(
                    code="duplicate-question",
                    path=f"questions.{number}",
                    message=f"question {number} occurs {count} times",
                ))
        diagnostics.sort(key=lambda item: (item.path, item.code, item.message))
        return ValidationResult(valid=not diagnostics, diagnostics=tuple(diagnostics))

    def create(
        self, records: Iterable[DecisionRecord | Mapping[str, Any]]
    ) -> DecisionLedger:
        submitted = tuple(records)
        result = self.validate_complete(submitted)
        if not result.valid:
            raise DecisionLedgerValidationError(result.diagnostics)
        validated = tuple(DecisionRecord.model_validate(record) for record in submitted)
        return DecisionLedger(records=tuple(sorted(validated, key=lambda item: item.question_number)))

    def freeze(self, ledger: DecisionLedger) -> bytes:
        result = self.validate_complete(ledger.records)
        if not result.valid:
            raise DecisionLedgerValidationError(result.diagnostics)
        from scbench.core import canonical_payload_bytes

        return canonical_payload_bytes(ledger.model_dump(mode="json"))


_DECISIONS = (
    "Allow an absent Tool specification only with a terminal evidence-backed Expressibility judgment for the affected clauses.",
    "Use experimenter-supplied semantic Task versions and reject unchanged content submitted under a new version.",
    "Use the port direction value 'not ported' when both implementations are written from the neutral specification.",
    "Use Task-wide feature tags with explicit per-Tool tag mappings where language vocabulary differs.",
    "Represent concurrency properties as named clauses in the neutral specification.",
    "Use deterministic safety or bounded-schedule test oracles and run only vectors applicable to the expressible clause subset.",
    "Probe cvc5 and Z3, then select the largest exact nonempty common compatible subset; block controlled runs if none exists.",
    "Record both Solver drivers and display their hashes, but require identical binaries and runtime closures rather than equal driver hashes.",
    "Use one capability-proven fixed automatic strategy per Tool with root goals retained before splitting.",
    "Apply one explicit wall-clock limit to each Solver call and record effective limits; use no incomparable step scale.",
    "Derive out-of-the-box defaults and bundled Solver identities only from the pinned release's real capability evidence.",
    "Execute Solver attempts sequentially in both conditions unless a real out-of-the-box default cannot do so, in which case preserve a separate condition setting.",
    "Require an exact native Linux Hardware Class including architecture, CPU, core, SMT, memory, kernel, runtime, governor, and boost attributes.",
    "Reserve timed workers exclusively and reject overlapping timed work on the same host.",
    "Show cross-condition results only in separate labeled panels and never pool source observations.",
    "Hash the complete Solver launcher and runtime closure, verify launched identities after execution, and bound version queries.",
    "Pin one immutable Experiment Configuration version per study phase and record it on every Task version and Run.",
    "Key Prover Settings by Task, Tool, condition, and Property Level.",
    "Reject every unlisted proof-affecting option.",
    "Refuse a Run when Solution-contained proof settings conflict with Assigned Settings.",
    "Treat missing effective proof-setting evidence as an incomplete environment and exclude the Run.",
    "Refuse before start when a required component or host identity cannot be determined.",
    "Record both release identifiers and full git commit identities for the System and corpus.",
    "Record verifier compiler and Test Vector compiler identities separately.",
    "Define normal completion statuses only from real pinned-binary fixtures.",
    "Treat tool errors and timeouts as terminal non-outcomes, retain partial evidence, and exclude only through applicable incomplete Gates.",
    "Reconcile an interrupted execution by Worker Execution ID and plan hash before accepting evidence or dispatching replacement work.",
    "Apply the Run wall budget to verification only; Test Vector compilation and execution use separately configured limits.",
    "Use cold external Proof Caches for scored Runs and Repairs; force reconstruction of committed proof state when real capability evidence supports it, otherwise block.",
    "Use separate absolute and relative timing tolerances from the original lock and compare outcomes, tests, flags, goal categories, attribution, and input hashes.",
    "Allow Corrections only for manually entered or derived fields and authorized flags, never raw measured evidence or condition identity.",
    "Publish only de-identified nonparticipant study records and pseudonymous reviewer identities.",
    "Select the latest compatible derived metric by write sequence and recompute only through a new immutable derivation.",
    "Include rejected-request audits, artifact hashes, and signed sequence checkpoints in integrity checks.",
    "Attach exact artifact references to every derived metric value and archive per-goal raw Solver evidence.",
    "Use a versioned mixed-attempt outcome map that preserves timeout, limit, unknown, invalid, and error distinctions.",
    "Do not classify justified or assumed checks as proved; this study forbids study-authored escape hatches.",
    "Use pre-transformation root Proof Goals as the identity and common count unit while retaining split trees separately.",
    "Keep SPARK flow and initialization checks outside Why3 goal totals and report them separately.",
    "Keep uncategorized goals visible and require review above a threshold frozen from Pilot evidence.",
    "Use conservative structural fingerprints and source maps; unmatched goals are excluded from matched fractions and counted separately.",
    "Obtain complete per-attempt data with separate Tool-native sweeps or direct execution when real capabilities require it.",
    "Run Solver Sweeps separately from timing strategy Runs and use sweep inputs for per-Solver encoding distributions.",
    "Make exactly one attempt per Solver and root goal in each Solver Sweep.",
    "Count non-SMT encodings only with a registered parser for the exact Solver input language.",
    "Record dependency compilation and flow analysis as explicit phase boundaries; computation comparisons use matching covered phases.",
    "Use three cold verification timing repetitions per measured commit unless Pilot evidence increases the count.",
    "Classify only declared Solution source roots and exclude generated, vendored, test-driver, and build files.",
    "Give trusted escape-hatch lines highest Line Class precedence.",
    "Combine pinned syntax rules, goal labels, and reviewed tags for borrow attribution; conflicting attribution remains unattributed.",
    "Use separate Runs for AoRTE and functional correctness.",
    "Count specification, flow-contract, and proof-annotation lines as annotation lines and report each class separately.",
    "Treat a Track 4 solution outside 1–3 KLOC as a terminal study exclusion.",
    "Map runtime-check preconditions separately so applicable call preconditions enter the AoRTE goal set.",
    "Report trusted escape-hatch density as well as proof-goal coverage.",
    "Permit fully automatic proof only; Interactive Proof cannot qualify any study operation.",
    "Treat unknown transformations as participant-applied interactive work and fail closed when detection is incomplete.",
    "Interpret unlisted mechanisms as both undeclared source uses and Tool-reported assumptions absent from the approved catalog.",
    "Match declarations by same-kind overlapping ranges and require catalog-specific removed-code extent rules.",
    "Permit only adapter-declared axioms in pinned Tool or library code; study-authored trusted constructs are forbidden.",
    "Apply the same prohibition to every escape-hatch kind rather than allowing per-Task study exceptions.",
    "Include semantic contracts and helper logic in extraction, treat proof-only lemmas as annotations, and ignore only layout and comments.",
    "Replace community reviewer sign-off with one approved automated clause-map, positive-vector, and negative-mutant check.",
    "Require a new automated check when Tool versions or extraction-rule versions change.",
    "Use the newest frozen automated specification for new cells while retaining earlier immutable associations.",
    "Require real Tool evidence from the judged Tool and resolve conflicting judgments before accepting Expressibility.",
    "Divide neutral specifications into stable named clause IDs and validate every referenced clause.",
    "Run Test Vectors with runtime checks enabled and use a pinned cross-language expected-error vocabulary.",
    "Run mutation and maintenance vectors against the version-appropriate vector set; classify no-op mutations separately.",
    "Raise alerts for functional-correctness failures and safety expected-error failures, and record immutable resolutions.",
    "Convert every incomplete Gate to a terminal excluded result with complete evidence.",
    "Use no Participants and no participant Arms in this reference-solution study.",
    "Declare Pilot membership from the frozen matrix rather than participant identity or date.",
    "Pilot reports ignore only the Pilot flag and retain all other eligibility checks.",
    "Use no counterbalancing because no participant assignments exist.",
    "Generate no Assignment Records and run no assignment-order checks.",
    "Collect no training metadata and apply no training-hour tolerance.",
    "Require no Participant Metadata fields.",
    "Collect neither elapsed effort nor Repair time as a reported study metric.",
    "Collect no Verifier Invocation effort and do not transfer effort across conditions or Property Levels.",
    "Configure 3 identifier renames, 3 declaration reorders, 3 query symbol renames, 3 assertion shuffles, 5 Solver-seed runs, and 1 version run per base proof.",
    "Select one real-compatible alternative Solver version callable by both Tools; block that mutation when no candidate passes probes.",
    "Execute query mutations directly after an unmodified control replay and mutate each applicable Solver input.",
    "Archive source mutations as immutable snapshots rather than synthetic git commits.",
    "Exclude invalid, flagged, or noncomparable mutations from rates and report their counts; do not censor timeouts into timing spreads.",
    "Report raw per-goal and per-kind stability rates without categorical stability labels.",
    "Use the frozen eight-Task Track 5 set and four-Task Track 6 set declared by this study.",
    "Apply prewritten tool-neutral functional patches, then repair the two reference solutions; specification edits belong to the change patch.",
    "Use a 60-minute execution timeout for each Repair and stop both Tool series when either dependency prevents continuation; do not report repair time.",
    "Create a new Task version and automated specification check for every behavior or vector change before repair qualification.",
    "Run each maintenance series separately under both experimental conditions.",
    "Use plain Rust baselines for algorithm and borrow Tasks and C baselines for crypto and AoRTE components unless a Task records a justified exception.",
    "Use a separate performance Workload rather than reusing Test Vectors.",
    "Measure computation-only elapsed wall-clock time in milliseconds.",
    "Measure the first fully verified, fully automatic reference-solution commit under controlled functional correctness, or AoRTE when that is the only level.",
    "Start with 30 measured repetitions, 5 warm-ups, an explicit per-repetition limit, and a Pilot-frozen noise threshold; flag noisy data without discarding it.",
    "Pair each variant with the baseline from the same measurement series.",
    "Use comparable optimization levels and explicitly enable checked overflow where required for semantic parity.",
    "Block all performance measurements for a Task whose baseline fails its vectors.",
    "Require the exact performance image digest and an exclusive native Linux timing host.",
    "Use one frozen quartile and sample-CV policy, descriptive distributions, and paired effect sizes; allow inferential claims only if preregistered.",
    "Use the first eligible fully verified reference Run per Task, Tool, condition, and Property Level as the headline observation.",
    "Split headline outputs by Experiment Configuration version.",
    "Compare cross-Tool goals only as aggregate root-goal distributions unless shared neutral clause anchors are frozen later.",
    "Export all normalized nested detail in current versioned JSON and typed CSV schemas.",
    "Pin one concurrency profile and deterministic schedule set per Task based on real Tool support.",
    "Support only repository-tested current macOS arm64 and x86_64 Controller pairs after diagnostics pass.",
    "Use Podman machine as the initial local development provider, gated by exact provider/version diagnostics.",
    "Allow no virtualized Hardware Class for headline timing; main timing requires native Linux.",
    "Require mTLS identities, configured certificate authority and rotation/revocation references, and signed or content-hash-rooted evidence.",
    "Prefer native image architecture and allow emulation only for non-timing capability work under an explicit platform pair.",
    "Use PostgreSQL 18 with a filesystem content-addressed archive locally and an S3-compatible archive option for production.",
)

_PATHS = (
    "study_overlay.corpus.expressibility_policy", "study_overlay.corpus.task_version_policy", "study_overlay.corpus.port_direction", "study_overlay.corpus.feature_tag_scope", "study_overlay.corpus.concurrency_clause_policy", "study_overlay.corpus.concurrent_test_policy",
    "study_overlay.solvers.candidates", "study_overlay.solvers.driver_policy", "study_overlay.proofs.controlled_strategy", "study_overlay.solvers.per_call_limit_policy", "study_overlay.proofs.out_of_box_evidence_policy", "study_overlay.solvers.execution_order",
    "study_overlay.execution.hardware_class_policy", "study_overlay.execution.exclusive_timing_workers", "study_overlay.analysis.condition_partition", "study_overlay.solvers.identity_policy", "study_overlay.configuration.phase_lock_policy", "study_overlay.proofs.property_level_settings", "study_overlay.proofs.switch_allowlist", "study_overlay.proofs.solution_setting_conflict", "study_overlay.gates.missing_setting_evidence", "study_overlay.gates.pre_start_identity_policy", "study_overlay.configuration.version_identity", "study_overlay.execution.compiler_identity_policy",
    "study_overlay.execution.normal_exit_policy", "study_overlay.execution.terminal_non_outcome_policy", "study_overlay.execution.interruption_policy", "study_overlay.execution.run_budget_scope", "study_overlay.proofs.cache_and_state_policy", "study_overlay.reproduction.comparison_policy",
    "study_overlay.records.correction_policy", "study_overlay.exports.deidentification_policy", "study_overlay.metrics.derived_metric_selection", "study_overlay.integrity.scope", "study_overlay.metrics.artifact_provenance", "study_overlay.proofs.outcome_mapping", "study_overlay.proofs.justified_check_policy", "study_overlay.proofs.goal_counting_unit", "study_overlay.metrics.spark_flow_policy", "study_overlay.metrics.uncategorized_goal_policy", "study_overlay.metrics.goal_matching_policy", "study_overlay.solvers.attempt_capture_policy", "study_overlay.solvers.sweep_policy", "study_overlay.solvers.attempts_per_root", "study_overlay.metrics.encoding_parser_policy", "study_overlay.metrics.phase_boundary_policy", "study_overlay.statistics.verification_repetitions",
    "study_overlay.metrics.solution_root_policy", "study_overlay.proofs.line_class_precedence", "study_overlay.metrics.borrow_attribution_policy", "study_overlay.corpus.track3_run_policy", "study_overlay.metrics.annotation_line_classes", "study_overlay.corpus.track4_size_policy", "study_overlay.proofs.aorte_mapping_policy", "study_overlay.analysis.escape_hatch_density", "study_overlay.proofs.automatic_only", "study_overlay.proofs.unknown_transformation_policy", "study_overlay.proofs.escape_hatch_catalog_policy", "study_overlay.proofs.escape_hatch_match_policy", "study_overlay.proofs.escape_hatch_allowance", "study_overlay.proofs.escape_hatch_kind_policy", "study_overlay.proofs.specification_extraction_policy", "study_overlay.profile.specification_gate_substitution", "study_overlay.proofs.automated_check_version_policy",
    "study_overlay.proofs.frozen_specification_selection", "study_overlay.corpus.expressibility_review_policy", "study_overlay.corpus.neutral_clause_policy", "study_overlay.execution.test_vector_policy", "study_overlay.mutations.vector_policy", "study_overlay.gates.specification_alert_policy", "study_overlay.gates.incomplete_gate_policy", "study_overlay.profile.reference_solutions_only", "study_overlay.pilot.membership_policy", "study_overlay.pilot.report_policy", "study_overlay.profile.counterbalancing", "study_overlay.profile.assignment", "study_overlay.profile.training", "study_overlay.profile.participant_metadata", "study_overlay.profile.repair_time_behavior", "study_overlay.profile.verifier_invocation_effort",
    "study_overlay.mutations.counts", "study_overlay.mutations.alternative_solver_policy", "study_overlay.mutations.query_execution_policy", "study_overlay.mutations.source_snapshot_policy", "study_overlay.mutations.rate_denominator_policy", "study_overlay.mutations.reporting_policy", "study_overlay.corpus.track5_track6_sets", "study_overlay.maintenance.patch_policy", "study_overlay.maintenance.timeout_and_stop_policy", "study_overlay.maintenance.task_version_policy", "study_overlay.maintenance.condition_policy", "study_overlay.performance.baseline_language_policy", "study_overlay.performance.workload_policy", "study_overlay.performance.timing_scope", "study_overlay.performance.commit_selection", "study_overlay.performance.provisional_sample", "study_overlay.performance.baseline_pairing", "study_overlay.performance.build_parity", "study_overlay.performance.failing_baseline_policy", "study_overlay.performance.environment_policy", "study_overlay.analysis.default_methods", "study_overlay.analysis.headline_unit", "study_overlay.analysis.configuration_partition", "study_overlay.analysis.cross_tool_goal_policy", "study_overlay.exports.content_policy", "study_overlay.corpus.concurrency_profile_policy", "study_overlay.controller.support_policy", "study_overlay.controller.local_provider_policy", "study_overlay.execution.native_linux_timing", "study_overlay.controller.worker_trust_policy", "study_overlay.controller.image_platform_policy", "study_overlay.controller.default_data_services",
)

if len(_DECISIONS) != 112 or len(_PATHS) != 112:  # pragma: no cover - import-time invariant
    raise RuntimeError("approved decision policy must contain exactly 112 entries")


def approved_decision_records(decided_at: date = date(2026, 3, 1)) -> tuple[DecisionRecord, ...]:
    """Expand the reviewed policy into one immutable record per Base question."""

    records = []
    for question_number, (decision, path) in enumerate(zip(_DECISIONS, _PATHS, strict=True), start=1):
        records.append(DecisionRecord(
            question_number=question_number,
            decision=decision,
            rationale=(
                f"Question {question_number} follows the conservative configuration-driven default in the Base design "
                "and fails closed where pinned real capability evidence is still required."
            ),
            evidence_sources=(
                ".kiro/specs/spark-creusot-controlled-benchmark/requirements.md#open-questions",
                ".kiro/specs/spark-creusot-controlled-benchmark/design.md#open-question-dependencies",
            ),
            affected_config_paths=(path,),
            decided_at=decided_at,
            status="approved",
        ))
    return tuple(records)
