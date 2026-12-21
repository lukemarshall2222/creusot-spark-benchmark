"""Request, corpus, configuration, and supplied-setting pre-start checks."""

from __future__ import annotations

from typing import Any

from scbench.config.approval import ApprovalRunKind, check_configuration_approval
from scbench.core import ExperimentalCondition, PropertyLevel, Tool, canonical_payload_bytes
from scbench.run.models import CheckFailure, RequesterKind, RunKind
from scbench.run.prestart import CheckRegistry, PreStartContext
from scbench.run.settings import flattened_assigned_values, resolve_assigned_settings


def _failure(code: str, message: str, **details: Any) -> CheckFailure:
    return CheckFailure(code=code, message=message, details=details)


def _tool_version_key(context: PreStartContext, tool: Tool) -> tuple[str, ...]:
    pin = context.configuration.tools.get(tool)
    if pin is None:
        return ()
    return (pin.tool_version, f"{tool.value}:{pin.tool_version}", f"{tool.value}/{pin.tool_version}")


def register_request_checks(registry: CheckRegistry) -> None:
    @registry.check("request-shape")
    def request_shape(context: PreStartContext) -> tuple[CheckFailure, ...]:
        request = context.request
        failures: list[CheckFailure] = []
        if request.run_kind != RunKind.REPRODUCTION:
            missing: list[str] = []
            if request.task_version is None:
                missing.append("task_version")
            if request.tool is None:
                missing.append("tool")
            if not request.solution_commit:
                missing.append("solution_commit")
            if request.property_level is None:
                missing.append("property_level")
            if request.requester is None:
                missing.append("requester")
            failures.extend(
                _failure("missing-request-field", f"Run request is missing required field {name!r}", field=name)
                for name in missing
            )
        conditions = request.condition_values()
        if not conditions:
            failures.append(
                _failure("missing-experimental-condition", "Run request names no Experimental Condition")
            )
        elif len(conditions) > 1:
            failures.append(
                _failure(
                    "repeated-experimental-condition",
                    "Run request names more than one Experimental Condition",
                    values=list(conditions),
                )
            )
        else:
            try:
                ExperimentalCondition(conditions[0])
            except ValueError:
                failures.append(
                    _failure(
                        "invalid-experimental-condition",
                        f"Run request names invalid Experimental Condition {conditions[0]!r}",
                        value=conditions[0],
                    )
                )
        if request.run_kind == RunKind.MUTATION:
            if request.base_run is None:
                failures.append(_failure("missing-base-run", "Mutation Run request has no Base Run reference"))
            if request.mutation is None:
                failures.append(_failure("missing-mutation", "Mutation Run request has no Mutation reference"))
        if request.run_kind == RunKind.REPRODUCTION and request.reproduction is None:
            failures.append(
                _failure("missing-reproduction-record", "Reproduction request has no original Run Record reference")
            )
        if request.run_kind == RunKind.POST_CHANGE_VERIFICATION and not request.change_request_id:
            failures.append(
                _failure("missing-change-request", "Post-change verification has no Change Request reference")
            )
        return tuple(failures)

    @registry.check("controller-host-support", depends_on=("request-shape",))
    def controller_host_support(context: PreStartContext) -> tuple[CheckFailure, ...]:
        host = context.controller_host
        if host is None or getattr(host, "operating_system", None) != "Darwin":
            return ()
        detected = (host.macos_release, host.architecture)
        supported = tuple(
            (pair.macos_release, pair.architecture.value)
            for pair in context.configuration.controller.macos_support_pairs.value
        )
        if detected in supported:
            return ()
        return (_failure(
            "unsupported-controller-host-pair",
            (
                f"Controller Host pair {detected[0]}/{detected[1]} is unsupported; "
                "supported pairs are "
                + ", ".join(f"{release}/{architecture}" for release, architecture in supported)
            ),
            detected_pair={"macos_release": detected[0], "architecture": detected[1]},
            supported_pairs=[
                {"macos_release": release, "architecture": architecture}
                for release, architecture in supported
            ],
        ),)

    @registry.check("request-values", depends_on=("request-shape",))
    def request_values(context: PreStartContext) -> tuple[CheckFailure, ...]:
        request = context.request
        failures: list[CheckFailure] = []
        tool = request.valid_tool()
        if tool is None:
            failures.append(_failure("unknown-tool", f"Unknown Tool {request.tool!r}", value=request.tool))
        level = request.valid_property_level()
        if level is None:
            failures.append(
                _failure("unknown-property-level", f"Unknown Property Level {request.property_level!r}")
            )
        if request.task_version is not None:
            if context.task_registry is None:
                failures.append(
                    _failure("task-registry-unavailable", "Task registry is unavailable for Task version resolution")
                )
            else:
                try:
                    context.resolved_task = context.task_registry.resolve_task_version(
                        request.task_version.task_id, request.task_version.version
                    )
                except LookupError:
                    failures.append(
                        _failure(
                            "unknown-task-version",
                            f"Unknown Task version {request.task_version.task_id!r}/{request.task_version.version!r}",
                        )
                    )
        if context.resolved_task is not None and level is not None:
            if level not in context.resolved_task.property_levels:
                failures.append(
                    _failure(
                        "property-level-not-declared",
                        f"Task version does not declare Property Level {level.value!r}",
                    )
                )
        if request.requester is not None and request.requester.kind == RequesterKind.PARTICIPANT:
            if request.requester.identifier not in context.participant_ids:
                failures.append(
                    _failure(
                        "unknown-participant",
                        f"No Participant Metadata exists for {request.requester.identifier!r}",
                    )
                )
        return tuple(failures)

    @registry.check("commit-resolution", depends_on=("request-shape",))
    def commit_resolution(context: PreStartContext) -> tuple[CheckFailure, ...]:
        requested = context.request.solution_commit
        if not requested:
            return ()
        candidates: tuple[str, ...]
        if context.commit_candidates is not None:
            candidates = tuple(commit for commit in context.commit_candidates if commit.startswith(requested))
        elif context.repository_path is not None:
            from scbench.repo.identity import resolve_commit

            resolution = resolve_commit(context.repository_path, requested)
            candidates = resolution.candidates
            if resolution.full_commit is not None:
                context.state["full_commit"] = resolution.full_commit
        else:
            return (
                _failure(
                    "commit-resolution-unavailable",
                    "No Solution repository or immutable commit index is available",
                ),
            )
        if not candidates:
            return (
                _failure(
                    "absent-commit",
                    f"Solution commit {requested!r} resolves to no commit",
                    requested=requested,
                ),
            )
        if len(candidates) > 1:
            return (
                _failure(
                    "ambiguous-commit",
                    f"Solution commit {requested!r} resolves to more than one commit",
                    requested=requested,
                    match_count=len(candidates),
                ),
            )
        context.state["full_commit"] = candidates[0]
        return ()

    @registry.check("configuration-presence", depends_on=("request-values",))
    def configuration_presence(context: PreStartContext) -> tuple[CheckFailure, ...]:
        request = context.request
        tool = request.valid_tool()
        condition = request.valid_condition()
        if request.task_version is None or tool is None or condition is None:
            return ()
        failures: list[CheckFailure] = []
        settings_id = request.task_version.task_id
        if context.resolved_task is not None:
            references = [
                reference
                for reference in context.resolved_task.prover_settings
                if reference.tool == tool and reference.condition == condition
            ]
            if len(references) == 1:
                settings_id = references[0].settings_id
        task_settings = context.configuration.task_settings.get(settings_id)
        entries = [] if task_settings is None else [
            entry for entry in task_settings.entries if entry.tool == tool and entry.condition == condition
        ]
        if len(entries) != 1 or entries[0].run_wall_clock_budget.root < 1:
            failures.append(
                _failure(
                    "missing-run-budget",
                    "Configuration has no positive run-level wall-clock budget for the Task, Tool, and condition",
                )
            )
        if not any(item.tool == tool for item in context.configuration.execution.test_configurations):
            failures.append(
                _failure(
                    "missing-test-configuration",
                    f"Configuration has no Test Configuration for {tool.value}",
                )
            )
        keys = _tool_version_key(context, tool)
        if not keys or not any(key in context.configuration.rules.goal_category_mappings for key in keys):
            version = context.configuration.tools.get(tool).tool_version if tool in context.configuration.tools else "unknown"
            failures.append(
                _failure(
                    "missing-goal-category-mapping",
                    f"Configuration has no Goal Category Mapping for {tool.value} {version}",
                )
            )
        return tuple(failures)

    @registry.check("configuration-approval", depends_on=("request-shape",))
    def configuration_approval(context: PreStartContext) -> tuple[CheckFailure, ...]:
        dependencies = ["proof_policies", "controlled_strategy_modes", "controller"]
        condition = context.request.valid_condition()
        if condition == ExperimentalCondition.CONTROLLED:
            dependencies.append("solvers")
        if context.request.run_kind in {RunKind.MUTATION, RunKind.CONTROL_REPLAY}:
            dependencies.append("mutations")
        result = check_configuration_approval(
            context.configuration,
            ApprovalRunKind.PILOT if context.pilot_run else ApprovalRunKind.STUDY,
            dependencies,
        )
        return tuple(
            _failure("proposed-configuration-value", reason, field=field)
            for reason, field in zip(result.failure_reasons, result.proposed_fields, strict=True)
        )

    @registry.check("adapter-registration", depends_on=("request-values",))
    def adapter_registration(context: PreStartContext) -> tuple[CheckFailure, ...]:
        tool = context.request.valid_tool()
        if tool is None:
            return ()
        pin = context.configuration.tools.get(tool)
        if pin is None:
            return (_failure("missing-tool-pin", f"No pinned Tool version exists for {tool.value}"),)
        if context.adapter_registry is None:
            return (_failure("adapter-registry-unavailable", "Adapter registry is unavailable"),)
        adapter_pin = context.configuration.adapters.get(pin.adapter_id)
        adapter_version = adapter_pin.adapter_version if adapter_pin is not None else None
        manifest = context.adapter_registry.resolve_manifest(tool, pin.tool_version, adapter_version)
        if manifest is None:
            return (
                _failure(
                    "unregistered-adapter",
                    f"No adapter manifest is registered for {tool.value} {pin.tool_version}",
                ),
            )
        if context.adapter is None and adapter_version is not None:
            context.adapter = context.adapter_registry.resolve_adapter(tool, pin.tool_version, adapter_version)
        if context.adapter is None:
            return (_failure("adapter-implementation-unavailable", "Registered adapter implementation is unavailable"),)
        return ()

    @registry.check("assigned-settings", depends_on=("request-values",))
    def assigned_settings(context: PreStartContext) -> tuple[CheckFailure, ...]:
        result = resolve_assigned_settings(
            context.request,
            context.configuration,
            corrected_original_run=context.corrected_original_run,
            base_run=context.base_run,
            task_version=context.resolved_task,
        )
        if result.settings is not None:
            context.assigned_settings = result.settings
        return result.errors

    @registry.check("supplied-settings", depends_on=("controlled-strategy",))
    def supplied_settings(context: PreStartContext) -> tuple[CheckFailure, ...]:
        if context.assigned_settings is None:
            return ()
        assigned = flattened_assigned_values(context.assigned_settings)
        failures: list[CheckFailure] = []
        for name, supplied in context.request.supplied_settings.items():
            if name not in assigned:
                failures.append(
                    _failure(
                        "undeclared-supplied-setting",
                        f"Supplied setting {name!r} is not declared by Assigned Settings",
                        setting=name,
                        supplied=supplied,
                    )
                )
            elif canonical_payload_bytes(supplied) != canonical_payload_bytes(assigned[name]):
                failures.append(
                    _failure(
                        "supplied-setting-mismatch",
                        f"Supplied setting {name!r} differs from Assigned Settings",
                        setting=name,
                        supplied=supplied,
                        assigned=assigned[name],
                    )
                )
        return tuple(failures)

    @registry.check("solution-proof-switches", depends_on=("assigned-settings", "adapter-registration"))
    def solution_proof_switches(context: PreStartContext) -> tuple[CheckFailure, ...]:
        if context.solution_inspection is None:
            assert context.adapter is not None
            commit = context.state.get("full_commit", context.request.solution_commit)
            if commit is None:
                return ()
            context.solution_inspection = context.adapter.inspect_solution(commit)
        assert context.assigned_settings is not None
        assigned = context.assigned_settings.prover_settings.proof_affecting_switch_values
        failures: list[CheckFailure] = []
        for finding in context.solution_inspection.proof_affecting_settings:
            if finding.name not in assigned or assigned[finding.name] != finding.value:
                failures.append(
                    CheckFailure(
                        code="solution-proof-switch-mismatch",
                        message=(
                            f"Solution sets proof-affecting switch {finding.name!r} to "
                            f"{finding.value!r}, not Assigned Settings value {assigned.get(finding.name)!r}"
                        ),
                        location=finding.location,
                        details={
                            "switch": finding.name,
                            "solution_value": finding.value,
                            "assigned_value": assigned.get(finding.name),
                        },
                    )
                )
        return tuple(failures)
