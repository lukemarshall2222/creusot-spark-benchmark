from __future__ import annotations

from copy import deepcopy

import pytest
from hypothesis import given, settings, strategies as st

from scbench.core import Track
from scbench.corpus import (
    InMemoryTaskRegistry,
    TaskDefinition,
    TaskRegistrationError,
    TaskVersionReference,
    task_content_hash,
)
from tests.corpus_helpers import make_configuration, task_data

ALLOWED_TRACKS = [
    Track.SHARED_ALGORITHMS,
    Track.OWNERSHIP_AND_MUTABLE_BORROWS,
    Track.MACHINE_ARITHMETIC_AND_CRYPTO,
    Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE,
    Track.CONCURRENCY_COVERAGE,
]


# Feature: spark-creusot-controlled-benchmark, Property 1: Task registration is atomic and complete
# **Validates: Requirements 1.1, 1.2, 1.3, 1.6, 1.9, 1.10, 2.1, 2.2, 2.5, 2.6, 2.7, 3.1, 3.2, 3.5**
@settings(max_examples=100, deadline=None)
@given(
    track=st.sampled_from(ALLOWED_TRACKS),
    violations=st.sets(
        st.sampled_from(
            [
                "missing-common",
                "empty-common",
                "invalid-enum",
                "track-rule",
                "test-vector-rule",
                "vocabulary",
                "settings-reference",
            ]
        ),
        max_size=7,
    ),
)
def test_task_registration_is_atomic_and_complete(
    track: Track, violations: set[str]
) -> None:
    configuration = make_configuration()
    submitted = task_data(track=track)
    expected_codes: set[str] = set()

    if "missing-common" in violations:
        submitted.pop("seed_source")
        expected_codes.add("missing-field")
    if "empty-common" in violations:
        submitted["workload"]["inputs"] = []
        expected_codes.add("empty-workload")
    if "invalid-enum" in violations:
        submitted["integer_semantics"] = "approximate"
        expected_codes.add("invalid-value")
    if "track-rule" in violations:
        submitted["track"] = Track.MACHINE_ARITHMETIC_AND_CRYPTO.value
        submitted["property_levels"] = ["AoRTE"]
        expected_codes.add("track-3-property-levels")
    if "test-vector-rule" in violations:
        submitted["test_vectors"][0]["expected_error"] = {"kind": "overflow"}
        expected_codes.add("expected-result-cardinality")
    if "vocabulary" in violations:
        submitted["feature_tags"] = ["outside vocabulary"]
        expected_codes.add("unknown-feature-tag")
    if "settings-reference" in violations:
        submitted["prover_settings"][0]["settings_id"] = "missing-settings"
        expected_codes.add("unresolved-prover-settings-reference")

    registry = InMemoryTaskRegistry()
    if violations:
        with pytest.raises(TaskRegistrationError) as error:
            registry.register_task(submitted, configuration)
        assert expected_codes <= {issue.code for issue in error.value.errors}
        assert len(registry) == 0
    else:
        stored = registry.register_task(submitted, configuration)
        assert len(registry) == 1
        assert registry.resolve_task_version(stored.task_id, stored.version) == stored

    conflict_registry = InMemoryTaskRegistry()
    original = conflict_registry.register_task(task_data(track=track), configuration)
    conflicting = task_data(track=track)
    conflicting["neutral_specification"]["statement"] += " Changed."
    with pytest.raises(TaskRegistrationError) as conflict:
        conflict_registry.register_task(conflicting, configuration)
    assert {issue.code for issue in conflict.value.errors} == {"task-version-conflict"}
    assert len(conflict_registry) == 1
    assert conflict_registry.resolve_task_version("task", "1") == original


_HASHED_FIELDS = [
    "task_id",
    "version",
    "track",
    "neutral_specification",
    "spark_specification",
    "creusot_specification",
    "integer_semantics",
    "property_levels",
    "termination_scope",
    "interactive_proof",
    "escape_hatches",
    "prover_settings",
    "test_vectors",
    "workload",
    "unverified_baseline",
    "seed_source",
    "port_direction",
    "feature_tags",
    "concurrency_properties",
]


