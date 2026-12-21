"""Experiment Configuration loading, approval, locking, and schema models."""

from scbench.config.approval import (
    ApprovalCheckResult,
    ApprovalRunKind,
    check_configuration_approval,
)
from scbench.config.loader import (
    ConfigurationError,
    ConfigurationLoadResult,
    load_experiment_configuration,
)
from scbench.config.lock import (
    ConfigurationLock,
    ConfigurationLockError,
    ConfigurationRegistry,
    InMemoryConfigurationRegistry,
    ResultsStoreConfigurationRegistry,
    expand_configuration,
    lock_experiment_configuration,
)
from scbench.config.models import (
    CONFIGURATION_HASH_DOMAIN,
    CONFIGURATION_SCHEMA_VERSION,
    Approvable,
    ApprovalStatus,
    ConfigDurationMs,
    DecimalString,
    ExperimentConfiguration,
    LargeIntegerString,
    experiment_configuration_json_schema,
    write_experiment_configuration_json_schema,
)

__all__ = [
    "CONFIGURATION_HASH_DOMAIN",
    "CONFIGURATION_SCHEMA_VERSION",
    "Approvable",
    "ApprovalCheckResult",
    "ApprovalRunKind",
    "ApprovalStatus",
    "ConfigDurationMs",
    "ConfigurationError",
    "ConfigurationLoadResult",
    "ConfigurationLock",
    "ConfigurationLockError",
    "ConfigurationRegistry",
    "DecimalString",
    "ExperimentConfiguration",
    "InMemoryConfigurationRegistry",
    "ResultsStoreConfigurationRegistry",
    "LargeIntegerString",
    "check_configuration_approval",
    "expand_configuration",
    "experiment_configuration_json_schema",
    "load_experiment_configuration",
    "lock_experiment_configuration",
    "write_experiment_configuration_json_schema",
]
