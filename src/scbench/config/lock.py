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


class InMemoryConfigurationRegistry:
    """Immutable in-memory registry used until the Results Store is available."""

    def __init__(self) -> None:
        self._by_hash: dict[str, ConfigurationLock] = {}
        self._by_version: dict[str, ConfigurationLock] = {}

    def store(self, locked: ConfigurationLock) -> None:
        digest = locked.configuration_hash.hex
        existing_hash = self._by_hash.get(digest)
        if existing_hash is not None:
            if existing_hash != locked:
                raise ValueError("configuration hash collision with different stored content")
            return
        existing_version = self._by_version.get(locked.configuration_version)
        if existing_version is not None and existing_version.configuration_hash != locked.configuration_hash:
            raise ValueError(
                f"configuration version {locked.configuration_version!r} is already registered with different content"
            )
        self._by_hash[digest] = locked
        self._by_version[locked.configuration_version] = locked

    def get_by_hash(self, configuration_hash: str) -> ConfigurationLock:
        try:
            return self._by_hash[configuration_hash]
        except KeyError as error:
            raise KeyError(f"unknown configuration hash {configuration_hash!r}") from error

    def get_by_version(self, configuration_version: str) -> ConfigurationLock:
        try:
            return self._by_version[configuration_version]
        except KeyError as error:
            raise KeyError(f"unknown configuration version {configuration_version!r}") from error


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