def _change_hashed_field(data: dict, field: str) -> None:
    if field == "task_id":
        data[field] = "changed-task"
    elif field == "version":
        data[field] = "changed-version"
    elif field == "track":
        data[field] = Track.OWNERSHIP_AND_MUTABLE_BORROWS.value
    elif field == "neutral_specification":
        data[field]["statement"] += " changed"
    elif field in {"spark_specification", "creusot_specification"}:
        data[field]["statement"] += " changed"
    elif field == "integer_semantics":
        data[field] = "mathematical"
    elif field == "property_levels":
        data[field] = ["AoRTE"]
    elif field == "termination_scope":
        data[field] = "termination not proved"
    elif field in {"interactive_proof", "escape_hatches"}:
        data[field] = "allowed"
    elif field == "prover_settings":
        data[field][0]["settings_id"] = "changed-settings"
    elif field == "test_vectors":
        data[field][0]["expected_output"]["value"] = 99
    elif field == "workload":
        data[field]["inputs"][0]["expected_output"]["value"] = 101
    elif field == "unverified_baseline":
        data[field]["language"] = "C"
    elif field == "seed_source":
        data[field] = "SPARK by Example"
    elif field == "port_direction":
        data[field] = "SPARK to Creusot"
    elif field == "feature_tags":
        data[field][0] = "changed feature"
    elif field == "concurrency_properties":
        data[field][0]["statement"] += " changed"
    else:  # pragma: no cover - guards the exhaustive field list above
        raise AssertionError(field)


# Feature: spark-creusot-controlled-benchmark, Property 2: Task content addressing is deterministic and sensitive
# **Validates: Requirements 1.4, 1.5, 3.3**
@settings(max_examples=100, deadline=None)
@given(field=st.sampled_from(_HASHED_FIELDS))
def test_task_content_addressing_is_deterministic_and_sensitive(field: str) -> None:
    original_data = task_data(track=Track.CONCURRENCY_COVERAGE)
    original_data["feature_tags"].append("mutable borrow")
    original_data["concurrency_properties"].append(
        {"property_id": "monotonic", "statement": "The counter is monotonic."}
    )
    original_data["test_vectors"].append(
        {
            "test_vector_id": "one",
            "input": {"kind": "json", "value": 1},
            "expected_output": {"kind": "json", "value": 1},
        }
    )
    original = TaskDefinition.model_validate(original_data)

    reordered_data = deepcopy(original_data)
    for collection in (
        "feature_tags",
        "concurrency_properties",
        "prover_settings",
        "test_vectors",
    ):
        reordered_data[collection].reverse()
    reordered = TaskDefinition.model_validate(reordered_data)

    changed_data = deepcopy(original_data)
    _change_hashed_field(changed_data, field)
    changed = TaskDefinition.model_validate(changed_data)

    assert task_content_hash(original) == task_content_hash(original)
    assert task_content_hash(original) == task_content_hash(reordered)
    assert task_content_hash(original) != task_content_hash(changed)


# Feature: spark-creusot-controlled-benchmark, Property 3: Stored Task versions remain retrievable unchanged
# **Validates: Requirements 1.5, 1.7, 1.8**
@settings(max_examples=100, deadline=None)
@given(
    track=st.sampled_from(ALLOWED_TRACKS),
    statements=st.lists(
        st.text(alphabet=st.characters(categories=("L", "N")), min_size=1, max_size=20),
        min_size=1,
        max_size=5,
        unique=True,
    ),
)
def test_stored_task_versions_remain_retrievable_unchanged(
    track: Track, statements: list[str]
) -> None:
    configuration = make_configuration()
    registry = InMemoryTaskRegistry()
    snapshots: dict[str, tuple[dict, object]] = {}

    for index, statement in enumerate(statements, start=1):
        data = task_data(track=track, version=str(index))
        data["neutral_specification"]["statement"] = statement
        stored = registry.register_task(data, configuration)
        snapshots[stored.version] = (stored.model_dump(mode="python"), stored.content_hash)

    for version, (payload, digest) in snapshots.items():
        for reference_kind in ("Run", "Base_Run", "Mutation_Run", "Change_Request"):
            reference = TaskVersionReference(task_id="task", version=version)
            resolved = registry.resolve_reference(reference)
            assert reference_kind
            assert resolved.model_dump(mode="python") == payload
            assert resolved.content_hash == digest
