"""Complete, non-mutating validation for corpus Task submissions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import TypeAdapter, ValidationError

from scbench.config.models import ExperimentConfiguration
from scbench.core import ExperimentalCondition, PropertyLevel, Tool, Track
from scbench.corpus.models import (
    ProverSettingsReference,
    TaskDefinition,
)

E = TypeVar("E")
_ALLOWED_TRACKS = {Track.SHARED_ALGORITHMS, Track.OWNERSHIP_AND_MUTABLE_BORROWS,
                   Track.MACHINE_ARITHMETIC_AND_CRYPTO,
                   Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE,
                   Track.CONCURRENCY_COVERAGE}
_REQUIRED_SETTINGS_PAIRS = frozenset(
    (tool, condition) for tool in Tool for condition in ExperimentalCondition
)


@dataclass(frozen=True, slots=True)
class TaskValidationIssue:
    path: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class TaskValidationResult:
    definition: TaskDefinition | None
    errors: tuple[TaskValidationIssue, ...]

    @property
    def valid(self) -> bool:
        return self.definition is not None and not self.errors


def _path(location: tuple[Any, ...]) -> str:
    result = "$"
    for part in location:
        if isinstance(part, int):
            result += f"[{part}]"
        else:
            result += f".{part}"
    return result


def _structural_code(error_type: str) -> str:
    if error_type == "missing":
        return "missing-field"
    if error_type in {"string_too_short", "too_short"}:
        return "empty-field"
    if error_type in {"enum", "literal_error", "union_tag_invalid"}:
        return "invalid-value"
    return "invalid-field"


def _mapping(value: Any) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _enum_value(enum_type: type[E], value: Any) -> E | None:
    try:
        return TypeAdapter(enum_type).validate_python(value)
    except ValidationError:
        return None


def _list(value: Any) -> list[Any] | None:
    return value if isinstance(value, list) else None


def validate_task_definition(
    submitted: TaskDefinition | Mapping[str, Any],
    configuration: ExperimentConfiguration,
) -> TaskValidationResult:
    """Validate all independently detectable Task constraints in one pass."""

    raw: Mapping[str, Any]
    if isinstance(submitted, TaskDefinition):
        raw = submitted.model_dump(mode="python")
    elif isinstance(submitted, Mapping):
        raw = submitted
    else:
        return TaskValidationResult(
            definition=None,
            errors=(
                TaskValidationIssue("$", "invalid-field", "Task definition must be an object"),
            ),
        )

    issues: list[TaskValidationIssue] = []
    definition: TaskDefinition | None
    try:
        definition = TaskDefinition.model_validate(raw)
    except ValidationError as error:
        definition = None
        for detail in error.errors(include_url=False):
            issues.append(
                TaskValidationIssue(
                    _path(detail["loc"]),
                    _structural_code(detail["type"]),
                    detail["msg"],
                )
            )

    track = _enum_value(Track, raw.get("track"))
    if track is not None and track not in _ALLOWED_TRACKS:
        issues.append(
            TaskValidationIssue(
                "$.track",
                "unsupported-track",
                f"Track {track.value} is not a corpus Task track; expected 1, 2, 3, 4, or 7",
            )
        )

    property_values = _list(raw.get("property_levels"))
    parsed_properties: list[PropertyLevel] = []
    if property_values is not None:
        if not property_values:
            issues.append(
                TaskValidationIssue(
                    "$.property_levels", "empty-field", "At least one Property Level is required"
                )
            )
        for value in property_values:
            parsed = _enum_value(PropertyLevel, value)
            if parsed is not None:
                parsed_properties.append(parsed)
        if len(parsed_properties) != len(set(parsed_properties)):
            issues.append(
                TaskValidationIssue(
                    "$.property_levels",
                    "duplicate-property-level",
                    "Property Levels must not contain duplicates",
                )
            )

    if track == Track.MACHINE_ARITHMETIC_AND_CRYPTO and set(parsed_properties) != {
        PropertyLevel.AORTE,
        PropertyLevel.FUNCTIONAL_CORRECTNESS,
    }:
        issues.append(
            TaskValidationIssue(
                "$.property_levels",
                "track-3-property-levels",
                "Track 3 requires exactly AoRTE and functional correctness",
            )
        )
    if track == Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE and parsed_properties != [
        PropertyLevel.AORTE
    ]:
        issues.append(
            TaskValidationIssue(
                "$.property_levels",
                "track-4-property-levels",
                "Track 4 requires AoRTE as its only Property Level",
            )
        )

    feature_tags = _list(raw.get("feature_tags"))
    if track in {Track.OWNERSHIP_AND_MUTABLE_BORROWS, Track.CONCURRENCY_COVERAGE}:
        if not feature_tags:
            issues.append(
                TaskValidationIssue(
                    "$.feature_tags",
                    "missing-feature-tags",
                    f"Track {track.value} requires at least one feature tag",
                )
            )
    if feature_tags is not None:
        vocabulary = configuration.vocabularies.feature_tags.values
        for index, tag in enumerate(feature_tags):
            if isinstance(tag, str) and tag not in vocabulary:
                issues.append(
                    TaskValidationIssue(
                        f"$.feature_tags[{index}]",
                        "unknown-feature-tag",
                        f"Feature tag {tag!r} is absent from Feature_Tag_Vocabulary",
                    )
                )

    concurrency = _list(raw.get("concurrency_properties"))
    if track == Track.CONCURRENCY_COVERAGE and not concurrency:
        issues.append(
            TaskValidationIssue(
                "$.concurrency_properties",
                "missing-concurrency-properties",
                "Track 7 requires at least one concurrency property",
            )
        )
    if concurrency is not None:
        property_ids = [
            item.get("property_id")
            for item in concurrency
            if isinstance(item, Mapping) and isinstance(item.get("property_id"), str)
        ]
        duplicates = {item for item in property_ids if property_ids.count(item) > 1}
        for property_id in sorted(duplicates):
            issues.append(
                TaskValidationIssue(
                    "$.concurrency_properties",
                    "duplicate-concurrency-property-id",
                    f"Concurrency property ID {property_id!r} is not unique within the Task",
                )
            )

    vectors = _list(raw.get("test_vectors"))
    if vectors is not None:
        if not vectors:
            issues.append(
                TaskValidationIssue(
                    "$.test_vectors", "no-test-vectors", "Task has no Test_Vector"
                )
            )
        vector_ids = [
            item.get("test_vector_id")
            for item in vectors
            if isinstance(item, Mapping) and isinstance(item.get("test_vector_id"), str)
        ]
        duplicate_ids = {item for item in vector_ids if vector_ids.count(item) > 1}
        for vector_id in sorted(duplicate_ids):
            issues.append(
                TaskValidationIssue(
                    "$.test_vectors",
                    "duplicate-test-vector-id",
                    f"Test_Vector ID {vector_id!r} is not unique within the Task version",
                )
            )
        expected_error_vocabulary = configuration.vocabularies.expected_errors.values
        for index, item_value in enumerate(vectors):
            item = _mapping(item_value)
            if item is None:
                continue
            has_output = item.get("expected_output") is not None
            has_error = item.get("expected_error") is not None
            if has_output == has_error:
                issues.append(
                    TaskValidationIssue(
                        f"$.test_vectors[{index}]",
                        "expected-result-cardinality",
                        "Test_Vector requires exactly one expected output or expected error",
                    )
                )
            expected_error = _mapping(item.get("expected_error"))
            if expected_error is not None:
                kind = expected_error.get("kind")
                if isinstance(kind, str) and kind not in expected_error_vocabulary:
                    issues.append(
                        TaskValidationIssue(
                            f"$.test_vectors[{index}].expected_error.kind",
                            "unknown-expected-error",
                            f"Expected error kind {kind!r} is absent from the expected-error vocabulary",
                        )
                    )

    workload = _mapping(raw.get("workload"))
    if workload is not None and not _list(workload.get("inputs")):
        issues.append(
            TaskValidationIssue(
                "$.workload.inputs", "empty-workload", "Workload requires at least one input"
            )
        )

    references = _list(raw.get("prover_settings"))
    valid_references: list[tuple[int, ProverSettingsReference]] = []
    if references is not None:
        if not references:
            issues.append(
                TaskValidationIssue(
                    "$.prover_settings",
                    "empty-field",
                    "Prover_Settings references cannot be empty",
                )
            )
        for index, value in enumerate(references):
            try:
                valid_references.append(
                    (index, ProverSettingsReference.model_validate(value))
                )
            except ValidationError:
                # The complete Task model already reports structural errors for this entry.
                continue

        pair_counts: dict[tuple[Tool, ExperimentalCondition], int] = {}
        for _, reference in valid_references:
            pair = (reference.tool, reference.condition)
            pair_counts[pair] = pair_counts.get(pair, 0) + 1
        for pair, count in sorted(pair_counts.items(), key=lambda item: (item[0][0].value, item[0][1].value)):
            if count > 1:
                issues.append(
                    TaskValidationIssue(
                        "$.prover_settings",
                        "duplicate-prover-settings-reference",
                        f"Prover_Settings has {count} references for {pair[0].value}/{pair[1].value}",
                    )
                )
        for tool, condition in sorted(
            _REQUIRED_SETTINGS_PAIRS - pair_counts.keys(),
            key=lambda pair: (pair[0].value, pair[1].value),
        ):
            issues.append(
                TaskValidationIssue(
                    "$.prover_settings",
                    "missing-prover-settings-reference",
                    f"Missing Prover_Settings reference for {tool.value}/{condition.value}",
                )
            )

        for index, reference in valid_references:
            settings = configuration.task_settings.get(reference.settings_id)
            resolves = settings is not None and any(
                entry.tool == reference.tool and entry.condition == reference.condition
                for entry in settings.entries
            )
            if not resolves:
                issues.append(
                    TaskValidationIssue(
                        f"$.prover_settings[{index}]",
                        "unresolved-prover-settings-reference",
                        f"Prover_Settings reference {reference.settings_id!r} does not resolve for "
                        f"{reference.tool.value}/{reference.condition.value} in configuration "
                        f"{configuration.configuration_version!r}",
                    )
                )

    unique = {
        (issue.path, issue.code, issue.message): issue
        for issue in issues
    }
    errors = tuple(sorted(unique.values(), key=lambda issue: (issue.path, issue.code, issue.message)))
    return TaskValidationResult(
        definition=definition if not errors else None,
        errors=errors,
    )
