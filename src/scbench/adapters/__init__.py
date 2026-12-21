"""Versioned Tool adapter protocol, normalized evidence, and registry."""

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
    SolutionInspection,
    ToolAdapter,
)
from scbench.adapters.registry import (
    AdapterRegistrationError,
    AdapterRegistry,
    CapabilityCheckResult,
)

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
    "SolutionInspection",
    "ToolAdapter",
]
