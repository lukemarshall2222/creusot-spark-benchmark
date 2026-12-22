"""Deterministic provisional study configuration overlay."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from typing import Any

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, canonical_payload_bytes, content_hash
from scbench.study.models import DecisionLedger, StudyConfigurationLock, StudyProfile, ValidationDiagnostic, ValidationResult


class StudyPolicy(StrictModel):
    """Schema for every policy frozen during the Decide phase."""

    experimental_conditions: tuple[str, ...]
    property_levels: tuple[str, ...]
    corpus: dict[str, Any]
    solver_policy: dict[str, Any]
    proof_policy: dict[str, Any]
    execution_policy: dict[str, Any]
    mutation_policy: dict[str, Any]
    maintenance_policy: dict[str, Any]
    performance_policy: dict[str, Any]
    reproduction_policy: dict[str, Any]
    analysis_policy: dict[str, Any]

    @model_validator(mode="after")
    def exact_required_values(self) -> "StudyPolicy":
        if self.experimental_conditions != ("controlled", "out-of-the-box"):
            raise ValueError("both experimental conditions are required")
        if self.property_levels != ("AoRTE", "functional correctness"):
            raise ValueError("both Property Levels are required")
        counts = self.mutation_policy["counts"]
        if sum(counts.values()) != 18:
            raise ValueError("Track 5 requires exactly 18 configured mutations")
        return self


class ProvisionalStudyConfiguration(StrictModel):
    schema_version: str = "provisional-study-configuration-v1"
    configuration_version: str = Field(min_length=1)
    base_configuration: dict[str, Any]
    study_profile_hash: Hash
    decision_ledger_hash: Hash
    approvals: dict[str, Any]
    policy: StudyPolicy


def _approved(value: Any) -> dict[str, Any]:
    return {"status": "approved", "value": value}


def provisional_policy() -> StudyPolicy:
    """Return the approved, capability-honest policy required by Requirement 2."""

    tracks = {
        "track1": ("T1-BINARY-SEARCH", "T1-INSERTION-SORT", "T1-BINARY-HEAP", "T1-EUCLIDEAN-GCD"),
        "track2": ("T2-LIST-REVERSE", "T2-BST-INSERT", "T2-MUTATE-WHILE-ITERATING", "T2-RETURN-MUTABLE-REFERENCE", "T2-DOUBLY-LINKED-LIST"),
        "track3": ("T3-FIELD-CARRY-NORMALIZE", "T3-SHA256-ROUND", "T3-CHACHA20-QUARTER-ROUND", "T3-BOUNDED-INTEGER-PARSE"),
        "track4": ("T4-MESSAGE-DECODER", "T4-RING-BUFFER"),
        "track7": ("T7-BOUNDED-PRODUCER-CONSUMER-QUEUE", "T7-SHARED-COUNTER"),
    }
    track5 = (
        "T1-BINARY-SEARCH", "T1-INSERTION-SORT", "T2-LIST-REVERSE", "T2-BST-INSERT",
        "T3-SHA256-ROUND", "T3-CHACHA20-QUARTER-ROUND", "T4-MESSAGE-DECODER", "T4-RING-BUFFER",
    )
    changes = {
        "T1-BINARY-SEARCH": ("CR-BS-FIRST", "CR-BS-INSERTION", "CR-BS-SUBRANGE"),
        "T2-BST-INSERT": ("CR-BST-REJECT-DUP", "CR-BST-UPDATE", "CR-BST-MEMBER"),
        "T3-BOUNDED-INTEGER-PARSE": ("CR-PARSE-PLUS", "CR-PARSE-HEX", "CR-PARSE-UNDERSCORE"),
        "T4-RING-BUFFER": ("CR-RING-PEEK", "CR-RING-BULK", "CR-RING-OVERWRITE"),
    }
    return StudyPolicy(
        experimental_conditions=("controlled", "out-of-the-box"),
        property_levels=("AoRTE", "functional correctness"),
        corpus={
            "tracks": tracks,
            "track3_property_levels": ("AoRTE", "functional correctness"),
            "track4_property_levels": ("AoRTE",),
            "track5_tasks": track5,
            "track6_changes": changes,
            "reference_solutions_only": True,
        },
        solver_policy={
            "controlled_candidates": ("cvc5", "Z3"),
            "selection_rule": "largest-exact-common-compatible-subset",
            "minimum_selected": 1,
            "compatibility_evidence_required": True,
            "compatibility_state": "not-yet-evaluated",
            "no_success_claim_before_probe": True,
            "attempts_per_solver_root_goal": 1,
            "counting_unit": "pre-transformation-root-proof-goal",
            "execution_order": "sequential",
        },
        proof_policy={
            "automatic_only": True,
            "interactive_proof": "forbidden",
            "study_authored_assume_trusted_unsafe_unverified": "forbidden",
            "adapter_declared_pinned_tool_or_library_axioms": "allowed-with-catalog-evidence",
            "external_cache": "cold",
            "committed_proof_state": "force-reconstruction-if-capability-proven-otherwise-block",
            "automated_specification_check_replaces_sign_off": True,
        },
        execution_policy={
            "timing_platform": "native-linux",
            "timing_worker_reservation": "exclusive",
            "parallel_solver_attempts": False,
        },
        mutation_policy={
            "counts": {
                "source_identifier_rename": 3,
                "declaration_reorder": 3,
                "query_symbol_rename": 3,
                "assertion_shuffle": 3,
                "solver_seed": 5,
                "alternative_solver_version": 1,
            },
            "configured_total_before_applicability": 18,
            "sweep_attempts_per_solver_root_goal": 1,
            "control_replay_required": True,
        },
        maintenance_policy={
            "reported_metrics": (
                "broken_goals", "new_goals", "removed_goals", "line_class_additions",
                "line_class_deletions", "specification_hash_changes",
            ),
            "repair_execution_timeout_minutes": 60,
            "report_repair_elapsed_time": False,
            "report_repair_invocation_count": False,
            "conditions": ("controlled", "out-of-the-box"),
        },
        performance_policy={
            "measured_repetitions": 30,
            "warmups": 5,
            "selection": "first-fully-verified-automatic-reference-commit",
            "baseline_languages": {
                "algorithm_and_borrow": "plain Rust",
                "crypto_and_aorte": "C",
                "task_exception_requires_rationale": True,
            },
            "timing_scope": "computation-only-elapsed-wall-clock",
            "pilot_may_freeze_replacements": True,
        },
        reproduction_policy={
            "eligible_fraction": "0.10",
            "rounding": "analysis-plan",
            "minimum": 20,
            "maximum": 100,
            "available_population_cap": True,
        },
        analysis_policy={
            "default": "descriptive-distributions-and-paired-effect-sizes",
            "inferential_claims": "only-if-preregistered",
            "condition_partition": True,
            "property_level_partition": True,
        },
    )


def count_unapproved_values(value: Any) -> int:
    """Count approval wrappers that are not approved, recursively."""

    if isinstance(value, Mapping):
        count = int(value.get("status") not in {None, "approved"})
        return count + sum(count_unapproved_values(child) for child in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return sum(count_unapproved_values(child) for child in value)
    return 0


class StudyConfigBuilder:
    """Copy a Base configuration, apply the study overlay, and hash canonical bytes."""

    def build(
        self,
        base_configuration: Mapping[str, Any],
        profile: StudyProfile,
        decisions: DecisionLedger,
        *,
        configuration_version: str = "execute-spark-creusot-study-decide-v1",
        release_lock_hash: Hash | None = None,
    ) -> StudyConfigurationLock:
        base_copy = copy.deepcopy(dict(base_configuration))
        base_bytes = canonical_payload_bytes(base_copy)
        base_hash = Hash.from_hex(content_hash("base-configuration-v1", base_bytes))
        policy = provisional_policy()
        approvals = {
            "study_profile": _approved(profile.content_hash),
            "decision_ledger": _approved(decisions.content_hash),
            "solver_candidate_policy": _approved("fail-closed-real-compatibility-selection"),
            "proof_policy": _approved("automatic-cold-force-reconstruction"),
            "mutation_policy": _approved("eighteen-before-applicability"),
            "performance_policy": _approved("pilot-tunable-30-and-5"),
            "reproduction_policy": _approved("ten-percent-bounded"),
            "analysis_policy": _approved("descriptive-and-paired"),
        }
        configuration = ProvisionalStudyConfiguration(
            configuration_version=configuration_version,
            base_configuration=base_copy,
            study_profile_hash=profile.content_hash,
            decision_ledger_hash=decisions.content_hash,
            approvals=approvals,
            policy=policy,
        )
        document = canonical_payload_bytes(configuration.model_dump(mode="json"))
        sha256 = Hash.from_hex(hashlib.sha256(document).hexdigest())
        return StudyConfigurationLock(
            configuration_version=configuration_version,
            base_configuration_hash=base_hash,
            study_profile_hash=profile.content_hash,
            decision_ledger_hash=decisions.content_hash,
            release_lock_hash=release_lock_hash,
            canonical_lock_ref="study/configuration/study-configuration-lock.json",
            canonical_lock_sha256=sha256,
            lock_document=document.decode("utf-8"),
            all_fields_approved=count_unapproved_values(configuration.model_dump(mode="python")) == 0,
        )

    def validate_approved(self, lock: StudyConfigurationLock) -> ValidationResult:
        diagnostics: list[ValidationDiagnostic] = []
        try:
            payload = json.loads(lock.lock_document)
            ProvisionalStudyConfiguration.model_validate(payload)
        except Exception as error:
            diagnostics.append(ValidationDiagnostic(
                code="invalid-study-configuration",
                path="lock_document",
                message=f"{type(error).__name__}: {error}",
            ))
            payload = {}
        if payload and count_unapproved_values(payload):
            diagnostics.append(ValidationDiagnostic(
                code="unapproved-value",
                path="lock_document",
                message="one or more approval wrappers are not approved",
            ))
        observed_sha = Hash.from_hex(hashlib.sha256(lock.lock_document.encode("utf-8")).hexdigest())
        if observed_sha != lock.canonical_lock_sha256:
            diagnostics.append(ValidationDiagnostic(
                code="lock-hash-mismatch",
                path="canonical_lock_sha256",
                message="canonical lock bytes do not match their SHA-256",
            ))
        if not lock.all_fields_approved:
            diagnostics.append(ValidationDiagnostic(
                code="approval-flag-false",
                path="all_fields_approved",
                message="configuration lock is not fully approved",
            ))
        return ValidationResult(valid=not diagnostics, diagnostics=tuple(diagnostics))
