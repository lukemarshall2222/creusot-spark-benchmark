from __future__ import annotations

import pytest
from pydantic import ValidationError

from scbench.adapters import (
    AdapterManifest,
    AdapterRegistrationError,
    AdapterRegistry,
    Capability,
    CapabilityReport,
    ToolAdapter,
)
from scbench.adapters.fake import FakeToolAdapter, build_fake_manifest
from scbench.core import Tool


def test_fake_adapter_satisfies_complete_runtime_protocol() -> None:
    adapter = FakeToolAdapter()

    assert isinstance(adapter, ToolAdapter)
    for method in (
        "resolve_runtime_closure",
        "plan_controlled_strategy",
        "plan_solver_sweep",
        "extract_specification",
        "generate_source_mutation",
    ):
        assert callable(getattr(adapter, method))


def test_manifest_requires_fixture_hash_and_valid_stage_references() -> None:
    manifest = build_fake_manifest()
    without_fixture = manifest.model_dump(mode="python")
    del without_fixture["fixture_suite_hash"]
    with pytest.raises(ValidationError, match="fixture_suite_hash"):
        AdapterManifest.model_validate(without_fixture)

    bad_stage = manifest.model_dump(mode="python")
    bad_stage["stage_layout"][0]["command_template_id"] = "missing"
    with pytest.raises(ValidationError, match="unknown command templates"):
        AdapterManifest.model_validate(bad_stage)


def test_registry_requires_exact_manifest_and_rejects_conflicting_registration() -> None:
    registry = AdapterRegistry()
    adapter = FakeToolAdapter()
    registry.register(adapter.manifest, adapter)

    assert registry.resolve_adapter(Tool.CREUSOT, "1.0", "1.0") is adapter
    conflicting_payload = adapter.manifest.model_dump(mode="python")
    conflicting_payload["package_hash"] = {
        "algorithm": "sha256",
        "hex": "f" * 64,
    }
    conflicting = AdapterManifest.model_validate(conflicting_payload)
    with pytest.raises(AdapterRegistrationError, match="different manifest"):
        registry.register(conflicting)


def test_unregistered_tool_version_fails_pre_start_capability_check() -> None:
    result = AdapterRegistry().pre_start_capability_check(
        Tool.GNATPROVE,
        "missing-version",
        (Capability.STAGE_SEPARATION,),
        pilot_run=True,
    )

    assert not result.passed
    assert not result.pilot_only
    assert "no registered adapter manifest" in result.reasons[0]


def test_capability_gaps_limit_version_to_pilot_runs() -> None:
    payload = build_fake_manifest().model_dump(mode="python")
    payload["capabilities"] = CapabilityReport(
        controlled_strategy_modes=frozenset(),
        stage_separation=True,
        tool_native_sweep=False,
        direct_execution_equivalence=False,
        name_resolved_specification_extraction=True,
        tool_reported_justifications=False,
        tracer_support=False,
    )
    limited = AdapterManifest.model_validate(payload)
    registry = AdapterRegistry()
    registry.register(limited)
    required = (
        Capability.CONTROLLED_STRATEGY,
        Capability.TOOL_NATIVE_SWEEP,
        Capability.TRACER_SUPPORT,
    )

    scored = registry.pre_start_capability_check(
        Tool.CREUSOT, "1.0", required, pilot_run=False
    )
    pilot = registry.pre_start_capability_check(
        Tool.CREUSOT, "1.0", required, pilot_run=True
    )

    assert not scored.passed
    assert "limited to Pilot Runs" in scored.reasons[0]
    assert set(scored.missing_capabilities) == set(required)
    assert pilot.passed and pilot.pilot_only
    assert set(pilot.missing_capabilities) == set(required)


def test_full_capability_manifest_passes_scored_check() -> None:
    registry = AdapterRegistry()
    registry.register(build_fake_manifest())

    result = registry.pre_start_capability_check(
        Tool.CREUSOT,
        "1.0",
        tuple(Capability),
        pilot_run=False,
    )

    assert result.passed
    assert not result.pilot_only
    assert result.missing_capabilities == ()
