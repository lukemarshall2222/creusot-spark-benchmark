from __future__ import annotations

import copy
import json
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from scbench.config import (
    CONFIGURATION_SCHEMA_VERSION,
    ApprovalRunKind,
    ExperimentConfiguration,
    InMemoryConfigurationRegistry,
    check_configuration_approval,
    expand_configuration,
    experiment_configuration_json_schema,
    load_experiment_configuration,
    lock_experiment_configuration,
)
from scbench.core import ExclusionFlagReason, content_hash


def _hash(seed: str) -> dict[str, str]:
    return {"algorithm": "sha256", "hex": content_hash("test-fixture-v1", seed.encode())}


def _rule(name: str) -> dict[str, Any]:
    return {"id": name, "version": "1", "content_hash": _hash(name)}


def _approved(value: Any) -> dict[str, Any]:
    return {"status": "approved", "value": value}


def _solver(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "reported_version": "1.0",
        "executable_hash": _hash(f"{name}-executable"),
        "runtime_closure_hash": _hash(f"{name}-closure"),
        "runtime_closure": [],
        "version_probe": [name, "--version"],
        "version_probe_timeout": "1s",
    }


def _strategy_mode(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "adapter_id": "adapter",
        "command_template": [name, "--prove"],
        "effective_limit_evidence": "process-telemetry",
        "fixture_hash": _hash(f"{name}-fixture"),
    }


