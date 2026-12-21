"""Controlled strategy mode registration, selection, and pre-start enforcement."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Self

from pydantic import Field, field_validator, model_validator

from scbench.config.models import ControlledStrategyMode, ExperimentConfiguration
from scbench.core import ExperimentalCondition, Hash, StrictModel, Tool
from scbench.run.models import AssignedSettings, CheckFailure, SettingSource, SettingSourceKind
from scbench.run.prestart import CheckRegistry, PreStartContext


class EffectiveLimitEvidenceKind(StrEnum):
    """Supported sources that prove the limit passed to a Solver."""

    LAUNCH_ARGV = "launch-argv"
    PROCESS_TELEMETRY = "process-telemetry"
    TOOL_OUTPUT = "tool-output"


_PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
_ALLOWED_PLACEHOLDERS = frozenset({"limit_ms", "solver", "source", "output"})


class RegisteredControlledStrategyMode(StrictModel):
    """One adapter mode whose exact capability fixture has been executed."""

    adapter_id: str = Field(min_length=1)
    adapter_version: str = Field(min_length=1)
    name: str = Field(min_length=1)
    command_template: tuple[str, ...] = Field(min_length=1)
    effective_limit_evidence: EffectiveLimitEvidenceKind
    fixture_hash: Hash
    fixture_passed: bool

    @field_validator("command_template")
    @classmethod
    def validate_command_template(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not argument for argument in value):
            raise ValueError("controlled strategy command arguments cannot be empty")
        for argument in value:
            without_placeholders = _PLACEHOLDER.sub("", argument)
            if "{" in without_placeholders or "}" in without_placeholders:
                raise ValueError(f"malformed command-template placeholder in {argument!r}")
            unknown = set(_PLACEHOLDER.findall(argument)) - _ALLOWED_PLACEHOLDERS
            if unknown:
                raise ValueError(
                    "unsupported command-template placeholder(s): " + ", ".join(sorted(unknown))
                )
        return value


class ModeRejection(StrictModel):
    mode_name: str = Field(min_length=1)
    fixture_hash: Hash
    code: str = Field(min_length=1)
    detail: str = Field(min_length=1)


class ControlledStrategySelection(StrictModel):
    tool: Tool
    selected: RegisteredControlledStrategyMode | None = None
    rejected: tuple[ModeRejection, ...] = ()

    @model_validator(mode="after")
    def require_result(self) -> Self:
        if self.selected is None and not self.rejected:
            raise ValueError("strategy selection requires a selected mode or a rejection")
        return self


class StrategyModeRegistry:
    """Registry of fixture-proven modes for exact adapter versions."""

    def __init__(self) -> None:
        self._modes: dict[tuple[str, str, str], RegisteredControlledStrategyMode] = {}

    def register(self, mode: RegisteredControlledStrategyMode) -> None:
        key = (mode.adapter_id, mode.adapter_version, mode.name)
        existing = self._modes.get(key)
        if existing is not None and existing != mode:
            raise ValueError(
                f"a different controlled strategy mode is already registered for {mode.adapter_id} "
                f"{mode.adapter_version} mode {mode.name!r}"
            )
        self._modes[key] = mode

    def registered_modes(self) -> tuple[RegisteredControlledStrategyMode, ...]:
        return tuple(self._modes[key] for key in sorted(self._modes))

    def select(
        self,
        *,
        tool: Tool,
        adapter_id: str,
        adapter_version: str,
        approved_modes: tuple[ControlledStrategyMode, ...] | list[ControlledStrategyMode],
    ) -> ControlledStrategySelection:
        """Select the first fully matching, fixture-proven mode in approved order."""

        rejected: list[ModeRejection] = []
        if not approved_modes:
            return ControlledStrategySelection(
                tool=tool,
                rejected=(
                    ModeRejection(
                        mode_name="<none>",
                        fixture_hash=Hash.from_hex("0" * 64),
                        code="no-controlled-strategy-modes",
                        detail=f"no Controlled strategy mode is approved for {tool.value}",
                    ),
                ),
            )
        for configured in approved_modes:
            registered = self._modes.get((adapter_id, adapter_version, configured.name))
            rejection = self._validate_configured_mode(configured, registered)
            if rejection is None:
                assert registered is not None
                return ControlledStrategySelection(
                    tool=tool,
                    selected=registered,
                    rejected=tuple(rejected),
                )
            rejected.append(rejection)
        return ControlledStrategySelection(tool=tool, rejected=tuple(rejected))

    @staticmethod
    def _validate_configured_mode(
        configured: ControlledStrategyMode,
        registered: RegisteredControlledStrategyMode | None,
    ) -> ModeRejection | None:
        if registered is None:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="strategy-mode-not-registered",
                detail=(
                    f"capability fixture {configured.fixture_hash.hex} for mode "
                    f"{configured.name!r} is not registered"
                ),
            )
        if configured.adapter_id != registered.adapter_id:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="strategy-adapter-mismatch",
                detail=f"mode {configured.name!r} belongs to adapter {configured.adapter_id!r}",
            )
        if configured.fixture_hash != registered.fixture_hash:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="strategy-fixture-mismatch",
                detail=(
                    f"configured fixture {configured.fixture_hash.hex} does not match registered "
                    f"fixture {registered.fixture_hash.hex} for mode {configured.name!r}"
                ),
            )
        if tuple(configured.command_template) != registered.command_template:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="strategy-command-template-mismatch",
                detail=f"configured command template for mode {configured.name!r} is not fixture-proven",
            )
        try:
            evidence = EffectiveLimitEvidenceKind(configured.effective_limit_evidence)
        except ValueError:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="unsupported-effective-limit-evidence",
                detail=(
                    f"mode {configured.name!r} declares unsupported effective-limit evidence "
                    f"{configured.effective_limit_evidence!r}"
                ),
            )
        if evidence != registered.effective_limit_evidence:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="strategy-limit-evidence-mismatch",
                detail=f"effective-limit evidence for mode {configured.name!r} is not fixture-proven",
            )
        if not registered.fixture_passed:
            return ModeRejection(
                mode_name=configured.name,
                fixture_hash=configured.fixture_hash,
                code="strategy-capability-fixture-failed",
                detail=(
                    f"capability fixture {configured.fixture_hash.hex} failed for mode "
                    f"{configured.name!r}"
                ),
            )
        return None


def assign_selected_mode(
    settings: AssignedSettings, selected: RegisteredControlledStrategyMode
) -> AssignedSettings:
    """Return immutable Assigned Settings containing the proven mode identity."""

    sources = dict(settings.value_sources)
    sources["controlled_strategy_mode"] = SettingSource(
        kind=SettingSourceKind.CONFIGURATION,
        reference=f"controlled_strategy_modes.{selected.adapter_id}.{selected.name}",
    )
    sources["controlled_strategy_fixture_hash"] = SettingSource(
        kind=SettingSourceKind.CONFIGURATION,
        reference=f"controlled_strategy_modes.{selected.adapter_id}.{selected.name}.fixture_hash",
    )
    return AssignedSettings.create(
        prover_settings=settings.prover_settings,
        solver_identities=settings.solver_identities,
        controlled_strategy_mode=selected.name,
        controlled_strategy_fixture_hash=selected.fixture_hash,
        proof_certificate_mode=settings.proof_certificate_mode,
        value_sources=sources,
    )


def controlled_strategy_failures(context: PreStartContext) -> tuple[CheckFailure, ...]:
    """Select a proven mode or return complete refusal evidence without fallback."""

    if context.request.valid_condition() != ExperimentalCondition.CONTROLLED:
        return ()
    tool = context.request.valid_tool()
    if tool is None or context.assigned_settings is None:
        return ()
    pin = context.configuration.tools.get(tool)
    if pin is None:
        return (
            CheckFailure(code="missing-tool-pin", message=f"No pinned Tool version exists for {tool.value}"),
        )
    adapter_pin = context.configuration.adapters.get(pin.adapter_id)
    if adapter_pin is None:
        return (
            CheckFailure(
                code="missing-adapter-pin",
                message=f"No pinned adapter exists for {tool.value} adapter {pin.adapter_id!r}",
            ),
        )
    registry = getattr(context.adapter_registry, "strategy_modes", None)
    if registry is None:
        return (
            CheckFailure(
                code="strategy-mode-registry-unavailable",
                message="Controlled strategy mode registry is unavailable; stock command fallback is forbidden",
            ),
        )
    approved = context.configuration.controlled_strategy_modes.value.get(tool, [])
    selection = registry.select(
        tool=tool,
        adapter_id=pin.adapter_id,
        adapter_version=adapter_pin.adapter_version,
        approved_modes=approved,
    )
    context.state["controlled_strategy_selection"] = selection
    if selection.selected is not None:
        context.assigned_settings = assign_selected_mode(
            context.assigned_settings, selection.selected
        )
        return ()
    return tuple(
        CheckFailure(
            code=rejection.code,
            message=(
                f"Controlled strategy mode {rejection.mode_name!r} is not proven by capability "
                f"fixture {rejection.fixture_hash.hex}: {rejection.detail}; stock command fallback is forbidden"
            ),
            details={
                "tool": tool.value,
                "mode": rejection.mode_name,
                "fixture_hash": rejection.fixture_hash.hex,
            },
        )
        for rejection in selection.rejected
    )


def register_controlled_strategy_check(registry: CheckRegistry) -> None:
    @registry.check(
        "controlled-strategy",
        depends_on=("assigned-settings", "adapter-registration", "condition-settings"),
    )
    def controlled_strategy(context: PreStartContext) -> tuple[CheckFailure, ...]:
        return controlled_strategy_failures(context)
