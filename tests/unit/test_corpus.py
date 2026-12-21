from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from tests.corpus_helpers import hash_data, make_configuration, task_data
from scbench.core import Hash, Track
from scbench.corpus import (
    BaselineLanguage,
    InMemoryTaskRegistry,
    TaskDefinition,
    TaskRegistrationError,
    TaskResolutionError,
    TaskVersionReference,
    UnchangedVersionPolicy,
    task_content_hash,
    validate_task_definition,
)


def test_task_models_capture_binary_vectors_workload_and_baseline_language() -> None:
    data = task_data(track=Track.OWNERSHIP_AND_MUTABLE_BORROWS)
    data["test_vectors"][0]["input"] = {
        "kind": "binary",
        "content_hash": hash_data("binary-input"),
        "media_type": "application/octet-stream",
        "byte_size": 8,
    }

    task = TaskDefinition.model_validate(data)

    assert task.test_vectors[0].input.kind == "binary"
    assert task.workload.inputs[0].expected_output.kind == "json"
    assert task.unverified_baseline.language == BaselineLanguage.PLAIN_RUST
    with pytest.raises(ValidationError):
        TaskDefinition.model_validate({**data, "unexpected": True})


def test_validation_collects_independent_structural_track_vector_and_reference_errors() -> None:
    configuration = make_configuration()
    data = task_data(track=Track.CONCURRENCY_COVERAGE)
    del data["task_id"]
    data["integer_semantics"] = "approximate"
    data["property_levels"] = []
    data["feature_tags"] = ["unknown feature"]
    data["concurrency_properties"] = []
    data["test_vectors"][0]["expected_error"] = {"kind": "unknown-error"}
    data["workload"]["inputs"] = []
    data["prover_settings"] = data["prover_settings"][:1]
    data["prover_settings"][0]["settings_id"] = "absent"

    result = validate_task_definition(data, configuration)
    codes = {error.code for error in result.errors}

    assert result.definition is None
    assert {
        "missing-field",
        "invalid-value",
        "empty-field",
        "unknown-feature-tag",
        "missing-concurrency-properties",
        "expected-result-cardinality",
        "unknown-expected-error",
        "empty-workload",
        "missing-prover-settings-reference",
        "unresolved-prover-settings-reference",
    } <= codes


def test_registration_is_atomic_on_validation_and_version_conflicts() -> None:
    configuration = make_configuration()
    registry = InMemoryTaskRegistry()
    invalid = task_data()
    invalid["test_vectors"] = []

    with pytest.raises(TaskRegistrationError) as invalid_error:
        registry.register_task(invalid, configuration)
    assert {error.code for error in invalid_error.value.errors} >= {"no-test-vectors"}
    assert len(registry) == 0

    original = registry.register_task(task_data(), configuration)
    conflict = task_data()
    conflict["neutral_specification"]["statement"] = "Different semantics."
    with pytest.raises(TaskRegistrationError) as conflict_error:
        registry.register_task(conflict, configuration)

    assert {error.code for error in conflict_error.value.errors} == {"task-version-conflict"}
    assert len(registry) == 1
    assert registry.resolve_task_version("task", "1") == original


def test_versioning_preserves_prior_versions_and_applies_no_change_policy() -> None:
    configuration = make_configuration()
    registry = InMemoryTaskRegistry()
    first = registry.register_task(task_data(), configuration)
    unchanged = task_data(version="2")

    with pytest.raises(TaskRegistrationError, match="unchanged content"):
        registry.register_task(unchanged, configuration)
    assert len(registry) == 1

    changed = task_data(version="2")
    changed["neutral_specification"]["statement"] = "Return the revised result."
    second = registry.register_task(changed, configuration)

    assert registry.resolve_task_version("task", "1") == first
    assert registry.resolve_reference(TaskVersionReference(task_id="task", version="2")) == second
    assert first.content_hash != second.content_hash
    with pytest.raises(TaskResolutionError):
        registry.resolve_task_version("task", "missing")

    alias_registry = InMemoryTaskRegistry(
        unchanged_version_policy=UnchangedVersionPolicy.ALLOW_ALIAS
    )
    alias_registry.register_task(task_data(), configuration)
    alias = alias_registry.register_task(unchanged, configuration)
    assert alias.version == "2"


def test_content_hash_is_deterministic_set_normalized_and_field_sensitive() -> None:
    data = task_data(track=Track.CONCURRENCY_COVERAGE)
    data["feature_tags"].append("mutable borrow")
    data["concurrency_properties"].append(
        {"property_id": "monotonic", "statement": "The counter never decreases."}
    )
    data["test_vectors"].append(
        {
            "test_vector_id": "one",
            "input": {"kind": "json", "value": 1},
            "expected_output": {"kind": "json", "value": 1},
        }
    )
    first = TaskDefinition.model_validate(data)
    reordered_data = deepcopy(data)
    for field in ("feature_tags", "concurrency_properties", "test_vectors", "prover_settings"):
        reordered_data[field].reverse()
    reordered = TaskDefinition.model_validate(reordered_data)
    changed_data = deepcopy(data)
    changed_data["seed_source"] = "SPARK by Example"
    changed = TaskDefinition.model_validate(changed_data)

    assert task_content_hash(first) == task_content_hash(first)
    assert task_content_hash(first) == task_content_hash(reordered)
    assert task_content_hash(first) != task_content_hash(changed)
    assert isinstance(task_content_hash(first), Hash)
