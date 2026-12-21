"""In-memory registry and pre-start capability check for adapters."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Self

from pydantic import Field, model_validator

from scbench.adapters.protocol import AdapterManifest, Capability, ToolAdapter
from scbench.core import StrictModel, Tool
from scbench.strategy.modes import StrategyModeRegistry


class AdapterRegistrationError(ValueError):
    """Raised when an adapter manifest cannot be registered safely."""


class CapabilityCheckResult(StrictModel):
    passed: bool
    pilot_only: bool
    reasons: tuple[str, ...]
    missing_capabilities: tuple[Capability, ...]
    manifest: AdapterManifest | None = None

    @model_validator(mode="after")
    def validate_result(self) -> Self:
        if self.passed and self.reasons:
            raise ValueError("a passed capability check cannot contain failure reasons")
        if not self.passed and not self.reasons:
            raise ValueError("a failed capability check requires at least one reason")
        if self.pilot_only and not self.passed:
            raise ValueError("pilot_only describes an allowed Pilot check")
        return self


class AdapterRegistry:
    """Registers exact Tool/version manifests and their implementations."""

    def __init__(self) -> None:
        self._manifests: dict[tuple[Tool, str, str], AdapterManifest] = {}
        self._adapters: dict[tuple[Tool, str, str], ToolAdapter] = {}
        self.strategy_modes = StrategyModeRegistry()

    def register(self, manifest: AdapterManifest, adapter: ToolAdapter | None = None) -> None:
        # Hash validation is provided by the Hash type.  This explicit check
        # prevents callers from bypassing the model through construction APIs.
        if not manifest.fixture_suite_hash.hex:
            raise AdapterRegistrationError("adapter registration requires a fixture-suite hash")
        key = (manifest.tool, manifest.tool_version, manifest.adapter_version)
        existing = self._manifests.get(key)
        if existing is not None and existing != manifest:
            raise AdapterRegistrationError(
                "a different manifest is already registered for this Tool/version/adapter"
            )
        if adapter is not None and adapter.manifest != manifest:
            raise AdapterRegistrationError("adapter implementation manifest does not match registration")
        self._manifests[key] = manifest
        if adapter is not None:
            self._adapters[key] = adapter
            for mode in getattr(adapter, "controlled_strategy_modes", ()):
                self.strategy_modes.register(mode)

    def resolve_manifest(
        self, tool: Tool, tool_version: str, adapter_version: str | None = None
    ) -> AdapterManifest | None:
        candidates = [
            manifest
            for (candidate_tool, candidate_version, candidate_adapter), manifest in self._manifests.items()
            if candidate_tool == tool
            and candidate_version == tool_version
            and (adapter_version is None or candidate_adapter == adapter_version)
        ]
        if not candidates:
            return None
        if len(candidates) > 1:
            raise AdapterRegistrationError(
                f"multiple adapter versions are registered for {tool.value} {tool_version}; "
                "adapter_version is required"
            )
        return candidates[0]

    def resolve_adapter(
        self, tool: Tool, tool_version: str, adapter_version: str
    ) -> ToolAdapter | None:
        return self._adapters.get((tool, tool_version, adapter_version))

    def pre_start_capability_check(
        self,
        tool: Tool,
        tool_version: str,
        required: Sequence[Capability],
        *,
        pilot_run: bool,
        adapter_version: str | None = None,
    ) -> CapabilityCheckResult:
        """Fail unregistered versions and confine capability gaps to Pilot Runs."""

        try:
            manifest = self.resolve_manifest(tool, tool_version, adapter_version)
        except AdapterRegistrationError as error:
            return CapabilityCheckResult(
                passed=False,
                pilot_only=False,
                reasons=(str(error),),
                missing_capabilities=tuple(sorted(set(required), key=str)),
            )
        if manifest is None:
            return CapabilityCheckResult(
                passed=False,
                pilot_only=False,
                reasons=(
                    f"no registered adapter manifest for {tool.value} {tool_version}",
                ),
                missing_capabilities=tuple(sorted(set(required), key=str)),
            )

        missing = manifest.capabilities.missing(required)
        if not missing:
            return CapabilityCheckResult(
                passed=True,
                pilot_only=False,
                reasons=(),
                missing_capabilities=(),
                manifest=manifest,
            )
        if pilot_run:
            return CapabilityCheckResult(
                passed=True,
                pilot_only=True,
                reasons=(),
                missing_capabilities=missing,
                manifest=manifest,
            )
        names = ", ".join(capability.value for capability in missing)
        return CapabilityCheckResult(
            passed=False,
            pilot_only=False,
            reasons=(
                f"{tool.value} {tool_version} lacks required capabilities: {names}; "
                "the version is limited to Pilot Runs",
            ),
            missing_capabilities=missing,
            manifest=manifest,
        )

    def registered_manifests(self) -> tuple[AdapterManifest, ...]:
        return tuple(
            self._manifests[key]
            for key in sorted(self._manifests, key=lambda item: (item[0].value, item[1], item[2]))
        )
