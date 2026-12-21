"""Deterministic Assigned Settings resolution from immutable inputs."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from scbench.config.models import ExperimentConfiguration, ProverSettings
from scbench.core import MutationKind, StrictModel
from scbench.corpus.models import TaskVersion
from scbench.run.models import (
    AssignedSettings,
    CheckFailure,
    RunKind,
    RunRecord,
    RunRequest,
    SettingSource,
    SettingSourceKind,
)


class SettingsResolution(StrictModel):
    settings: AssignedSettings | None = None
    errors: tuple[CheckFailure, ...] = ()


_COMPONENTS = (
    "per_goal_time_limit",
    "proof_strategy",
    "goal_splitting",
    "parallelism",
)


def _source(kind: SettingSourceKind, reference: str) -> SettingSource:
    return SettingSource(kind=kind, reference=reference)


def _record_settings(value: RunRecord | AssignedSettings | None) -> AssignedSettings | None:
    if isinstance(value, RunRecord):
        return value.assigned_settings
    return value


def _configuration_settings(
    request: RunRequest,
    configuration: ExperimentConfiguration,
    task_version: TaskVersion | None = None,
) -> SettingsResolution:
    if request.task_version is None or request.valid_tool() is None or request.valid_condition() is None:
        return SettingsResolution(
            errors=(
                CheckFailure(
                    code="settings-request-unresolved",
                    message="Task version, Tool, and Experimental Condition must be valid before settings resolution",
                ),
            )
        )
    task_id = request.task_version.task_id
    tool = request.valid_tool()
    condition = request.valid_condition()
    settings_id = task_id
    if task_version is not None:
        references = [
            reference
            for reference in task_version.prover_settings
            if reference.tool == tool and reference.condition == condition
        ]
        if len(references) != 1:
            return SettingsResolution(
                errors=(
                    CheckFailure(
                        code="missing-settings-reference",
                        message=(
                            f"Task {task_id!r} has no unique Prover Settings reference for "
                            f"{tool.value} under {condition.value}"
                        ),
                    ),
                )
            )
        settings_id = references[0].settings_id
    task_settings = configuration.task_settings.get(settings_id)
    if task_settings is None:
        return SettingsResolution(
            errors=(
                CheckFailure(
                    code="missing-settings-entry",
                    message=(
                        f"Task {task_id!r} has no settings entry for {tool.value} "
                        f"under {condition.value}"
                    ),
                    details={"task": task_id, "tool": tool.value, "condition": condition.value},
                ),
            )
        )
    entries = [
        entry
        for entry in task_settings.entries
        if entry.tool == tool and entry.condition == condition
    ]
    if len(entries) != 1:
        return SettingsResolution(
            errors=(
                CheckFailure(
                    code="missing-settings-entry",
                    message=(
                        f"Task {task_id!r} has no unique settings entry for {tool.value} "
                        f"under {condition.value}"
                    ),
                    details={"entry_count": len(entries)},
                ),
            )
        )
    entry = entries[0]
    errors: list[CheckFailure] = []
    for component in _COMPONENTS:
        setting = getattr(entry.settings, component, None)
        if setting is None or getattr(setting, "state", None) not in {"value", "not_applicable"}:
            errors.append(
                CheckFailure(
                    code="undeclared-settings-component",
                    message=f"Prover Settings component {component!r} has neither a value nor explicit not-applicable declaration",
                    details={"component": component},
                )
            )
    if errors:
        return SettingsResolution(errors=tuple(errors))

    switches = dict(entry.settings.proof_affecting_switch_values)
    sources: dict[str, SettingSource] = {}
    entry_path = f"task_settings.{settings_id}.{tool.value}.{condition.value}"
    sources["prover_settings.solvers"] = _source(
        SettingSourceKind.CONFIGURATION, f"{entry_path}.settings.solvers"
    )
    sources["prover_settings.resource_limits"] = _source(
        SettingSourceKind.CONFIGURATION, f"{entry_path}.settings.resource_limits"
    )
    for component in _COMPONENTS:
        sources[f"prover_settings.{component}"] = _source(
            SettingSourceKind.CONFIGURATION, f"{entry_path}.settings.{component}"
        )

    declared_switches = {switch.name: switch for switch in configuration.proof_policies.affecting_switches.get(tool, [])}
    for name, declaration in declared_switches.items():
        path = f"prover_settings.proof_affecting_switch_values.{name}"
        if name in switches:
            sources[path] = _source(
                SettingSourceKind.CONFIGURATION,
                f"{entry_path}.settings.proof_affecting_switch_values.{name}",
            )
        else:
            switches[name] = declaration.default
            sources[path] = _source(
                SettingSourceKind.PINNED_DEFAULT,
                f"proof_policies.affecting_switches.{tool.value}.{name}.default",
            )
    # An entry may explicitly declare a switch before the global declaration is
    # loaded; preserve it so the request check can report that configuration defect.
    for name in entry.settings.proof_affecting_switch_values:
        sources.setdefault(
            f"prover_settings.proof_affecting_switch_values.{name}",
            _source(
                SettingSourceKind.CONFIGURATION,
                f"{entry_path}.settings.proof_affecting_switch_values.{name}",
            ),
        )

    prover = entry.settings.model_copy(
        update={"proof_affecting_switch_values": switches}
    )
    controlled_mode: str | None = None
    controlled_fixture_hash = None
    if condition.value == "controlled":
        # Selection is capability-evidence dependent and is completed by the
        # controlled-strategy pre-start check. Never choose an unproven first
        # entry here or fall back to a stock command.
        sources["controlled_strategy_mode"] = _source(
            SettingSourceKind.CONFIGURATION,
            f"controlled_strategy_modes.{tool.value}",
        )
    certificate = configuration.proof_policies.certificate_mode.value
    sources["proof_certificate_mode"] = _source(
        SettingSourceKind.CONFIGURATION, "proof_policies.certificate_mode"
    )
    identities = {
        identity.name: identity
        for identity in configuration.solvers.shared_solver_set.value
        if identity.name in prover.solvers
    }
    if identities:
        sources["solver_identities"] = _source(
            SettingSourceKind.CONFIGURATION, "solvers.shared_solver_set"
        )
    return SettingsResolution(
        settings=AssignedSettings.create(
            prover_settings=prover,
            solver_identities=identities,
            controlled_strategy_mode=controlled_mode,
            controlled_strategy_fixture_hash=controlled_fixture_hash,
            proof_certificate_mode=certificate,
            value_sources=sources,
        )
    )


def _mutation_settings(
    request: RunRequest, base: AssignedSettings | None
) -> SettingsResolution:
    if base is None:
        return SettingsResolution(
            errors=(CheckFailure(code="missing-base-run", message="Mutation requires its immutable Base Run"),)
        )
    if request.mutation is None:
        return SettingsResolution(
            errors=(CheckFailure(code="missing-mutation", message="Mutation Run requires a Mutation reference"),)
        )
    try:
        kind = MutationKind(request.mutation.kind)
    except ValueError:
        return SettingsResolution(
            errors=(
                CheckFailure(
                    code="invalid-mutation-kind",
                    message=f"Unknown Mutation kind {request.mutation.kind!r}",
                ),
            )
        )
    changes = request.mutation.settings_changes
    allowed_prefixes: tuple[str, ...]
    if kind == MutationKind.SOLVER_SEED_CHANGE:
        allowed_prefixes = ("proof_affecting_switch_values.",)
    elif kind == MutationKind.SOLVER_VERSION_CHANGE:
        allowed_prefixes = ("solver_identities.",)
    else:
        allowed_prefixes = ()
    forbidden = sorted(
        key for key in changes if not any(key.startswith(prefix) for prefix in allowed_prefixes)
    )
    if forbidden:
        return SettingsResolution(
            errors=tuple(
                CheckFailure(
                    code="mutation-settings-overreach",
                    message=f"Mutation {kind.value!r} may not change Assigned Settings value {key!r}",
                    details={"setting": key, "mutation_kind": kind.value},
                )
                for key in forbidden
            )
        )

    prover = base.prover_settings
    identities = dict(base.solver_identities)
    sources = dict(base.value_sources)
    switch_values = dict(prover.proof_affecting_switch_values)
    for path, value in changes.items():
        if path.startswith("proof_affecting_switch_values."):
            name = path.removeprefix("proof_affecting_switch_values.")
            switch_values[name] = value
            sources[f"prover_settings.proof_affecting_switch_values.{name}"] = _source(
                SettingSourceKind.MUTATION, f"mutation:{request.mutation.mutation_id}:{path}"
            )
        elif path.startswith("solver_identities."):
            name = path.removeprefix("solver_identities.")
            from scbench.config.models import SolverIdentity

            identities[name] = SolverIdentity.model_validate(value)
            sources[f"solver_identities.{name}"] = _source(
                SettingSourceKind.MUTATION, f"mutation:{request.mutation.mutation_id}:{path}"
            )
    prover = prover.model_copy(update={"proof_affecting_switch_values": switch_values})
    for path in list(sources):
        if sources[path].kind != SettingSourceKind.MUTATION:
            sources[path] = _source(SettingSourceKind.BASE_RUN, base.settings_hash.hex)
    return SettingsResolution(
        settings=AssignedSettings.create(
            prover_settings=prover,
            solver_identities=identities,
            controlled_strategy_mode=base.controlled_strategy_mode,
            controlled_strategy_fixture_hash=base.controlled_strategy_fixture_hash,
            proof_certificate_mode=base.proof_certificate_mode,
            value_sources=sources,
        )
    )


def resolve_assigned_settings(
    request: RunRequest,
    configuration: ExperimentConfiguration,
    *,
    corrected_original_run: RunRecord | AssignedSettings | None = None,
    base_run: RunRecord | AssignedSettings | None = None,
    task_version: TaskVersion | None = None,
) -> SettingsResolution:
    """Resolve settings without consulting mutable process or request state."""

    if request.run_kind == RunKind.REPRODUCTION:
        original = _record_settings(corrected_original_run)
        if original is None:
            return SettingsResolution(
                errors=(
                    CheckFailure(
                        code="missing-reproduction-record",
                        message="Reproduction requires the corrected original Run Record",
                    ),
                )
            )
        sources = {
            path: _source(SettingSourceKind.CORRECTED_ORIGINAL_RUN, original.settings_hash.hex)
            for path in original.value_sources
        }
        return SettingsResolution(
            settings=AssignedSettings.create(
                prover_settings=original.prover_settings,
                solver_identities=original.solver_identities,
                controlled_strategy_mode=original.controlled_strategy_mode,
                controlled_strategy_fixture_hash=original.controlled_strategy_fixture_hash,
                proof_certificate_mode=original.proof_certificate_mode,
                value_sources=sources,
            )
        )
    if request.run_kind in {RunKind.MUTATION, RunKind.CONTROL_REPLAY}:
        if request.run_kind == RunKind.CONTROL_REPLAY and request.mutation is None:
            base = _record_settings(base_run)
            if base is None:
                return SettingsResolution(
                    errors=(CheckFailure(code="missing-base-run", message="Control replay requires its Base Run"),)
                )
            sources = {
                path: _source(SettingSourceKind.BASE_RUN, base.settings_hash.hex)
                for path in base.value_sources
            }
            return SettingsResolution(
                settings=AssignedSettings.create(
                    prover_settings=base.prover_settings,
                    solver_identities=base.solver_identities,
                    controlled_strategy_mode=base.controlled_strategy_mode,
                    controlled_strategy_fixture_hash=base.controlled_strategy_fixture_hash,
                    proof_certificate_mode=base.proof_certificate_mode,
                    value_sources=sources,
                )
            )
        return _mutation_settings(request, _record_settings(base_run))
    return _configuration_settings(request, configuration, task_version)


def flattened_assigned_values(settings: AssignedSettings) -> dict[str, Any]:
    """Return public setting paths used only by supplied-setting refusal checks."""

    prover = settings.prover_settings
    values: dict[str, Any] = {
        "solvers": list(prover.solvers),
        "per_goal_time_limit": prover.per_goal_time_limit.model_dump(mode="json"),
        "resource_limits": [item.model_dump(mode="json") for item in prover.resource_limits],
        "proof_strategy": prover.proof_strategy.model_dump(mode="json"),
        "goal_splitting": prover.goal_splitting.model_dump(mode="json"),
        "parallelism": prover.parallelism.model_dump(mode="json"),
        "controlled_strategy_mode": settings.controlled_strategy_mode,
        "controlled_strategy_fixture_hash": (
            settings.controlled_strategy_fixture_hash.hex
            if settings.controlled_strategy_fixture_hash is not None
            else None
        ),
        "proof_certificate_mode": settings.proof_certificate_mode.model_dump(mode="json"),
    }
    values.update(
        {
            f"proof_affecting_switches.{name}": value
            for name, value in prover.proof_affecting_switch_values.items()
        }
    )
    return values