def configuration_data() -> dict[str, Any]:
    tolerance = {"absolute": "1.00", "relative": "0.05"}
    return {
        "schema_version": CONFIGURATION_SCHEMA_VERSION,
        "configuration_version": "study-1",
        "controller": {
            "macos_support_pairs": _approved(
                [{"macos_release": "14.0", "architecture": "arm64"}]
            ),
            "path_portability": {
                "rule_id": "portable-posix",
                "version": "1",
                "unicode_normalization": "NFC",
                "case_folding": "unicode-default",
                "linux_incompatible_names": ["lost+found"],
                "maximum_segment_utf8_bytes": 255,
                "executable_designation": "boolean",
            },
            "dependencies": [],
            "service_endpoints": [
                {
                    "endpoint_id": "results",
                    "service_type": "results-store",
                    "location_kind": "macos",
                    "transport": "postgresql",
                    "endpoint_identity": "postgresql://results",
                    "authenticated_peer_identity": "spiffe://scbench/results",
                    "credential_reference": {
                        "reference_id": "keychain/results",
                        "rotation_policy_ref": "rotation/results",
                    },
                },
                {
                    "endpoint_id": "archive",
                    "service_type": "raw-artifact-archive",
                    "location_kind": "remote",
                    "transport": "https",
                    "endpoint_identity": "https://archive.invalid",
                    "authenticated_peer_identity": "spiffe://scbench/archive",
                },
            ],
            "workers": [],
            "worker_trust_policy": _approved(
                {
                    "approved_protocol_versions": ["worker-v1"],
                    "authorized_worker_identities": ["spiffe://scbench/worker-1"],
                    "authorized_controller_identities": ["spiffe://scbench/controller"],
                    "certificate_issuer_references": ["ca/scbench-test"],
                    "certificate_rotation_reference": {
                        "reference_id": "test/worker-certificates",
                        "rotation_policy_ref": "rotation/test",
                    },
                    "revocation_policy_reference": "revocation/test",
                    "evidence_trust_mode": "content-hash-root",
                    "replay_mode": "sequence",
                    "allow_authenticated_unix_socket": True,
                    "unix_uid_identities": {"1000": "spiffe://scbench/worker-1"},
                }
            ),
            "local_worker_providers": _approved([]),
            "virtualized_timing_hardware_classes": _approved([]),
            "local_worker_platforms": _approved(
                {"native_image_platforms": [], "emulated_platform_pairs": []}
            ),
            "default_data_services": _approved(
                {
                    "results_store_endpoint_id": "results",
                    "raw_artifact_archive_endpoint_id": "archive",
                }
            ),
        },
        "tools": {},
        "adapters": {},
        "hardware_classes": {},
        "task_settings": {},
        "controlled_strategy_modes": _approved({}),
        "out_of_box_defaults": {},
        "solvers": {
            "shared_solver_set": _approved([]),
            "launcher_policy": _approved(
                {
                    "allow_launchers": False,
                    "require_complete_interpreter_chain": True,
                    "allowed_launcher_hashes": [],
                }
            ),
            "drivers": [],
        },
        "proof_policies": {
            "affecting_switches": {},
            "cache_locations": [],
            "certificate_mode": _approved(
                {
                    "creusot_mode": "why3find-force",
                    "gnatprove_session_hints": "ignore",
                    "gnatprove_manifest_hints": "ignore",
                }
            ),
        },
        "execution": {
            "test_configurations": [],
            "normal_completion_exit_statuses": {},
            "expected_artifact_lists": [],
        },
        "build_code_policy": {
            "crate_allowlist": ["z-crate", "a-crate"],
            "vendored_crates": [],
            "procedural_macro_allowlist": [],
            "allow_build_rs": False,
            "require_hashed_cargo_lock": True,
            "ada": {
                "allow_external_commands": False,
                "allowed_imported_projects": [],
                "allowed_tool_packages": [],
            },
        },
        "tracer_policy": {
            "tracer": "exec-observer",
            "approved_privileges": ["CAP_BPF"],
            "executable_hash": _hash("tracer"),
            "captures_exec_exit": True,
        },
        "vocabularies": {
            "feature_tags": {"version": "1", "values": []},
            "expected_errors": {"version": "1", "values": []},
            "expressibility_rationales": {"version": "1", "values": []},
        },
        "rules": {
            "goal_outcome_mappings": {},
            "goal_category_mappings": {},
            "goal_counting_stage": "pre-split",
            "classification_rules": {},
            "escape_hatch_catalogs": {},
            "encoding_counting_rules": {},
            "interactive_proof_rules": {},
            "borrow_attribution_rules": {},
            "aorte_goal_sets": {},
            "specification_extraction_rules": {},
            "goal_matching_rules": None,
        },
        "participants": {
            "participant_count": _approved(8),
            "experience_scale": {"rule": _rule("experience"), "minimum": 0, "maximum": 5},
            "required_metadata": _approved(["arm", "training-hours"]),
            "counterbalancing": _approved(
                {
                    "kind": "latin-square",
                    "novice_participants_per_position": 1,
                    "design_ref": _rule("counterbalancing"),
                }
            ),
            "training_hour_tolerance": _approved("0.5"),
            "effort_clock": _approved(
                {
                    "start_event": "task-start",
                    "end_event": "milestone-commit-time",
                    "count_refused_requests": False,
                    "time_counting_rule": _rule("effort-clock"),
                }
            ),
            "pilot_participant_ids": [],
            "pilot_run_ids": [],
        },
        "mutations": {
            "mutations_per_kind": _approved({}),
            "solver_accepts_random_seed": {},
            "alternative_solvers": [],
            "generator_versions": {},
            "control_replay": _approved(
                {
                    "required": True,
                    "exclude_control_from_mutation_counts": True,
                    "failed_control_action": "exclude-not-comparable",
                }
            ),
        },
        "maintenance": {
            "repair_time_budget": _approved("2h"),
            "source_tracks": _approved([6]),
            "patch_authorship_policy": _approved("independent-author"),
            "stop_after_unrepaired": _approved(True),
            "series_condition_policy": _approved("separate-by-condition"),
        },
        "performance": {
            "measured_repetitions": 5,
            "warmup_repetitions": 1,
            "per_repetition_time_limit": "2s",
            "noise_threshold": "0.05",
            "runtime_measure": "elapsed-wall-clock",
            "unit": "milliseconds",
            "quartile_method": "linear",
            "variants": [],
            "qualifying_run": _approved(
                {"condition": "controlled", "property_level": "functional correctness"}
            ),
            "require_exclusive_host": _approved(True),
        },
        "statistics": {
            "verification_repetitions": _approved(3),
            "confidence_level": "0.95",
            "correction_method": "holm",
            "headline_unit_rule": _approved("first-eligible-run"),
            "split_mixed_configuration_versions": True,
        },
        "exports": {
            "schemas": [],
            "unavailable_marker": "unavailable",
            "not_applicable_marker": "not_applicable",
            "deidentification_policy": _approved(_rule("deidentification")),
        },
        "reproduction": {
            "timing_tolerance": copy.deepcopy(tolerance),
            "goal_count_tolerance": copy.deepcopy(tolerance),
            "solver_time_tolerance": copy.deepcopy(tolerance),
            "allow_hardware_class_difference": _approved(False),
        },
    }


def dump_yaml(data: dict[str, Any]) -> str:
    output = StringIO()
    yaml = YAML()
    yaml.default_flow_style = False
    yaml.dump(data, output)
    return output.getvalue()


def error_codes(source: str) -> set[str]:
    return {error.code for error in load_experiment_configuration(source).errors}


def test_loader_reports_duplicate_and_unknown_keys_together_with_paths() -> None:
    source = dump_yaml(configuration_data())
    source += "configuration_version: duplicate\nunknown_section: true\n"

    result = load_experiment_configuration(source)

    assert result.configuration is None
    assert "duplicate-key" in {error.code for error in result.errors}
    assert "extra_forbidden" in {error.code for error in result.errors}
    assert all(error.path.startswith("$") for error in result.errors)
    assert "$.configuration_version" in {error.path for error in result.errors}
    assert "$.unknown_section" in {error.path for error in result.errors}


def test_loader_rejects_yaml_anchors_and_aliases() -> None:
    source = dump_yaml(configuration_data()) + "anchored: &value true\naliased: *value\n"

    codes = error_codes(source)

    assert {"yaml-anchor", "yaml-alias"} <= codes


