"""Scenario-driven fake adapter and toy-language fixtures."""

from scbench.adapters.fake.adapter import (
    FAKE_ADAPTER_VERSION,
    FAKE_FIXTURE_SUITE_HASH,
    FAKE_TOOL_VERSION,
    FakeToolAdapter,
    build_fake_manifest,
    fake_capability_report,
)
from scbench.adapters.fake.probes import (
    FAKE_IMAGE_DIGEST,
    FAKE_SOLVER_PATH,
    FakeLaunchRecord,
    FakeLaunchShim,
    FakeProbeConfiguration,
    probe_environment,
    probe_solver,
    resolve_runtime_closure,
)
from scbench.adapters.fake.scenarios import (
    DEFAULT_TOY_SOURCE,
    FakeNormalizationError,
    FakeScenario,
    create_scenario_artifacts,
    discover_artifacts,
    normalize_artifacts,
)
from scbench.adapters.fake.strategies import (
    ConstrainedWhy3findFakeMode,
    HarnessDrivenWhy3FakeMode,
)
from scbench.adapters.fake.toy import (
    classify_lines,
    detect_escape_hatches,
    extract_specification,
    mutate_source,
)

__all__ = [
    "DEFAULT_TOY_SOURCE",
    "FAKE_ADAPTER_VERSION",
    "FAKE_FIXTURE_SUITE_HASH",
    "FAKE_IMAGE_DIGEST",
    "FAKE_SOLVER_PATH",
    "FAKE_TOOL_VERSION",
    "ConstrainedWhy3findFakeMode",
    "FakeLaunchRecord",
    "FakeLaunchShim",
    "FakeNormalizationError",
    "FakeProbeConfiguration",
    "FakeScenario",
    "FakeToolAdapter",
    "HarnessDrivenWhy3FakeMode",
    "build_fake_manifest",
    "classify_lines",
    "create_scenario_artifacts",
    "detect_escape_hatches",
    "discover_artifacts",
    "extract_specification",
    "fake_capability_report",
    "mutate_source",
    "normalize_artifacts",
    "probe_environment",
    "probe_solver",
    "resolve_runtime_closure",
]
