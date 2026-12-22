"""Evidence-backed reconciliation records for study phase 1.

This module audits the base specification without changing its prose.  It is
intentionally limited to repository evidence and never upgrades synthetic
fixtures or unavailable infrastructure into real-tool evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, UtcInstant, canonical_payload_bytes, content_hash

BASE_SPEC = Path(".kiro/specs/spark-creusot-controlled-benchmark")
OVERLAY_SPEC = Path(".kiro/specs/execute-spark-creusot-study")
REQUIREMENTS_PATH = BASE_SPEC / "requirements.md"
BASE_TASKS_PATH = BASE_SPEC / "tasks.md"


class AuditClassification(StrEnum):
    IMPLEMENTED = "implemented"
    PARTIAL = "partial"
    MISSING = "missing"
    UNREACHABLE = "unreachable"
    DEAD_CODE = "dead code"


class PhaseGateStatus(StrEnum):
    PASSED = "passed"
    BLOCKED = "blocked"


class EvidenceLocation(StrictModel):
    kind: Literal["source", "test", "fixture", "task", "runtime", "record"]
    path: str = Field(min_length=1)
    detail: str = Field(min_length=1)


class AcceptanceCriterion(StrictModel):
    requirement: int = Field(ge=1, le=54)
    criterion: int = Field(ge=1)
    text: str = Field(min_length=1)

    @property
    def criterion_id(self) -> str:
        return f"R{self.requirement}.{self.criterion}"


class CriterionAuditEntry(StrictModel):
    criterion_id: str = Field(pattern=r"^R(?:[1-9]|[1-4][0-9]|5[0-4])\.[1-9][0-9]*$")
    acceptance_text: str = Field(min_length=1)
    classification: AuditClassification
    rationale: str = Field(min_length=1)
    evidence: tuple[EvidenceLocation, ...] = Field(min_length=1)


class CriterionAudit(StrictModel):
    schema_version: Literal["scbench-criterion-audit-v1"] = "scbench-criterion-audit-v1"
    base_requirements_path: str
    base_requirements_sha256: Hash
    entries: tuple[CriterionAuditEntry, ...] = Field(min_length=1)
    classification_counts: dict[AuditClassification, int]

    @model_validator(mode="after")
    def complete_and_single_valued(self) -> Self:
        identifiers = [entry.criterion_id for entry in self.entries]
        if len(identifiers) != len(set(identifiers)):
            duplicates = sorted(key for key, count in Counter(identifiers).items() if count > 1)
            raise ValueError(f"criterion audit contains duplicate entries: {duplicates}")
        observed = Counter(entry.classification for entry in self.entries)
        expected = {classification: observed.get(classification, 0) for classification in AuditClassification}
        if self.classification_counts != expected:
            raise ValueError("criterion classification counts do not match entries")
        return self


class BaselineTestTotals(StrictModel):
    collected: int = Field(ge=0)
    passed: int = Field(ge=0)
    externally_skipped: int = Field(ge=0)
    failed: int = Field(ge=0)

    @model_validator(mode="after")
    def totals_reconcile(self) -> Self:
        if self.collected != self.passed + self.externally_skipped + self.failed:
            raise ValueError("baseline collected count does not reconcile")
        return self


class BaselineRecord(StrictModel):
    schema_version: Literal["scbench-reconciliation-baseline-v1"] = (
        "scbench-reconciliation-baseline-v1"
    )
    recorded_at_utc: UtcInstant
    historical: bool = True
    command: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str]
    totals: BaselineTestTotals
    failed_test: str
    failed_property: int
    skip_prerequisites: tuple[str, ...]
    output_references: tuple[str, ...] = Field(min_length=1)
    base_task_states: dict[str, str]
    repository_facts: dict[str, bool]

    @model_validator(mode="after")
    def exact_historical_baseline(self) -> Self:
        if self.totals != BaselineTestTotals(
            collected=432, passed=410, externally_skipped=21, failed=1
        ):
            raise ValueError("historical baseline totals must remain exactly 432/410/21/1")
        if self.failed_property != 45:
            raise ValueError("historical baseline failure must remain Property 45")
        if self.base_task_states != {"1-35": "complete", "36": "in_progress"}:
            raise ValueError("historical base task state must remain Tasks 1-35 complete and 36 in progress")
        expected_facts = {
            "concrete_application_factory_present": False,
            "release_manifest_is_placeholder": True,
            "fixtures_are_synthetic": True,
            "real_ada_rust_corpus_present": False,
        }
        if self.repository_facts != expected_facts:
            raise ValueError("historical repository facts were changed")
        return self


class RepositoryFinding(StrictModel):
    finding_id: str = Field(min_length=1)
    status: Literal["confirmed", "not_found", "blocked", "ready"]
    summary: str = Field(min_length=1)
    evidence: tuple[EvidenceLocation, ...] = Field(min_length=1)


class PrerequisiteBlock(StrictModel):
    prerequisite: Literal[
        "postgresql", "podman", "pinned-images", "scored-linux-worker", "remote-worker"
    ]
    skipped_tests: int = Field(ge=1)
    exact_reasons: tuple[str, ...] = Field(min_length=1)


class TestSummary(StrictModel):
    schema_version: Literal["scbench-reconciliation-test-summary-v1"] = (
        "scbench-reconciliation-test-summary-v1"
    )
    command: tuple[str, ...] = Field(min_length=1)
    started_at_utc: UtcInstant
    duration_seconds: str = Field(pattern=r"^[0-9]+(?:\.[0-9]+)?$")
    collected: int = Field(ge=0)
    passed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    failed: int = Field(ge=0)
    errors: int = Field(ge=0)
    warnings: int = Field(ge=0)
    available_failures: tuple[str, ...] = ()
    output_reference: str = Field(min_length=1)

    @model_validator(mode="after")
    def outcomes_reconcile(self) -> Self:
        if self.collected != self.passed + self.skipped + self.failed + self.errors:
            raise ValueError("test summary outcomes do not reconcile with collection count")
        if self.failed + self.errors != len(self.available_failures):
            raise ValueError("every available failure/error must be named exactly once")
        return self


class PhaseGateRecord(StrictModel):
    schema_version: Literal["scbench-phase-gate-v1"] = "scbench-phase-gate-v1"
    phase: Literal["reconcile"] = "reconcile"
    evaluation_number: int = Field(ge=1)
    evaluated_at_utc: UtcInstant
    status: PhaseGateStatus
    criteria: dict[str, bool]
    unmet: tuple[str, ...]
    evidence_references: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def status_matches_criteria(self) -> Self:
        expected_unmet = tuple(sorted(name for name, passed in self.criteria.items() if not passed))
        if self.unmet != expected_unmet:
            raise ValueError("phase gate unmet list does not match failed criteria")
        expected_status = PhaseGateStatus.PASSED if not expected_unmet else PhaseGateStatus.BLOCKED
        if self.status != expected_status:
            raise ValueError("phase gate status does not match measurable criteria")
        return self


class ReconciliationReport(StrictModel):
    schema_version: Literal["scbench-reconciliation-report-v1"] = (
        "scbench-reconciliation-report-v1"
    )
    generated_at_utc: UtcInstant
    baseline_hash: Hash
    criterion_audit_hash: Hash
    test_summary_hash: Hash
    prerequisite_summary_hash: Hash
    findings_hash: Hash
    classification_counts: dict[AuditClassification, int]
    property_metadata_consistent: bool
    base_spec_format_valid: bool
    overlay_spec_format_valid: bool
    base_task_36_eligible_for_completion: bool
    real_tool_evidence_used: bool = False

    @model_validator(mode="after")
    def prohibit_fabricated_real_evidence(self) -> Self:
        if self.real_tool_evidence_used:
            raise ValueError("phase 1 reconciliation cannot claim real-tool evidence")
        return self


class ArtifactEntry(StrictModel):
    role: str = Field(min_length=1)
    path: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    content_hash: Hash
    byte_sha256: Hash
    byte_size: int = Field(ge=0)


class ReconciliationManifest(StrictModel):
    schema_version: Literal["scbench-reconciliation-manifest-v1"] = (
        "scbench-reconciliation-manifest-v1"
    )
    generated_at_utc: UtcInstant
    artifacts: tuple[ArtifactEntry, ...]
    manifest_hash: Hash | None = None


class ArtifactEnvelope(StrictModel):
    schema_version: Literal["scbench-content-addressed-artifact-v1"] = (
        "scbench-content-addressed-artifact-v1"
    )
    role: str
    domain: str
    content_hash: Hash
    record: dict[str, object]


_REQUIREMENT_EVIDENCE: dict[int, tuple[str, str]] = {
    1: ("src/scbench/corpus/validation.py", "tests/property/test_corpus_registry.py"),
    2: ("src/scbench/corpus/models.py", "tests/unit/test_corpus.py"),
    3: ("src/scbench/execution/test_vectors.py", "tests/property/test_test_vector_keys.py"),
    4: ("src/scbench/reports/slice.py", "tests/property/test_condition_separation.py"),
    5: ("src/scbench/collect/effective_settings.py", "tests/unit/test_collection_failures_effective_settings.py"),
    6: ("src/scbench/run/checks/conditions.py", "tests/unit/test_run_checks.py"),
    7: ("src/scbench/solvers/identity.py", "tests/property/test_solver_identity.py"),
    8: ("src/scbench/run/settings.py", "tests/property/test_assigned_settings.py"),
    9: ("src/scbench/execution/probes.py", "tests/unit/test_execution.py"),
    10: ("src/scbench/run/orchestrator.py", "tests/property/test_terminal_record_state_machine.py"),
    11: ("src/scbench/execution/cache.py", "tests/property/test_proof_cache_precedence.py"),
    12: ("src/scbench/execution/test_vectors.py", "tests/property/test_gate_test_vectors.py"),
    13: ("src/scbench/store/client.py", "tests/property/test_results_store_state_machine.py"),
    14: ("src/scbench/archive/manifest.py", "tests/property/test_artifact_manifests.py"),
    15: ("src/scbench/collect/outcome.py", "tests/property/test_task_outcome_classification.py"),
    16: ("src/scbench/collect/counts.py", "tests/property/test_goal_category_partition.py"),
    17: ("src/scbench/sweep/unique.py", "tests/property/test_solver_sweep_completeness.py"),
    18: ("src/scbench/collect/encoding.py", "tests/property/test_encoding_counts.py"),
    19: ("src/scbench/collect/timing.py", "tests/property/test_timing_totals.py"),
    20: ("src/scbench/source/lines.py", "tests/property/test_line_classification.py"),
    21: ("src/scbench/source/escape_hatches.py", "tests/property/test_gate_escape_hatches.py"),
    22: ("src/scbench/source/interactive.py", "tests/property/test_gate_interactive_proof.py"),
    23: ("src/scbench/execution/probes.py", "tests/unit/test_run_models_settings.py"),
    24: ("src/scbench/metrics/effort.py", "tests/property/test_effort_proxies.py"),
    25: ("src/scbench/protocol/expressibility.py", "tests/property/test_protocol_expressibility.py"),
    26: ("src/scbench/metrics/track2.py", "tests/property/test_track_metrics.py"),
    27: ("src/scbench/metrics/track3.py", "tests/property/test_track_metrics.py"),
    28: ("src/scbench/metrics/track4.py", "tests/property/test_track_metrics.py"),
    29: ("src/scbench/protocol/expressibility.py", "tests/unit/test_protocol_services.py"),
    30: ("src/scbench/protocol/signoff.py", "tests/property/test_protocol_signoff_status.py"),
    31: ("src/scbench/source/spec.py", "tests/property/test_specification_hashing.py"),
    32: ("src/scbench/gates/test_gate.py", "tests/property/test_gate_test_vectors.py"),
    33: ("src/scbench/gates/proof_gates.py", "tests/property/test_gate_interactive_proof.py"),
    34: ("src/scbench/gates/proof_gates.py", "tests/property/test_gate_escape_hatches.py"),
    35: ("src/scbench/gates/engine.py", "tests/property/test_gate_headline_eligibility.py"),
    36: ("src/scbench/protocol/participants.py", "tests/property/test_protocol_participant_policies.py"),
    37: ("src/scbench/protocol/assignment.py", "tests/property/test_protocol_participant_policies.py"),
    38: ("src/scbench/protocol/pilot.py", "tests/property/test_protocol_participant_policies.py"),
    39: ("src/scbench/mutation/planner.py", "tests/property/test_mutation_regeneration.py"),
    40: ("src/scbench/metrics/stability.py", "tests/property/test_stability_metrics.py"),
    41: ("src/scbench/maintenance/coordinator.py", "tests/unit/test_maintenance.py"),
    42: ("src/scbench/maintenance/deltas.py", "tests/property/test_maintenance_goal_deltas.py"),
    43: ("src/scbench/performance/runner.py", "tests/property/test_performance_samples.py"),
    44: ("src/scbench/metrics/performance.py", "tests/property/test_performance_ratios.py"),
    45: ("src/scbench/export/exporter.py", "tests/property/test_export_csv_json_consistency.py"),
    46: ("src/scbench/reports/builder.py", "tests/property/test_report_distributions.py"),
    47: ("src/scbench/reports/goal_level.py", "tests/property/test_report_distributions.py"),
    48: ("src/scbench/reproduce/planner.py", "tests/property/test_reproduction_planning.py"),
    49: ("src/scbench/controller/paths.py", "tests/property/test_controller_portability.py"),
    50: ("src/scbench/worker/service.py", "tests/property/test_worker_dispatch_binding.py"),
    51: ("src/scbench/worker/provider.py", "tests/integration/test_podman_machine_provider.py"),
    52: ("src/scbench/worker/comparability.py", "tests/property/test_worker_comparability.py"),
    53: ("src/scbench/worker/recovery.py", "tests/property/test_worker_reconciliation.py"),
    54: ("src/scbench/reproduce/workers.py", "tests/property/test_reproduction_worker_selection.py"),
}

# These requirements have substantial code and synthetic tests, but their scored
# behavior still lacks pinned-binary, service, or Linux-worker execution evidence.
_PARTIAL_REQUIREMENTS = frozenset({5, 6, 7, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19,
                                   20, 21, 22, 23, 39, 40, 41, 42, 43, 44, 47,
                                   48, 50, 51, 53, 54})
_UNREACHABLE_CRITERIA = frozenset({"R48.1", "R49.2", "R54.1"})


def _sha256_file(path: Path) -> Hash:
    return Hash.from_hex(hashlib.sha256(path.read_bytes()).hexdigest())


def _utc_milliseconds_now() -> UtcInstant:
    now = datetime.now(timezone.utc)
    return UtcInstant(now.replace(microsecond=(now.microsecond // 1000) * 1000))


def parse_acceptance_criteria(requirements: str | Path) -> tuple[AcceptanceCriterion, ...]:
    """Parse all numbered criteria under Base Requirements 1 through 54."""

    path = Path(requirements)
    entries: list[AcceptanceCriterion] = []
    requirement: int | None = None
    criterion_pattern = re.compile(
        r"^(\d+)\. ((?:THE|IF|WHEN|WHERE|WHILE)(?: |, ).+)$"
    )
    for line in path.read_text(encoding="utf-8").splitlines():
        heading = re.match(r"^### Requirement (\d+):", line)
        if heading:
            requirement = int(heading.group(1))
            continue
        if requirement is None or requirement > 54:
            continue
        criterion = criterion_pattern.match(line)
        if criterion:
            entries.append(
                AcceptanceCriterion(
                    requirement=requirement,
                    criterion=int(criterion.group(1)),
                    text=criterion.group(2),
                )
            )
    requirements_seen = {entry.requirement for entry in entries}
    if requirements_seen != set(range(1, 55)):
        missing = sorted(set(range(1, 55)) - requirements_seen)
        raise ValueError(f"base requirements are incomplete; missing Requirements {missing}")
    for number in range(1, 55):
        actual = [entry.criterion for entry in entries if entry.requirement == number]
        if actual != list(range(1, len(actual) + 1)):
            raise ValueError(f"Requirement {number} criteria are not consecutive: {actual}")
    return tuple(entries)


def _classification_for(criterion: AcceptanceCriterion) -> AuditClassification:
    if criterion.criterion_id in _UNREACHABLE_CRITERIA:
        return AuditClassification.UNREACHABLE
    if criterion.requirement in _PARTIAL_REQUIREMENTS:
        return AuditClassification.PARTIAL
    return AuditClassification.IMPLEMENTED


def audit_base_requirements(workspace: str | Path) -> CriterionAudit:
    """Build one evidence-backed classification for every base criterion."""

    root = Path(workspace)
    requirements_path = root / REQUIREMENTS_PATH
    criteria = parse_acceptance_criteria(requirements_path)
    entries: list[CriterionAuditEntry] = []
    for criterion in criteria:
        source, test = _REQUIREMENT_EVIDENCE[criterion.requirement]
        for relative in (source, test, str(BASE_TASKS_PATH)):
            if not (root / relative).is_file():
                raise ValueError(
                    f"cannot classify {criterion.criterion_id}: evidence file is absent: {relative}"
                )
        classification = _classification_for(criterion)
        evidence = [
            EvidenceLocation(
                kind="source",
                path=source,
                detail=f"primary implementation evidence for Requirement {criterion.requirement}",
            ),
            EvidenceLocation(
                kind="test",
                path=test,
                detail=f"direct test evidence for Requirement {criterion.requirement}",
            ),
            EvidenceLocation(
                kind="task",
                path=str(BASE_TASKS_PATH),
                detail="base implementation marker and requirement traceability reference",
            ),
        ]
        if classification == AuditClassification.PARTIAL:
            evidence.append(
                EvidenceLocation(
                    kind="fixture",
                    path="tests/golden/gnatprove/parser-contract/provenance.json",
                    detail="representative fixtures explicitly disclaim pinned-binary capability evidence",
                )
            )
            rationale = (
                "Implementation and synthetic test evidence exist, but no repository evidence proves "
                "the scored behavior against pinned binaries and the required real infrastructure."
            )
        elif classification == AuditClassification.UNREACHABLE:
            evidence.append(
                EvidenceLocation(
                    kind="runtime",
                    path="src/scbench/cli/services.py",
                    detail="runtime requires SCBENCH_APPLICATION_FACTORY but no concrete factory is present",
                )
            )
            rationale = (
                "The component code exists, but the acceptance path is unreachable from the shipped "
                "CLI because no concrete application factory is present."
            )
        else:
            rationale = "Source, focused test, and completed base-task evidence cover this criterion."
        entries.append(
            CriterionAuditEntry(
                criterion_id=criterion.criterion_id,
                acceptance_text=criterion.text,
                classification=classification,
                rationale=rationale,
                evidence=tuple(evidence),
            )
        )
    counts = Counter(entry.classification for entry in entries)
    return CriterionAudit(
        base_requirements_path=str(REQUIREMENTS_PATH),
        base_requirements_sha256=_sha256_file(requirements_path),
        entries=tuple(entries),
        classification_counts={item: counts.get(item, 0) for item in AuditClassification},
    )


def build_historical_baseline(recorded_at: UtcInstant | None = None) -> BaselineRecord:
    return BaselineRecord(
        recorded_at_utc=recorded_at or _utc_milliseconds_now(),
        command=(".venv/bin/python", "-m", "pytest", "-ra"),
        environment={
            "operating_system": "macOS",
            "platform": "darwin",
            "python": "3.14.11",
            "test_runner": "pytest",
            "evidence_origin": "operator-verified pre-reconciliation state",
        },
        totals=BaselineTestTotals(
            collected=432,
            passed=410,
            externally_skipped=21,
            failed=1,
        ),
        failed_test=(
            "tests/property/test_report_distributions.py::"
            "test_property_45_report_distributions_use_exact_report_partitions"
        ),
        failed_property=45,
        skip_prerequisites=(
            "PostgreSQL",
            "Podman",
            "pinned verifier images and fixture roots",
            "scored Linux execution worker",
        ),
        output_references=(
            ".kiro/specs/execute-spark-creusot-study/requirements.md#Introduction",
            ".kiro/specs/spark-creusot-controlled-benchmark/tasks.meta.json#/pbtResults/23.8",
            "tests/property/test_report_distributions.py#Property-45",
        ),
        base_task_states={"1-35": "complete", "36": "in_progress"},
        repository_facts={
            "concrete_application_factory_present": False,
            "release_manifest_is_placeholder": True,
            "fixtures_are_synthetic": True,
            "real_ada_rust_corpus_present": False,
        },
    )


def repository_findings() -> tuple[RepositoryFinding, ...]:
    return (
        RepositoryFinding(
            finding_id="application-factory",
            status="not_found",
            summary="No concrete SCBENCH_APPLICATION_FACTORY implementation exists.",
            evidence=(EvidenceLocation(
                kind="runtime", path="src/scbench/cli/services.py",
                detail="loader requires an environment-selected module:factory and fails when absent",
            ),),
        ),
        RepositoryFinding(
            finding_id="release-manifest",
            status="confirmed",
            summary="The only release manifest is a placeholder template and is not approved.",
            evidence=(EvidenceLocation(
                kind="record", path="images/release-manifest.template.json",
                detail="approval_status is template and identities use REPLACE_ME placeholders",
            ),),
        ),
        RepositoryFinding(
            finding_id="fixture-provenance",
            status="confirmed",
            summary="Tracked GNATprove and Creusot fixtures are synthetic parser-contract evidence.",
            evidence=(
                EvidenceLocation(
                    kind="fixture", path="tests/golden/gnatprove/parser-contract/provenance.json",
                    detail="pinned_binary_capture and capability_evidence are false",
                ),
                EvidenceLocation(
                    kind="fixture", path="tests/golden/creusot/parser-contract/provenance.json",
                    detail="pinned_binary_capture and capability_evidence are false",
                ),
            ),
        ),
        RepositoryFinding(
            finding_id="real-corpus",
            status="not_found",
            summary="No real Ada or Rust benchmark corpus is tracked.",
            evidence=(EvidenceLocation(
                kind="record", path=".gitignore",
                detail="repository inventory contains no tracked .adb, .ads, .gpr, .rs, or Cargo.toml corpus files",
            ),),
        ),
        RepositoryFinding(
            finding_id="study-overlay-readiness",
            status="blocked",
            summary=(
                "Task 2 is not implemented; profile and decision work must not begin until the "
                "Reconcile gate record passes and the orchestrator advances the task."
            ),
            evidence=(EvidenceLocation(
                kind="task", path=str(OVERLAY_SPEC / "tasks.md"),
                detail="Task 1 is in progress and Task 2 remains unchecked",
            ),),
        ),
    )


def _property_definitions(design_path: Path) -> dict[int, str]:
    definitions: dict[int, str] = {}
    for line in design_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^### Property (\d+): (.+)$", line)
        if match:
            definitions[int(match.group(1))] = match.group(2)
    return definitions


def validate_property_metadata(workspace: str | Path) -> tuple[str, ...]:
    """Return exact base/overlay property and task metadata inconsistencies."""

    root = Path(workspace)
    errors: list[str] = []
    base_definitions = _property_definitions(root / BASE_SPEC / "design.md")
    if set(base_definitions) != set(range(1, 55)):
        errors.append("base design must define Properties 1-54 exactly once")
    annotations: dict[int, int] = Counter()
    for path in sorted((root / "tests/property").glob("test_*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(
                r"# Feature: spark-creusot-controlled-benchmark, Property (\d+): (.+)",
                line,
            )
            if match:
                number = int(match.group(1))
                annotations[number] += 1
                if base_definitions.get(number) != match.group(2):
                    errors.append(f"{path.relative_to(root)} has a nonexact Property {number} title")
    missing = sorted(set(range(1, 55)) - set(annotations))
    if missing:
        errors.append(f"base property annotations are missing Properties {missing}")
    overlay_definitions = _property_definitions(root / OVERLAY_SPEC / "design.md")
    if set(overlay_definitions) != set(range(1, 19)):
        errors.append("overlay design must define Properties 1-18 exactly once")
    for metadata in (root / BASE_SPEC / "tasks.meta.json", root / OVERLAY_SPEC / "tasks.meta.json"):
        try:
            document = json.loads(metadata.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            errors.append(f"{metadata.relative_to(root)} is invalid JSON: {error}")
            continue
        if not isinstance(document.get("pbtResults"), dict):
            errors.append(f"{metadata.relative_to(root)} lacks a pbtResults object")
    return tuple(errors)


def validate_spec_formats(workspace: str | Path) -> tuple[str, ...]:
    """Validate feature configs, required sections, criterion coverage, and task JSON blocks."""

    root = Path(workspace)
    errors: list[str] = []
    for spec in (BASE_SPEC, OVERLAY_SPEC):
        for name in ("requirements.md", "design.md", "tasks.md", "tasks.meta.json", ".config.kiro"):
            if not (root / spec / name).is_file():
                errors.append(f"{spec / name} is missing")
        config_path = root / spec / ".config.kiro"
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            if config.get("specType") != "feature":
                errors.append(f"{config_path.relative_to(root)} must have specType feature")
        except (OSError, json.JSONDecodeError) as error:
            errors.append(f"{config_path.relative_to(root)} is invalid JSON: {error}")
        for name, heading in (
            ("requirements.md", "# Requirements Document"),
            ("design.md", "# Design Document"),
            ("tasks.md", "# Implementation Plan:"),
        ):
            text = (root / spec / name).read_text(encoding="utf-8")
            if heading not in text:
                errors.append(f"{spec / name} lacks {heading!r}")
    try:
        criteria = parse_acceptance_criteria(root / REQUIREMENTS_PATH)
        if len(criteria) != 425:
            errors.append(f"base acceptance criterion count changed from 425 to {len(criteria)}")
    except ValueError as error:
        errors.append(str(error))
    return tuple(errors)


def evaluate_phase_gate(
    *,
    test_summary: TestSummary,
    format_errors: tuple[str, ...],
    metadata_errors: tuple[str, ...],
    report_hash: Hash | None,
    evaluated_at: UtcInstant | None = None,
) -> PhaseGateRecord:
    criteria = {
        "zero_available_test_failures": not test_summary.available_failures,
        "valid_spec_formats": not format_errors,
        "consistent_task_and_pbt_metadata": not metadata_errors,
        "content_hashed_reconciliation_report": report_hash is not None,
    }
    unmet = tuple(sorted(name for name, passed in criteria.items() if not passed))
    return PhaseGateRecord(
        evaluation_number=1,
        evaluated_at_utc=evaluated_at or _utc_milliseconds_now(),
        status=PhaseGateStatus.PASSED if not unmet else PhaseGateStatus.BLOCKED,
        criteria=criteria,
        unmet=unmet,
        evidence_references=(
            test_summary.output_reference,
            "study/reconciliation/manifest.json",
            str(BASE_SPEC / "tasks.meta.json"),
            str(OVERLAY_SPEC / "tasks.meta.json"),
        ),
    )


def build_reconciliation_report(
    *,
    generated_at: UtcInstant,
    baseline_hash: Hash,
    audit_hash: Hash,
    test_summary_hash: Hash,
    prerequisite_summary_hash: Hash,
    findings_hash: Hash,
    audit: CriterionAudit,
    format_errors: tuple[str, ...],
    metadata_errors: tuple[str, ...],
    tests_passed: bool,
) -> ReconciliationReport:
    return ReconciliationReport(
        generated_at_utc=generated_at,
        baseline_hash=baseline_hash,
        criterion_audit_hash=audit_hash,
        test_summary_hash=test_summary_hash,
        prerequisite_summary_hash=prerequisite_summary_hash,
        findings_hash=findings_hash,
        classification_counts=audit.classification_counts,
        property_metadata_consistent=not metadata_errors,
        base_spec_format_valid=not any(str(BASE_SPEC) in error or "base" in error for error in format_errors),
        overlay_spec_format_valid=not any(str(OVERLAY_SPEC) in error or "overlay" in error for error in format_errors),
        base_task_36_eligible_for_completion=(
            tests_passed and not format_errors and not metadata_errors
        ),
    )


def _artifact_bytes(role: str, domain: str, record: StrictModel | tuple[StrictModel, ...]) -> tuple[bytes, Hash]:
    if isinstance(record, tuple):
        payload: object = [item.model_dump(mode="json") for item in record]
    else:
        payload = record.model_dump(mode="json")
    payload_bytes = canonical_payload_bytes(payload)
    digest = Hash.from_hex(content_hash(domain, payload_bytes))
    envelope = ArtifactEnvelope(
        role=role,
        domain=domain,
        content_hash=digest,
        record=payload if isinstance(payload, dict) else {"items": payload},
    )
    return canonical_payload_bytes(envelope.model_dump(mode="json")) + b"\n", digest


def generate_reconciliation_artifacts(
    workspace: str | Path,
    *,
    baseline: BaselineRecord,
    audit: CriterionAudit,
    test_summary: TestSummary,
    prerequisites: tuple[PrerequisiteBlock, ...],
    findings: tuple[RepositoryFinding, ...],
    format_errors: tuple[str, ...],
    metadata_errors: tuple[str, ...],
    generated_at: UtcInstant | None = None,
) -> tuple[ReconciliationManifest, PhaseGateRecord]:
    """Write deterministic role files and content-addressed copies under study/reconciliation."""

    root = Path(workspace)
    generated_at = generated_at or _utc_milliseconds_now()
    output = root / "study/reconciliation"
    objects = output / "objects/sha256"
    objects.mkdir(parents=True, exist_ok=True)
    records: list[tuple[str, str, StrictModel | tuple[StrictModel, ...]]] = [
        ("baseline", "study-reconciliation-baseline-v1", baseline),
        ("criterion-audit", "study-reconciliation-criterion-audit-v1", audit),
        ("test-summary", "study-reconciliation-test-summary-v1", test_summary),
        ("prerequisite-summary", "study-reconciliation-prerequisites-v1", prerequisites),
        ("repository-findings", "study-reconciliation-findings-v1", findings),
    ]
    entries: list[ArtifactEntry] = []
    hashes: dict[str, Hash] = {}
    for role, domain, record in records:
        payload, digest = _artifact_bytes(role, domain, record)
        hashes[role] = digest
        friendly = output / f"{role}.{digest.hex}.json"
        object_path = objects / digest.hex
        friendly.write_bytes(payload)
        if object_path.exists() and object_path.read_bytes() != payload:
            raise ValueError(f"content-address collision for {digest.hex}")
        object_path.write_bytes(payload)
        entries.append(ArtifactEntry(
            role=role,
            path=str(friendly.relative_to(root)),
            domain=domain,
            content_hash=digest,
            byte_sha256=Hash.from_hex(hashlib.sha256(payload).hexdigest()),
            byte_size=len(payload),
        ))
    report = build_reconciliation_report(
        generated_at=generated_at,
        baseline_hash=hashes["baseline"],
        audit_hash=hashes["criterion-audit"],
        test_summary_hash=hashes["test-summary"],
        prerequisite_summary_hash=hashes["prerequisite-summary"],
        findings_hash=hashes["repository-findings"],
        audit=audit,
        format_errors=format_errors,
        metadata_errors=metadata_errors,
        tests_passed=not test_summary.available_failures,
    )
    report_bytes, report_hash = _artifact_bytes(
        "reconciliation-report", "study-reconciliation-report-v1", report
    )
    report_path = output / f"reconciliation-report.{report_hash.hex}.json"
    report_path.write_bytes(report_bytes)
    (objects / report_hash.hex).write_bytes(report_bytes)
    entries.append(ArtifactEntry(
        role="reconciliation-report",
        path=str(report_path.relative_to(root)),
        domain="study-reconciliation-report-v1",
        content_hash=report_hash,
        byte_sha256=Hash.from_hex(hashlib.sha256(report_bytes).hexdigest()),
        byte_size=len(report_bytes),
    ))
    gate = evaluate_phase_gate(
        test_summary=test_summary,
        format_errors=format_errors,
        metadata_errors=metadata_errors,
        report_hash=report_hash,
        evaluated_at=generated_at,
    )
    gate_bytes, gate_hash = _artifact_bytes(
        "phase-gate", "study-reconciliation-phase-gate-v1", gate
    )
    gate_path = output / f"phase-gate.{gate_hash.hex}.json"
    gate_path.write_bytes(gate_bytes)
    (objects / gate_hash.hex).write_bytes(gate_bytes)
    entries.append(ArtifactEntry(
        role="phase-gate",
        path=str(gate_path.relative_to(root)),
        domain="study-reconciliation-phase-gate-v1",
        content_hash=gate_hash,
        byte_sha256=Hash.from_hex(hashlib.sha256(gate_bytes).hexdigest()),
        byte_size=len(gate_bytes),
    ))
    manifest = ReconciliationManifest(
        generated_at_utc=generated_at,
        artifacts=tuple(entries),
    )
    manifest_payload = canonical_payload_bytes(manifest.model_dump(mode="json", exclude={"manifest_hash"}))
    manifest_hash = Hash.from_hex(content_hash("study-reconciliation-manifest-v1", manifest_payload))
    manifest = manifest.model_copy(update={"manifest_hash": manifest_hash})
    manifest_bytes = canonical_payload_bytes(manifest.model_dump(mode="json")) + b"\n"
    (output / "manifest.json").write_bytes(manifest_bytes)
    (output / f"manifest.{manifest_hash.hex}.json").write_bytes(manifest_bytes)
    return manifest, gate
