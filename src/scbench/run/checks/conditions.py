"""Condition-specific pre-start validation."""

from __future__ import annotations

from typing import Any

from scbench.config.models import ExperimentConfiguration, ProverSettings, TaskConditionSettings
from scbench.core import ExperimentalCondition, Tool, canonical_payload_bytes
from scbench.run.models import CheckFailure, RunKind, RunRecord, RunRequest
from scbench.run.prestart import CheckRegistry, PreStartContext


def _failure(code: str, message: str, **details: Any) -> CheckFailure:
    return CheckFailure(code=code, message=message, details=details)


def mutation_condition_failures(
    request: RunRequest, base_condition: ExperimentalCondition | str | None
) -> tuple[CheckFailure, ...]:
    if request.run_kind != RunKind.MUTATION or base_condition is None:
        return ()
    requested = request.valid_condition()
    try:
        base = ExperimentalCondition(base_condition)
    except ValueError:
        return (_failure("invalid-base-condition", f"Base Run has invalid condition {base_condition!r}"),)
    if requested is not None and requested != base:
        return (
            _failure(
                "mutation-condition-mismatch",
                "Mutation Run Experimental Condition differs from its Base Run",
                mutation_condition=requested.value,
                base_condition=base.value,
            ),
        )
    return ()


def _entry(
    configuration: ExperimentConfiguration,
    task_id: str,
    tool: Tool,
    condition: ExperimentalCondition,
) -> TaskConditionSettings | None:
    task = configuration.task_settings.get(task_id)
    if task is None:
        return None
    values = [item for item in task.entries if item.tool == tool and item.condition == condition]
    return values[0] if len(values) == 1 else None


def _resource_map(settings: ProverSettings) -> dict[str, tuple[str, int]]:
    return {item.solver: (item.units, item.value) for item in settings.resource_limits}


def controlled_condition_failures(
    configuration: ExperimentConfiguration, task_id: str
) -> tuple[CheckFailure, ...]:
    entries = {
        tool: _entry(configuration, task_id, tool, ExperimentalCondition.CONTROLLED)
        for tool in Tool
    }
    failures: list[CheckFailure] = []
    for tool, entry in entries.items():
        if entry is None:
            failures.append(
                _failure(
                    "missing-controlled-tool-entry",
                    f"Controlled settings entry is missing for {tool.value}",
                    tool=tool.value,
                )
            )
    if any(entry is None for entry in entries.values()):
        return tuple(failures)
    gnat = entries[Tool.GNATPROVE]
    creusot = entries[Tool.CREUSOT]
    assert gnat is not None and creusot is not None
    settings_by_tool = {Tool.GNATPROVE: gnat.settings, Tool.CREUSOT: creusot.settings}
    shared = {identity.name for identity in configuration.solvers.shared_solver_set.value}
    for tool, settings in settings_by_tool.items():
        if not settings.solvers:
            failures.append(
                _failure("empty-controlled-solver-list", f"Controlled Solver list is empty for {tool.value}")
            )
        outside = sorted(set(settings.solvers) - shared)
        for solver in outside:
            failures.append(
                _failure(
                    "solver-outside-shared-set",
                    f"Controlled Solver {solver!r} for {tool.value} is outside the Shared Solver Set",
                    tool=tool.value,
                    solver=solver,
                )
            )
    if gnat.settings.solvers != creusot.settings.solvers:
        failures.append(
            _failure(
                "unequal-controlled-solver-lists",
                "Controlled Solver lists differ between Tools",
                GNATprove=gnat.settings.solvers,
                Creusot=creusot.settings.solvers,
            )
        )
    if canonical_payload_bytes(gnat.settings.per_goal_time_limit) != canonical_payload_bytes(
        creusot.settings.per_goal_time_limit
    ):
        failures.append(
            _failure(
                "unequal-controlled-time-limits",
                "Controlled per-goal time-limit value, measure, or scope differs between Tools",
                GNATprove=gnat.settings.per_goal_time_limit.model_dump(mode="json"),
                Creusot=creusot.settings.per_goal_time_limit.model_dump(mode="json"),
            )
        )
    gnat_resources = _resource_map(gnat.settings)
    creusot_resources = _resource_map(creusot.settings)
    for solver in sorted(set(gnat_resources) | set(creusot_resources)):
        if gnat_resources.get(solver) != creusot_resources.get(solver):
            failures.append(
                _failure(
                    "unequal-controlled-resource-limit",
                    f"Controlled resource limit for Solver {solver!r} differs between Tools",
                    solver=solver,
                    GNATprove=gnat_resources.get(solver),
                    Creusot=creusot_resources.get(solver),
                )
            )
    for tool, entry in entries.items():
        assert entry is not None
        alignment = entry.strategy_alignment
        if alignment is None:
            failures.append(
                _failure(
                    "missing-strategy-alignment",
                    f"Prover Strategy Alignment is missing for {tool.value}",
                )
            )
            continue
        for component in ("proof_strategy", "goal_splitting", "parallelism"):
            value = getattr(alignment, component, None)
            if value is None:
                failures.append(
                    _failure(
                        "incomplete-strategy-alignment",
                        f"Prover Strategy Alignment omits {component!r} for {tool.value}",
                    )
                )
            elif not value.aligned and not value.reason:
                failures.append(
                    _failure(
                        "unaligned-strategy-without-reason",
                        f"Prover Strategy Alignment marks {component!r} unaligned without a reason",
                    )
                )
    return tuple(failures)


