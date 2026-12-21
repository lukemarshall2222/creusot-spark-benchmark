"""Atomic in-memory registration and resolution of immutable Task versions."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from scbench.config.lock import expand_configuration
from scbench.config.models import CONFIGURATION_HASH_DOMAIN, ExperimentConfiguration
from scbench.core import Hash, Track, canonical_payload_bytes, content_hash
from scbench.store.client import InMemoryResultsStore, RecordType, ResultsStore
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


class ResultsStoreTaskRegistry:
    """Task registry persisted through the append-only Results Store."""

    def __init__(
        self,
        store: ResultsStore,
        *,
        unchanged_version_policy: UnchangedVersionPolicy = UnchangedVersionPolicy.REJECT,
    ) -> None:
        self.unchanged_version_policy = unchanged_version_policy
        self.results_store = store

    def _stored_versions(self) -> list[TaskVersion]:
        return [
            TaskVersion.model_validate(record.decoded_payload())
            for record in self.results_store.records(RecordType.TASK_VERSION)
        ]

    def register_task(
        self,
        submitted: TaskDefinition | Mapping[str, Any],
        configuration: ExperimentConfiguration,
        *,
        configuration_hash: Hash | None = None,
    ) -> TaskVersion:
        """Validate and atomically append one Task version, or append nothing."""

        validation = validate_task_definition(submitted, configuration)
        if not validation.valid:
            raise TaskRegistrationError(validation.errors)
        assert validation.definition is not None
        definition = validation.definition
        digest = task_content_hash(definition)
        versions = self._stored_versions()

        existing = next(
            (
                version
                for version in versions
                if version.task_id == definition.task_id
                and version.version == definition.version
            ),
            None,
        )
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

        history = [version for version in versions if version.task_id == definition.task_id]
        if history:
            latest = history[-1]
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
        self.results_store.append(
            RecordType.TASK_VERSION,
            "task-version-record-v1",
            registered,
            idempotency_key=f"task-version:{definition.task_id}:{definition.version}",
        )
        return registered

    def resolve_task_version(self, task_id: str, version: str) -> TaskVersion:
        """Resolve exactly one immutable allowed-track Task version."""

        stored = next(
            (
                item
                for item in self._stored_versions()
                if item.task_id == task_id and item.version == version
            ),
            None,
        )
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
        """Return an immutable Results Store write-order snapshot."""

        versions = self._stored_versions()
        if task_id is not None:
            versions = [version for version in versions if version.task_id == task_id]
        return tuple(versions)

    def __len__(self) -> int:
        return len(self._stored_versions())


class InMemoryTaskRegistry(ResultsStoreTaskRegistry):
    """Compatibility registry backed by the in-memory Results Store."""

    def __init__(
        self,
        *,
        unchanged_version_policy: UnchangedVersionPolicy = UnchangedVersionPolicy.REJECT,
        store: ResultsStore | None = None,
    ) -> None:
        super().__init__(
            store if store is not None else InMemoryResultsStore(),
            unchanged_version_policy=unchanged_version_policy,
        )
