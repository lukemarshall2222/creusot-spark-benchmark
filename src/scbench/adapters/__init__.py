"""Versioned Tool adapter protocol, normalized evidence, and registry."""

from __future__ import annotations

from typing import Any

from scbench.adapters.evidence import *  # noqa: F403
from scbench.adapters.protocol import (
    ADAPTER_MANIFEST_SCHEMA_VERSION,
    AdapterManifest,
    Capability,
    CapabilityReport,
    CommandTemplate,
    ControlledStrategyModeKind,
    ControlledStrategyPlan,
    DiscoveredArtifact,
    EnvironmentProbe,
    InspectedAdaImport,
    InspectedDependency,
    InspectedLockfile,
    InspectedProofSetting,
    LineClassificationResult,
    MutatedSource,
    ProcessPlan,
    ProcessStagePlan,
    SolverRuntimeCapability,
    SolutionInspection,
    ToolAdapter,
)

_REGISTRY_EXPORTS = {
    "AdapterRegistrationError",
    "AdapterRegistry",
    "CapabilityCheckResult",
}


def __getattr__(name: str) -> Any:
    """Load the registry lazily so protocol imports do not enter strategy code."""

    if name in _REGISTRY_EXPORTS:
        from scbench.adapters import registry

        value = getattr(registry, name)
        globals()[name] = value
        return value
    raise AttributeError(name)


__all__ = [
    "ADAPTER_MANIFEST_SCHEMA_VERSION",
    "AdapterManifest",
    "AdapterRegistrationError",
    "AdapterRegistry",
    "Capability",
    "CapabilityCheckResult",
    "CapabilityReport",
    "CommandTemplate",
    "ControlledStrategyModeKind",
    "ControlledStrategyPlan",
    "DiscoveredArtifact",
    "EnvironmentProbe",
    "InspectedAdaImport",
    "InspectedDependency",
    "InspectedLockfile",
    "InspectedProofSetting",
    "LineClassificationResult",
    "MutatedSource",
    "ProcessPlan",
    "ProcessStagePlan",
    "SolverRuntimeCapability",
    "SolutionInspection",
    "ToolAdapter",
]