def out_of_box_condition_failures(
    configuration: ExperimentConfiguration, task_id: str, tool: Tool
) -> tuple[CheckFailure, ...]:
    entry = _entry(configuration, task_id, tool, ExperimentalCondition.OUT_OF_THE_BOX)
    defaults = configuration.out_of_box_defaults.get(tool)
    failures: list[CheckFailure] = []
    if entry is None:
        failures.append(
            _failure("missing-out-of-box-entry", f"Out-of-the-box settings entry is missing for {tool.value}")
        )
        return tuple(failures)
    if defaults is None:
        failures.append(
            _failure("missing-out-of-box-defaults", f"Declared defaults are missing for {tool.value}")
        )
        return tuple(failures)
    component_names = (
        "solvers",
        "per_goal_time_limit",
        "resource_limits",
        "proof_strategy",
        "goal_splitting",
        "parallelism",
        "proof_affecting_switch_values",
    )
    for name in component_names:
        actual = getattr(entry.settings, name)
        expected = getattr(defaults.settings, name)
        if canonical_payload_bytes(actual) != canonical_payload_bytes(expected):
            failures.append(
                _failure(
                    "out-of-box-default-mismatch",
                    f"Out-of-the-box component {name!r} differs from the declared default",
                    component=name,
                    entry=actual,
                    default=expected,
                )
            )
    required_sources = {
        "solvers",
        "per_goal_time_limit",
        "resource_limits",
        "proof_strategy",
        "goal_splitting",
        "parallelism",
    }
    for name in sorted(required_sources - set(defaults.component_sources)):
        failures.append(
            _failure(
                "missing-out-of-box-default-source",
                f"Out-of-the-box default {name!r} has no declared source",
                component=name,
            )
        )
    bundled = {solver.name for solver in defaults.bundled_solvers}
    for solver in defaults.settings.solvers:
        if solver not in bundled:
            failures.append(
                _failure(
                    "missing-bundled-solver-declaration",
                    f"Out-of-the-box Solver {solver!r} has no bundled Solver declaration and source",
                    solver=solver,
                )
            )
    return tuple(failures)


def register_condition_checks(registry: CheckRegistry) -> None:
    @registry.check("condition-settings", depends_on=("request-values",))
    def condition_settings(context: PreStartContext) -> tuple[CheckFailure, ...]:
        request = context.request
        condition = request.valid_condition()
        tool = request.valid_tool()
        if request.task_version is None or condition is None or tool is None:
            return ()
        settings_id = request.task_version.task_id
        if context.resolved_task is not None:
            references = [
                reference
                for reference in context.resolved_task.prover_settings
                if reference.tool == tool and reference.condition == condition
            ]
            if len(references) == 1:
                settings_id = references[0].settings_id
        if condition == ExperimentalCondition.CONTROLLED:
            failures = controlled_condition_failures(
                context.configuration, settings_id
            )
        else:
            failures = out_of_box_condition_failures(
                context.configuration, settings_id, tool
            )
        base_condition = context.base_condition
        if base_condition is None and isinstance(context.base_run, RunRecord):
            base_condition = context.base_run.experimental_condition
        return failures + mutation_condition_failures(request, base_condition)
