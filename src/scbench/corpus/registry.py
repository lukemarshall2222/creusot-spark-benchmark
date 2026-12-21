"""Atomic in-memory registration and resolution of immutable Task versions."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from scbench.config.lock import expand_configuration
from scbench.config.models import CONFIGURATION_HASH_DOMAIN, ExperimentConfiguration
from scbench.core import Hash, Track, canonical_payload_bytes, content_hash
from scbench.corpus.models import (
    TASK_HASH_DOMAIN,
    ConfigurationVersionReference,
    TaskDefinition,
    TaskVersion,
    TaskVersionReference,
)
from scbench.corpus.validation import (
    TaskValidationIssue,
    validate_task_definition,
)

_ALLOWED_TRACKS = {
    Track.SHARED_ALGORITHMS,
    Track.OWNERSHIP_AND_MUTABLE_BORROWS,
    Track.MACHINE_ARITHMETIC_AND_CRYPTO,
    Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE,
    Track.CONCURRENCY_COVERAGE,
}


class UnchangedVersionPolicy(StrEnum):
    """Configured handling of unchanged content submitted under a new version."""

    REJECT = "reject"
    ALLOW_ALIAS = "allow-alias"


class TaskRegistrationError(ValueError):
    def __init__(self, errors: tuple[TaskValidationIssue, ...]):
        self.errors = errors
        super().__init__("; ".join(f"{error.path}: {error.message}" for error in errors))


class TaskResolutionError(LookupError):
    pass


def _normalized_task_payload(definition: TaskDefinition) -> dict[str, Any]:
    """Normalize collections whose schema gives them set semantics."""

    payload = definition.model_dump(mode="python")
    payload["property_levels"] = sorted(
        payload["property_levels"], key=lambda value: value.value
    )
    payload["feature_tags"] = sorted(payload["feature_tags"])
    payload["concurrency_properties"] = sorted(
        payload["concurrency_properties"], key=lambda item: item["property_id"]
    )
    payload["prover_settings"] = sorted(
        payload["prover_settings"],
        key=lambda item: (item["tool"].value, item["condition"].value, item["settings_id"]),
    )
    payload["test_vectors"] = sorted(
        payload["test_vectors"], key=lambda item: item["test_vector_id"]
    )
    return payload


def task_content_payload(definition: TaskDefinition) -> bytes:
    """Return the canonical preimage containing every Task definition field."""

    return canonical_payload_bytes(_normalized_task_payload(definition))


def task_content_hash(definition: TaskDefinition) -> Hash:
    """Compute the domain-separated hash of a complete Task definition."""

    return Hash.from_hex(content_hash(TASK_HASH_DOMAIN, task_content_payload(definition)))


def _no_change_payload(definition: TaskDefinition) -> bytes:
    payload = _normalized_task_payload(definition)
    # A new version identifier alone is not a semantic change for versioning policy.
    payload.pop("version")
    return canonical_payload_bytes(payload)


def _configuration_hash(configuration: ExperimentConfiguration) -> Hash:
    payload = canonical_payload_bytes(expand_configuration(configuration))
    return Hash.from_hex(content_hash(CONFIGURATION_HASH_DOMAIN, payload))


class InMemoryTaskRegistry:
    """Task registry with transaction-like validate/check/commit registration."""

    def __init__(
        self,
        *,
        unchanged_version_policy: UnchangedVersionPolicy = UnchangedVersionPolicy.REJECT,
    ) -> None:
        self.unchanged_version_policy = unchanged_version_policy
        self._versions: dict[tuple[str, str], TaskVersion] = {}
        self._history: dict[str, list[tuple[str, str]]] = {}

    def register_task(
        self,
        submitted: TaskDefinition | Mapping[str, Any],
        configuration: ExperimentConfiguration,
        *,
        configuration_hash: Hash | None = None,
    ) -> TaskVersion:
        """Validate and atomically store one Task version, or store nothing."""

        validation = validate_task_definition(submitted, configuration)
        if not validation.valid:
            raise TaskRegistrationError(validation.errors)
        assert validation.definition is not None
        definition = validation.definition
        digest = task_content_hash(definition)
        key = (definition.task_id, definition.version)

        existing = self._versions.get(key)
        if existing is not None:
            if existing.content_hash != digest:
                raise TaskRegistrationError(
                    (
                        TaskValidationIssue(
                            "$",
                            "task-version-conflict",
                            f"Task {definition.task_id!r} version {definition.version!r} "
                            "already exists with a different content hash",
                        ),
                    )
                )
            return existing

        history = self._history.get(definition.task_id, [])
        if history:
            latest = self._versions[history[-1]]
            latest_definition = TaskDefinition.model_validate(
                latest.model_dump(
                    mode="python",
                    exclude={
                        "schema_version",
                        "registration_configuration",
                        "content_hash",
                    },
                )
            )
            if (
                _no_change_payload(latest_definition) == _no_change_payload(definition)
                and self.unchanged_version_policy == UnchangedVersionPolicy.REJECT
            ):
                raise TaskRegistrationError(
                    (
                        TaskValidationIssue(
                            "$.version",
                            "unchanged-task-version",
                            f"Task {definition.task_id!r} has unchanged content under new version "
                            f"{definition.version!r}; configured policy rejects aliases",
                        ),
                    )
                )

        registered = TaskVersion(
            **definition.model_dump(mode="python"),
            registration_configuration=ConfigurationVersionReference(
                version=configuration.configuration_version,
                content_hash=configuration_hash or _configuration_hash(configuration),
            ),
            content_hash=digest,
        )

        # This is the single commit point. Every possible failure occurs above it.
        self._versions[key] = registered
        self._history.setdefault(definition.task_id, []).append(key)
        return registered

    def resolve_task_version(self, task_id: str, version: str) -> TaskVersion:
        """Resolve exactly one immutable allowed-track Task version."""

        stored = self._versions.get((task_id, version))
        if stored is None:
            raise TaskResolutionError(f"Unknown Task version {task_id!r}/{version!r}")
        if stored.track not in _ALLOWED_TRACKS:
            raise TaskResolutionError(
                f"Task version {task_id!r}/{version!r} has unsupported Track {stored.track.value}"
            )
        return stored

    def resolve_reference(self, reference: TaskVersionReference) -> TaskVersion:
        """Shared resolver for Run, Base Run, Mutation Run, and Change Request references."""

        return self.resolve_task_version(reference.task_id, reference.version)

    def versions(self, task_id: str | None = None) -> tuple[TaskVersion, ...]:
        """Return an immutable registration-order snapshot for inspection and tests."""

        if task_id is None:
            keys = [key for history in self._history.values() for key in history]
        else:
            keys = self._history.get(task_id, [])
        return tuple(self._versions[key] for key in keys)

    def __len__(self) -> int:
        return len(self._versions)
