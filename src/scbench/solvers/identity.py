"""Pre-start enforcement for exact controlled Solver identities."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import Field

from scbench.adapters.evidence import DriverIdentity, ResolvedSolver
from scbench.adapters.protocol import ToolAdapter
from scbench.config.models import ExperimentConfiguration, ProverSettings, SolverIdentity
from scbench.core import ExperimentalCondition, Hash, MutationKind, StrictModel, Tool, Unavailable
from scbench.run.models import AssignedSettings, CheckFailure, RunKind, RunRecord
from scbench.run.prestart import CheckRegistry, PreStartContext
from scbench.solvers.resolve import (
    BinaryResolutionError,
    validate_runtime_closure,
)


class ToolSolverIdentityEvidence(StrictModel):
    tool: Tool
    solver: str = Field(min_length=1)
    platform_image_manifest_digest: Hash
    configured_path: str | None = None
    resolved_path: Unavailable[str]
    reported_version: Unavailable[str]
    executable_hash: Unavailable[Hash]
    closure_hash: Unavailable[Hash]
    driver: Unavailable[DriverIdentity]
    closure_resolved: bool


class ControlledSolverIdentityEvidence(StrictModel):
    entries: tuple[ToolSolverIdentityEvidence, ...]
    missing_drivers: tuple[str, ...] = ()


class SolverProbeCollection(StrictModel):
    evidence: ControlledSolverIdentityEvidence
    failures: tuple[CheckFailure, ...]


def _failure(code: str, message: str, **details: Any) -> CheckFailure:
    return CheckFailure(code=code, message=message, details=details)


def _unavailable(reason: str, detail: str) -> Unavailable[Any]:
    return Unavailable.unavailable(reason, detail)


def _settings_for_tool(
    context: PreStartContext, tool: Tool
) -> ProverSettings | None:
    if context.request.task_version is None:
        return None
    settings_id = context.request.task_version.task_id
    resolved = context.resolved_task
    if resolved is not None:
        matches = [
            reference
            for reference in resolved.prover_settings
            if reference.tool == tool
            and reference.condition == ExperimentalCondition.CONTROLLED
        ]
        if len(matches) == 1:
            settings_id = matches[0].settings_id
    task_settings = context.configuration.task_settings.get(settings_id)
    if task_settings is None:
        return None
    matches = [
        entry.settings
        for entry in task_settings.entries
        if entry.tool == tool
        and entry.condition == ExperimentalCondition.CONTROLLED
    ]
    return matches[0] if len(matches) == 1 else None


def _adapter_for_tool(
    configuration: ExperimentConfiguration, registry: Any, tool: Tool
) -> ToolAdapter | None:
    pin = configuration.tools.get(tool)
    if pin is None or registry is None:
        return None
    adapter_pin = configuration.adapters.get(pin.adapter_id)
    if adapter_pin is None:
        return None
    return registry.resolve_adapter(tool, pin.tool_version, adapter_pin.adapter_version)


def _image_for_tool(
    configuration: ExperimentConfiguration, tool: Tool, platform: str
):
    pin = configuration.tools.get(tool)
    if pin is None:
        return None
    images = [image for image in pin.images if image.platform == platform]
    return images[0] if len(images) == 1 else None


def _missing_evidence(
    *,
    tool: Tool,
    solver: str,
    image_digest: Hash,
    reason: str,
    detail: str,
    configured_path: str | None = None,
) -> ToolSolverIdentityEvidence:
    return ToolSolverIdentityEvidence(
        tool=tool,
        solver=solver,
        platform_image_manifest_digest=image_digest,
        configured_path=configured_path,
        resolved_path=_unavailable(reason, detail),
        reported_version=_unavailable(reason, detail),
        executable_hash=_unavailable(reason, detail),
        closure_hash=_unavailable(reason, detail),
        driver=_unavailable("missing-solver-driver", "driver cannot be resolved without a Solver"),
        closure_resolved=False,
    )


def collect_solver_identities(context: PreStartContext) -> SolverProbeCollection:
    """Probe every shared Solver in both Tool images with per-Tool settings."""

    shared = context.configuration.solvers.shared_solver_set.value
    entries: list[ToolSolverIdentityEvidence] = []
    failures: list[CheckFailure] = []
    missing_drivers: list[str] = []
    platform = str(context.state.get("platform", "linux/amd64"))
    for tool in Tool:
        image = _image_for_tool(context.configuration, tool, platform)
        if image is None:
            failures.append(
                _failure(
                    "missing-solver-image",
                    f"No unique {platform} image is configured for {tool.value}",
                    tool=tool.value,
                    platform=platform,
                )
            )
            continue
        settings = _settings_for_tool(context, tool)
        adapter = _adapter_for_tool(context.configuration, context.adapter_registry, tool)
        if settings is None or adapter is None:
            reason = "controlled settings are missing" if settings is None else "adapter is not registered"
            failures.append(
                _failure(
                    "solver-probe-unavailable",
                    f"Cannot probe controlled Solvers for {tool.value}: {reason}",
                    tool=tool.value,
                    reason=reason,
                )
            )
            for expected in shared:
                entries.append(
                    _missing_evidence(
                        tool=tool,
                        solver=expected.name,
                        image_digest=image.manifest_digest,
                        reason="solver-probe-unavailable",
                        detail=reason,
                    )
                )
            continue
        try:
            probed_sequence = tuple(adapter.probe_solvers(image.manifest_digest.hex, settings))
        except BinaryResolutionError as error:
            failures.append(
                _failure(
                    f"solver-{error.reason.value}",
                    error.detail,
                    tool=tool.value,
                    configured_path=error.configured_path,
                )
            )
            for expected in shared:
                entries.append(
                    _missing_evidence(
                        tool=tool,
                        solver=expected.name,
                        image_digest=image.manifest_digest,
                        reason=error.reason.value,
                        detail=error.detail,
                        configured_path=error.configured_path,
                    )
                )
            continue
        except Exception as error:
            failures.append(
                _failure(
                    "solver-probe-failed",
                    f"Solver probe failed for {tool.value}: {type(error).__name__}: {error}",
                    tool=tool.value,
                )
            )
            probed_sequence = ()
        by_name: dict[str, ResolvedSolver] = {}
        duplicates: set[str] = set()
        for solver in probed_sequence:
            if solver.name in by_name:
                duplicates.add(solver.name)
            by_name[solver.name] = solver
        for duplicate in sorted(duplicates):
            failures.append(
                _failure(
                    "duplicate-resolved-solver",
                    f"{tool.value} resolved Solver {duplicate!r} more than once",
                    tool=tool.value,
                    solver=duplicate,
                )
            )
        for expected in shared:
            solver = by_name.get(expected.name)
            if solver is None:
                detail = f"{tool.value} has no configured binary for Solver {expected.name!r}"
                failures.append(
                    _failure(
                        "solver-not-configured",
                        detail,
                        tool=tool.value,
                        solver=expected.name,
                        configured_path=None,
                    )
                )
                entries.append(
                    _missing_evidence(
                        tool=tool,
                        solver=expected.name,
                        image_digest=image.manifest_digest,
                        reason="not-configured",
                        detail=detail,
                    )
                )
                continue
            try:
                raw_closure = adapter.resolve_runtime_closure(
                    image.manifest_digest.hex, solver.executable_path
                )
                closure, closure_errors = validate_runtime_closure(
                    raw_closure,
                    executable_path=solver.executable_path,
                    executable_hash=solver.executable_hash,
                    launcher_policy=context.configuration.solvers.launcher_policy.value,
                )
                closure_hash: Unavailable[Hash] = Unavailable.with_value(closure.closure_hash)
                closure_resolved = not closure_errors
                for detail in closure_errors:
                    failures.append(
                        _failure(
                            "unresolved-runtime-closure",
                            f"Runtime closure for {expected.name!r} under {tool.value} is unresolved: {detail}",
                            tool=tool.value,
                            solver=expected.name,
                            path=solver.executable_path,
                            version=solver.reported_version,
                            executable_hash=solver.executable_hash.hex,
                            closure_hash=closure.closure_hash.hex,
                        )
                    )
            except Exception as error:
                closure_hash = Unavailable.unavailable(
                    "unresolved-runtime-closure", f"{type(error).__name__}: {error}"
                )
                closure_resolved = False
                failures.append(
                    _failure(
                        "unresolved-runtime-closure",
                        f"Runtime closure for {expected.name!r} under {tool.value} could not be resolved",
                        tool=tool.value,
                        solver=expected.name,
                        path=solver.executable_path,
                        version=solver.reported_version,
                        executable_hash=solver.executable_hash.hex,
                    )
                )
            driver = solver.driver
            if driver.state != "value":
                missing_drivers.append(f"{tool.value}:{expected.name}")
            entries.append(
                ToolSolverIdentityEvidence(
                    tool=tool,
                    solver=expected.name,
                    platform_image_manifest_digest=image.manifest_digest,
                    configured_path=solver.executable_path,
                    resolved_path=Unavailable.with_value(solver.executable_path),
                    reported_version=Unavailable.with_value(solver.reported_version),
                    executable_hash=Unavailable.with_value(solver.executable_hash),
                    closure_hash=closure_hash,
                    driver=driver,
                    closure_resolved=closure_resolved,
                )
            )
    return SolverProbeCollection(
        evidence=ControlledSolverIdentityEvidence(
            entries=tuple(entries),
            missing_drivers=tuple(sorted(missing_drivers)),
        ),
        failures=tuple(failures),
    )


def _record_settings(value: RunRecord | AssignedSettings | None) -> AssignedSettings | None:
    return value.assigned_settings if isinstance(value, RunRecord) else value


def select_expected_identities(context: PreStartContext) -> dict[str, SolverIdentity]:
    """Apply reproduction, Solver-version mutation, then configuration precedence."""

    if context.request.run_kind == RunKind.REPRODUCTION:
        original = _record_settings(context.corrected_original_run)
        return dict(original.solver_identities) if original is not None else {}
    if (
        context.request.run_kind == RunKind.MUTATION
        and context.request.mutation is not None
        and context.request.mutation.kind == MutationKind.SOLVER_VERSION_CHANGE.value
    ):
        expected = {
            identity.name: identity
            for identity in context.configuration.solvers.shared_solver_set.value
        }
        changed = {
            key.removeprefix("solver_identities.")
            for key in context.request.mutation.settings_changes
            if key.startswith("solver_identities.")
        }
        for solver_name in changed:
            alternatives = [
                item.identity
                for item in context.configuration.mutations.alternative_solvers
                if item.solver == solver_name
            ]
            if len(alternatives) == 1:
                expected[solver_name] = alternatives[0]
            else:
                expected.pop(solver_name, None)
        return expected
    return {
        identity.name: identity
        for identity in context.configuration.solvers.shared_solver_set.value
    }


def compare_solver_identities(
    shared_solver_names: Sequence[str],
    expected: Mapping[str, SolverIdentity],
    evidence: ControlledSolverIdentityEvidence,
) -> tuple[CheckFailure, ...]:
    """Accept only exact two-Tool identity equality and expected identity equality."""

    failures: list[CheckFailure] = []
    if not shared_solver_names:
        failures.append(
            _failure("empty-shared-solver-set", "The Shared Solver Set is empty")
        )
        return tuple(failures)
    by_key = {(entry.tool, entry.solver): entry for entry in evidence.entries}
    for name in shared_solver_names:
        expected_identity = expected.get(name)
        if expected_identity is None:
            failures.append(
                _failure(
                    "missing-expected-solver-identity",
                    f"Solver {name!r} has no expected identity",
                    solver=name,
                )
            )
        tool_entries = [by_key.get((tool, name)) for tool in Tool]
        available = [entry for entry in tool_entries if entry is not None]
        tool_details = {
            entry.tool.value: {
                "path": entry.resolved_path.value,
                "version": entry.reported_version.value,
                "executable_hash": (
                    entry.executable_hash.value.hex if entry.executable_hash.value else None
                ),
                "closure_hash": entry.closure_hash.value.hex if entry.closure_hash.value else None,
            }
            for entry in available
        }
        if len(available) != len(Tool):
            failures.append(
                _failure(
                    "missing-tool-solver-identity",
                    f"Solver {name!r} was not resolved for both Tools",
                    solver=name,
                    tools=tool_details,
                )
            )
            continue
        if any(
            entry.reported_version.state != "value"
            or entry.executable_hash.state != "value"
            or entry.closure_hash.state != "value"
            or not entry.closure_resolved
            for entry in available
        ):
            failures.append(
                _failure(
                    "unresolved-solver-identity",
                    f"Solver {name!r} has unresolved binary or closure evidence",
                    solver=name,
                    tools=tool_details,
                )
            )
            continue
        first, second = available
        cross_fields = {
            "name": first.solver == second.solver,
            "reported_version": first.reported_version.value == second.reported_version.value,
            "executable_hash": first.executable_hash.value == second.executable_hash.value,
            "closure_hash": first.closure_hash.value == second.closure_hash.value,
        }
        for field, matches in cross_fields.items():
            if not matches:
                failures.append(
                    _failure(
                        "cross-tool-solver-identity-mismatch",
                        f"Solver {name!r} {field} differs between Tools",
                        solver=name,
                        field=field,
                        tools=tool_details,
                    )
                )
        if expected_identity is None:
            continue
        for entry in available:
            expected_fields = {
                "name": expected_identity.name,
                "reported_version": expected_identity.reported_version,
                "executable_hash": expected_identity.executable_hash,
                "closure_hash": expected_identity.runtime_closure_hash,
            }
            actual_fields = {
                "name": entry.solver,
                "reported_version": entry.reported_version.value,
                "executable_hash": entry.executable_hash.value,
                "closure_hash": entry.closure_hash.value,
            }
            for field, expected_value in expected_fields.items():
                if actual_fields[field] != expected_value:
                    failures.append(
                        _failure(
                            "expected-solver-identity-mismatch",
                            f"Solver {name!r} {field} for {entry.tool.value} differs from the expected identity",
                            solver=name,
                            tool=entry.tool.value,
                            field=field,
                            expected=(
                                expected_value.hex
                                if isinstance(expected_value, Hash)
                                else expected_value
                            ),
                            actual=(
                                actual_fields[field].hex
                                if isinstance(actual_fields[field], Hash)
                                else actual_fields[field]
                            ),
                            tools=tool_details,
                        )
                    )
    return tuple(failures)


def solver_identity_failures(context: PreStartContext) -> tuple[CheckFailure, ...]:
    if context.request.valid_condition() != ExperimentalCondition.CONTROLLED:
        return ()
    shared = context.configuration.solvers.shared_solver_set.value
    expected = select_expected_identities(context)
    collection = collect_solver_identities(context) if shared else SolverProbeCollection(
        evidence=ControlledSolverIdentityEvidence(entries=()), failures=()
    )
    context.state["solver_identity_evidence"] = collection.evidence
    comparison = compare_solver_identities(
        [identity.name for identity in shared], expected, collection.evidence
    )
    return collection.failures + comparison


def register_solver_identity_check(registry: CheckRegistry) -> None:
    @registry.check(
        "solver-identity",
        depends_on=("condition-settings", "assigned-settings", "adapter-registration"),
    )
    def solver_identity(context: PreStartContext) -> tuple[CheckFailure, ...]:
        return solver_identity_failures(context)
