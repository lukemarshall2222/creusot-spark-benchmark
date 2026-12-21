"""Configuration expansion, canonical locking, hashing, and registry storage."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from scbench.config.loader import ConfigurationError, load_experiment_configuration
from scbench.config.models import (
    CONFIGURATION_HASH_DOMAIN,
    ExperimentConfiguration,
)
from scbench.core import Hash, canonical_payload_bytes, content_hash, sort_set_like
from scbench.store.client import InMemoryResultsStore, RecordType, ResultsStore

# These model fields are collections whose order has no behavioral meaning.
# Lists omitted here deliberately retain author order (solver strategies,
# command templates, compiler flags, and controlled-mode preference order).
_SET_LIKE_LIST_FIELDS = frozenset(
    {
        "images",
        "drivers",
        "bundled_solvers",
        "runtime_closure",
        "affecting_switches",
        "cache_locations",
        "test_configurations",
        "expected_artifact_lists",
        "artifacts",
        "vendored_crates",
        "alternative_solvers",
        "variants",
        "schemas",
        "entries",
    }
)


@dataclass(frozen=True, slots=True)
class ConfigurationLock:
    source_yaml: str
    source_yaml_hash: Hash
    lock_document: bytes
    schema_version: str
    configuration_version: str
    configuration_hash: Hash


class ConfigurationRegistry(Protocol):
    def store(self, locked: ConfigurationLock) -> None: ...

    def get_by_hash(self, configuration_hash: str) -> ConfigurationLock: ...

    def get_by_version(self, configuration_version: str) -> ConfigurationLock: ...


class ResultsStoreConfigurationRegistry:
    """Configuration locks persisted as immutable Results Store records."""

    def __init__(self, store: ResultsStore) -> None:
        self.results_store = store

    @staticmethod
    def _payload(locked: ConfigurationLock) -> dict[str, Any]:
        return {
            "source_yaml": locked.source_yaml,
            "source_yaml_hash": locked.source_yaml_hash,
            "lock_document": locked.lock_document.decode("utf-8"),
            "schema_version": locked.schema_version,
            "configuration_version": locked.configuration_version,
            "configuration_hash": locked.configuration_hash,
        }

    @staticmethod
    def _locked(payload: Mapping[str, Any]) -> ConfigurationLock:
        return ConfigurationLock(
            source_yaml=str(payload["source_yaml"]),
            source_yaml_hash=Hash.model_validate(payload["source_yaml_hash"]),
            lock_document=str(payload["lock_document"]).encode("utf-8"),
            schema_version=str(payload["schema_version"]),
            configuration_version=str(payload["configuration_version"]),
            configuration_hash=Hash.model_validate(payload["configuration_hash"]),
        )

    def _locks(self) -> tuple[ConfigurationLock, ...]:
        return tuple(
            self._locked(record.decoded_payload())
            for record in self.results_store.records(RecordType.CONFIGURATION_LOCK)
        )

    def store(self, locked: ConfigurationLock) -> None:
        existing_version = next(
            (
                value
                for value in self._locks()
                if value.configuration_version == locked.configuration_version
            ),
            None,
        )
        if existing_version is not None:
            if existing_version.configuration_hash != locked.configuration_hash:
                raise ValueError(
                    f"configuration version {locked.configuration_version!r} is already registered with different content"
                )
            if existing_version != locked:
                raise ValueError("configuration hash collision with different stored content")
            return
        existing_hash = next(
            (
                value
                for value in self._locks()
                if value.configuration_hash == locked.configuration_hash
            ),
            None,
        )
        if existing_hash is not None:
            if existing_hash != locked:
                raise ValueError("configuration hash collision with different stored content")
            return
        self.results_store.append(
            RecordType.CONFIGURATION_LOCK,
            "configuration-lock-v1",
            self._payload(locked),
            idempotency_key=f"configuration-version:{locked.configuration_version}",
        )

    def get_by_hash(self, configuration_hash: str) -> ConfigurationLock:
        for locked in self._locks():
            if locked.configuration_hash.hex == configuration_hash:
                return locked
        raise KeyError(f"unknown configuration hash {configuration_hash!r}")

    def get_by_version(self, configuration_version: str) -> ConfigurationLock:
        for locked in self._locks():
            if locked.configuration_version == configuration_version:
                return locked
        raise KeyError(f"unknown configuration version {configuration_version!r}")


class InMemoryConfigurationRegistry(ResultsStoreConfigurationRegistry):
    """Compatibility registry backed by the in-memory Results Store."""

    def __init__(self, store: ResultsStore | None = None) -> None:
        super().__init__(store if store is not None else InMemoryResultsStore())


class ConfigurationLockError(ValueError):
    def __init__(self, errors: tuple[ConfigurationError, ...]):
        self.errors = errors
        detail = "; ".join(f"{error.path}: {error.message}" for error in errors)
        super().__init__(detail)


def _expanded_value(value: Any, path: tuple[str, ...] = ()) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _expanded_value(item, (*path, str(key)))
            for key, item in value.items()
        }
    if isinstance(value, (set, frozenset)):
        return sort_set_like(_expanded_value(item, path) for item in value)
    if isinstance(value, tuple):
        value = list(value)
    if isinstance(value, list):
        expanded = [_expanded_value(item, path) for item in value]
        is_approvable_solver_set = len(path) >= 2 and path[-2:] == (
            "shared_solver_set",
            "value",
        )
        if (path and path[-1] in _SET_LIKE_LIST_FIELDS) or is_approvable_solver_set:
            return sort_set_like(expanded)
        return expanded
    return value


def expand_configuration(
    configuration: ExperimentConfiguration | Mapping[str, Any],
) -> dict[str, Any]:
    """Resolve defaults and normalize a configuration into an explicit document."""

    model = (
        configuration
        if isinstance(configuration, ExperimentConfiguration)
        else ExperimentConfiguration.model_validate(configuration)
    )
    dumped = model.model_dump(
        mode="python",
        by_alias=True,
        exclude_none=False,
        exclude_defaults=False,
    )
    expanded = _expanded_value(dumped)
    if not isinstance(expanded, dict):  # pragma: no cover - model root is always an object
        raise TypeError("expanded configuration must be an object")
    return expanded


def lock_experiment_configuration(
    source_yaml: str | bytes,
    registry: ConfigurationRegistry | None = None,
) -> ConfigurationLock:
    """Validate, expand, hash, and optionally register source configuration YAML."""

    result = load_experiment_configuration(source_yaml)
    if not result.ok or result.configuration is None:
        raise ConfigurationLockError(result.errors)

    text = source_yaml.decode("utf-8") if isinstance(source_yaml, bytes) else source_yaml
    explicit = expand_configuration(result.configuration)
    lock_document = canonical_payload_bytes(explicit)
    configuration_digest = content_hash(CONFIGURATION_HASH_DOMAIN, lock_document)
    source_digest = content_hash("experiment-configuration-source-v1", text.encode("utf-8"))
    locked = ConfigurationLock(
        source_yaml=text,
        source_yaml_hash=Hash.from_hex(source_digest),
        lock_document=lock_document,
        schema_version=result.configuration.schema_version,
        configuration_version=result.configuration.configuration_version,
        configuration_hash=Hash.from_hex(configuration_digest),
    )
    if registry is not None:
        registry.store(locked)
    return locked