def test_loader_rejects_implicit_timestamps_non_finite_and_plain_large_numbers() -> None:
    source = dump_yaml(configuration_data())
    source = source.replace("configuration_version: study-1", "configuration_version: 2025-01-02")
    source = source.replace("measured_repetitions: 5", "measured_repetitions: 9007199254740992")
    source = source.replace("warmup_repetitions: 1", "warmup_repetitions: .nan")

    codes = error_codes(source)

    assert "implicit-timestamp" in codes
    assert "plain-large-integer" in codes
    assert "non-finite-number" in codes


def test_loader_rejects_plain_decimal_for_decimal_string_field() -> None:
    source = dump_yaml(configuration_data()).replace("noise_threshold: '0.05'", "noise_threshold: 0.05")

    result = load_experiment_configuration(source)

    assert result.configuration is None
    assert any(error.path == "$.performance.noise_threshold" for error in result.errors)
    assert any("strings" in error.message for error in result.errors)


def test_schema_contains_every_task_2_configuration_section() -> None:
    properties = set(experiment_configuration_json_schema()["properties"])

    assert {
        "controller",
        "tools",
        "adapters",
        "hardware_classes",
        "task_settings",
        "controlled_strategy_modes",
        "conditions",
        "out_of_box_defaults",
        "solvers",
        "proof_policies",
        "execution",
        "build_code_policy",
        "tracer_policy",
        "vocabularies",
        "rules",
        "participants",
        "mutations",
        "maintenance",
        "performance",
        "statistics",
        "exports",
        "reproduction",
    } <= properties


def test_checked_in_schema_matches_generated_schema_and_version() -> None:
    schema_path = (
        Path(__file__).parents[2]
        / "src/scbench/config/schemas/experiment-configuration-schema-v1.json"
    )

    stored = json.loads(schema_path.read_text(encoding="utf-8"))

    assert stored == experiment_configuration_json_schema()
    assert stored["properties"]["schema_version"]["const"] == CONFIGURATION_SCHEMA_VERSION


def test_expansion_is_idempotent_and_normalizes_duration_and_set_like_values() -> None:
    data = configuration_data()
    data["solvers"]["shared_solver_set"]["value"] = [_solver("z3"), _solver("cvc5")]
    data["controlled_strategy_modes"]["value"] = {
        "GNATprove": [_strategy_mode("preferred"), _strategy_mode("fallback")]
    }
    model = ExperimentConfiguration.model_validate(data)

    first = expand_configuration(model)
    second = expand_configuration(first)
    reversed_data = configuration_data()
    reversed_data["solvers"]["shared_solver_set"]["value"] = [_solver("cvc5"), _solver("z3")]
    reversed_expansion = expand_configuration(reversed_data)

    assert second == first
    assert (
        first["solvers"]["shared_solver_set"]["value"]
        == reversed_expansion["solvers"]["shared_solver_set"]["value"]
    )
    assert first["performance"]["per_repetition_time_limit"] == 2_000
    assert first["maintenance"]["repair_time_budget"]["value"] == 7_200_000
    assert first["build_code_policy"]["crate_allowlist"] == ["a-crate", "z-crate"]
    assert [
        mode["name"]
        for mode in first["controlled_strategy_modes"]["value"]["GNATprove"]
    ] == ["preferred", "fallback"]


def test_lock_hash_is_stable_under_yaml_key_reordering_and_registry_stores_source() -> None:
    data = configuration_data()
    reordered = dict(reversed(list(data.items())))
    registry = InMemoryConfigurationRegistry()

    first = lock_experiment_configuration(dump_yaml(data), registry)
    second = lock_experiment_configuration(dump_yaml(reordered))

    assert first.configuration_hash == second.configuration_hash
    assert first.lock_document == second.lock_document
    assert first.source_yaml != second.source_yaml
    assert registry.get_by_hash(first.configuration_hash.hex) == first
    assert registry.get_by_version("study-1") == first
    assert json.loads(first.lock_document)["performance"]["per_repetition_time_limit"] == 2_000


def test_approval_check_names_every_proposed_dependency_and_marks_pilot() -> None:
    data = configuration_data()
    data["participants"]["training_hour_tolerance"]["status"] = "proposed"
    data["performance"]["qualifying_run"]["status"] = "proposed"
    configuration = ExperimentConfiguration.model_validate(data)
    dependencies = ["participants", "performance"]

    study = check_configuration_approval(configuration, ApprovalRunKind.STUDY, dependencies)
    pilot = check_configuration_approval(configuration, ApprovalRunKind.PILOT, dependencies)

    assert not study.allowed
    assert study.proposed_fields == (
        "participants.training_hour_tolerance",
        "performance.qualifying_run",
    )
    assert all(path in " ".join(study.failure_reasons) for path in study.proposed_fields)
    assert pilot.allowed and pilot.pilot
    assert pilot.proposed_fields == study.proposed_fields
    assert pilot.exclusion_flags == (ExclusionFlagReason.PILOT,)
