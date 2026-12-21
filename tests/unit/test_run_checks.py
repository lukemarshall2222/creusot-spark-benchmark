from __future__ import annotations

from uuid import uuid4

import pytest

from scbench.adapters import (
    InspectedAdaImport,
    InspectedDependency,
    InspectedLockfile,
    InspectedProofSetting,
    SolutionInspection,
)
from scbench.config.models import ApprovalStatus, ConfigDurationMs, ExplicitSetting
from scbench.core import ExperimentalCondition, Hash, SourceLocation, Tool, content_hash
from scbench.run.checks.build_policy import build_policy_failures
from scbench.run.checks.conditions import (
    controlled_condition_failures,
    out_of_box_condition_failures,
)
from scbench.run.models import RunKind
from scbench.run.prestart import PreStartContext, PreStartEngine, registered_default_checks
from scbench.store import InMemoryResultsStore
from tests.run_helpers import (
    TaskRegistryStub,
    adapter_registry,
    configuration_hash,
    request,
    run_configuration,
)


def digest(seed: str) -> Hash:
    return Hash.from_hex(content_hash("run-check-test-v1", seed.encode()))


def location(path: str = "src/main.rs", line: int = 1) -> SourceLocation:
    return SourceLocation(repo_path=path, line=line)


def inspection(**updates: object) -> SolutionInspection:
    values: dict[str, object] = {
        "commit": "a" * 40,
        "source_files": ("src/main.rs",),
        "proof_affecting_settings": (),
        "build_scripts": (),
        "dependencies": (),
        "lockfile": InspectedLockfile(
            location=location("Cargo.lock"),
            content_hash=digest("lock"),
            expected_content_hash=digest("lock"),
            matches_vendored_snapshot=True,
        ),
        "ada_external_commands": (),
        "ada_imports": (),
    }
    values.update(updates)
    return SolutionInspection(**values)


def context(req=None, *, configuration=None, solution=None) -> PreStartContext:
    registry, adapter = adapter_registry()
    return PreStartContext(
        request=req or request(),
        configuration=configuration or run_configuration(),
        configuration_hash=configuration_hash(),
        results_store=InMemoryResultsStore(),
        task_registry=TaskRegistryStub(),
        participant_ids=frozenset({"P001"}),
        adapter_registry=registry,
        adapter=adapter,
        solution_inspection=solution or inspection(),
        commit_candidates=("a" * 40,),
    )


def failure_codes(outcome) -> set[str]:
    return {
        reason.code
        for result in outcome.results
        if result.status.value == "failed"
        for reason in result.reasons
    }


@pytest.mark.parametrize(
    ("req", "code"),
    [
        (request().model_copy(update={"task_version": None}), "missing-request-field"),
        (request().model_copy(update={"tool": None}), "missing-request-field"),
        (request(commit=None), "missing-request-field"),
        (request(property_level=None), "missing-request-field"),
        (request(participant=None), "missing-request-field"),
        (request(condition=None), "missing-experimental-condition"),
        (request(condition=("controlled", "out-of-the-box")), "repeated-experimental-condition"),
        (request(condition="invalid"), "invalid-experimental-condition"),
    ],
)
def test_request_shape_refusal_reasons(req, code: str) -> None:
    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context(req), required_checks=("request-shape",)
    )

    assert code in failure_codes(outcome)


@pytest.mark.parametrize(
    ("req", "code"),
    [
        (request(tool="other"), "unknown-tool"),
        (request(property_level="other"), "unknown-property-level"),
        (request(participant="missing"), "unknown-participant"),
        (
            request().model_copy(
                update={"task_version": request().task_version.model_copy(update={"version": "missing"})}
            ),
            "unknown-task-version",
        ),
    ],
)
def test_request_value_refusal_reasons(req, code: str) -> None:
    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context(req), required_checks=("request-values",)
    )

    assert code in failure_codes(outcome)


@pytest.mark.parametrize(
    ("candidates", "code"),
    [((), "absent-commit"), (("a" * 40, "a" * 39 + "b"), "ambiguous-commit")],
)
def test_commit_resolution_refusal_reasons(candidates: tuple[str, ...], code: str) -> None:
    ctx = context(request(commit="a"))
    ctx.commit_candidates = candidates

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        ctx, required_checks=("commit-resolution",)
    )

    assert code in failure_codes(outcome)


def test_configuration_check_reports_budget_tests_and_mapping_together() -> None:
    configuration = run_configuration()
    task = configuration.task_settings["task"]
    entries = tuple(
        entry.model_copy(update={"run_wall_clock_budget": ConfigDurationMs(0)})
        for entry in task.entries
    )
    configuration = configuration.model_copy(
        update={
            "task_settings": {"task": task.model_copy(update={"entries": entries})},
            "execution": configuration.execution.model_copy(update={"test_configurations": []}),
            "rules": configuration.rules.model_copy(update={"goal_category_mappings": {}}),
        }
    )

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context(configuration=configuration), required_checks=("configuration-presence",)
    )

    assert {
        "missing-run-budget",
        "missing-test-configuration",
        "missing-goal-category-mapping",
    } <= failure_codes(outcome)


def test_supplied_setting_mismatch_and_undeclared_setting_are_both_reported() -> None:
    req = request(supplied_settings={"parallelism": {"state": "value", "value": 9}, "x": 1})

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context(req), required_checks=("supplied-settings",)
    )

    assert {"supplied-setting-mismatch", "undeclared-supplied-setting"} <= failure_codes(outcome)


def test_solution_proof_switch_mismatch_reports_file_and_line() -> None:
    solution = inspection(
        proof_affecting_settings=(
            InspectedProofSetting(
                name="overflow-checks", value=False, location=location("proof.toml", 7)
            ),
        )
    )

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context(solution=solution), required_checks=("solution-proof-switches",)
    )

    failed = [
        reason
        for result in outcome.results
        for reason in result.reasons
        if reason.code == "solution-proof-switch-mismatch"
    ]
    assert failed[0].location == location("proof.toml", 7)


def test_proposed_configuration_value_is_refused_for_study_run() -> None:
    configuration = run_configuration()
    certificate = configuration.proof_policies.certificate_mode.model_copy(
        update={"status": ApprovalStatus.PROPOSED}
    )
    configuration = configuration.model_copy(
        update={
            "proof_policies": configuration.proof_policies.model_copy(
                update={"certificate_mode": certificate}
            )
        }
    )

    outcome = PreStartEngine(registered_default_checks()).evaluate(
        context(configuration=configuration), required_checks=("configuration-approval",)
    )

    assert "proposed-configuration-value" in failure_codes(outcome)


def test_controlled_condition_reports_all_setting_violations() -> None:
    configuration = run_configuration()
    task = configuration.task_settings["task"]
    gnat, creusot, *others = task.entries
    bad_gnat_settings = gnat.settings.model_copy(
        update={
            "solvers": [],
            "per_goal_time_limit": ExplicitSetting(
                state="value",
                value={"duration": 2000, "measure": "cpu", "scope": "proof-goal"},
            ),
            "resource_limits": [],
        }
    )
    bad_gnat = gnat.model_copy(update={"settings": bad_gnat_settings, "strategy_alignment": None})
    changed_task = task.model_copy(update={"entries": (bad_gnat, creusot, *others)})
    configuration = configuration.model_copy(update={"task_settings": {"task": changed_task}})

    codes = {item.code for item in controlled_condition_failures(configuration, "task")}

    assert {
        "empty-controlled-solver-list",
        "unequal-controlled-solver-lists",
        "unequal-controlled-time-limits",
        "unequal-controlled-resource-limit",
        "missing-strategy-alignment",
    } <= codes


def test_out_of_box_condition_reports_default_source_solver_and_value_violations() -> None:
    configuration = run_configuration()
    defaults = configuration.out_of_box_defaults[Tool.CREUSOT]
    bad_defaults = defaults.model_copy(
        update={
            "component_sources": {},
            "bundled_solvers": [],
        }
    )
    task = configuration.task_settings["task"]
    entries = list(task.entries)
    index = next(
        i
        for i, entry in enumerate(entries)
        if entry.tool == Tool.CREUSOT
        and entry.condition == ExperimentalCondition.OUT_OF_THE_BOX
    )
    entries[index] = entries[index].model_copy(
        update={"settings": entries[index].settings.model_copy(update={"solvers": ["cvc5"]})}
    )
    configuration = configuration.model_copy(
        update={
            "out_of_box_defaults": {
                **configuration.out_of_box_defaults,
                Tool.CREUSOT: bad_defaults,
            },
            "task_settings": {"task": task.model_copy(update={"entries": entries})},
        }
    )

    codes = {
        item.code
        for item in out_of_box_condition_failures(configuration, "task", Tool.CREUSOT)
    }

    assert {
        "out-of-box-default-mismatch",
        "missing-out-of-box-default-source",
        "missing-bundled-solver-declaration",
    } <= codes


def test_build_policy_reports_every_rust_violation_with_locations() -> None:
    bad = inspection(
        build_scripts=(location("build.rs", 1),),
        dependencies=(
            InspectedDependency(
                name="evil-macro",
                version="1",
                location=location("Cargo.toml", 8),
                inside_source_snapshot=False,
                procedural_macro=True,
                vendored_content_hash=digest("bad-vendor"),
            ),
        ),
        lockfile=InspectedLockfile(
            location=location("Cargo.lock", 1),
            content_hash=digest("actual"),
            expected_content_hash=digest("expected"),
            matches_vendored_snapshot=False,
        ),
    )

    failures = build_policy_failures(context(solution=bad))
    codes = {failure.code for failure in failures}

    assert {
        "build-script-forbidden",
        "procedural-macro-not-allowlisted",
        "dependency-outside-snapshot",
        "dependency-not-allowlisted",
        "vendored-crate-not-declared",
        "cargo-lock-hash-mismatch",
        "cargo-lock-vendor-mismatch",
    } <= codes
    assert all(failure.location is not None for failure in failures)


def test_build_policy_reports_ada_external_command_and_unpinned_import() -> None:
    req = request(tool=Tool.GNATPROVE)
    bad = inspection(
        lockfile=None,
        ada_external_commands=(location("project.gpr", 4),),
        ada_imports=(
            InspectedAdaImport(
                project="unpinned.gpr", location=location("project.gpr", 2), pinned=False
            ),
        ),
    )

    codes = {failure.code for failure in build_policy_failures(context(req, solution=bad))}

    assert {
        "ada-external-command-forbidden",
        "ada-import-unpinned",
        "ada-import-not-allowlisted",
    } <= codes


def test_kind_specific_missing_references_are_refused_together() -> None:
    mutation = request(run_kind=RunKind.MUTATION)
    reproduction = request(run_kind=RunKind.REPRODUCTION)
    post_change = request(run_kind=RunKind.POST_CHANGE_VERIFICATION)
    engine = PreStartEngine(registered_default_checks())

    mutation_codes = failure_codes(
        engine.evaluate(context(mutation), required_checks=("request-shape",))
    )
    reproduction_codes = failure_codes(
        engine.evaluate(context(reproduction), required_checks=("request-shape",))
    )
    post_change_codes = failure_codes(
        engine.evaluate(context(post_change), required_checks=("request-shape",))
    )

    assert {"missing-base-run", "missing-mutation"} <= mutation_codes
    assert "missing-reproduction-record" in reproduction_codes
    assert "missing-change-request" in post_change_codes


def test_controlled_condition_rejects_solver_outside_shared_set_and_missing_tool_entry() -> None:
    configuration = run_configuration()
    task = configuration.task_settings["task"]
    entries = [
        entry
        for entry in task.entries
        if not (
            entry.tool == Tool.GNATPROVE
            and entry.condition == ExperimentalCondition.CONTROLLED
        )
    ]
    missing = configuration.model_copy(
        update={"task_settings": {"task": task.model_copy(update={"entries": entries})}}
    )
    missing_codes = {item.code for item in controlled_condition_failures(missing, "task")}

    changed = list(task.entries)
    index = next(
        i
        for i, entry in enumerate(changed)
        if entry.tool == Tool.CREUSOT
        and entry.condition == ExperimentalCondition.CONTROLLED
    )
    changed[index] = changed[index].model_copy(
        update={"settings": changed[index].settings.model_copy(update={"solvers": ["cvc5"]})}
    )
    outside = configuration.model_copy(
        update={"task_settings": {"task": task.model_copy(update={"entries": changed})}}
    )
    outside_codes = {item.code for item in controlled_condition_failures(outside, "task")}

    assert "missing-controlled-tool-entry" in missing_codes
    assert "solver-outside-shared-set" in outside_codes


def test_build_policy_refuses_missing_lockfile_and_missing_expected_lock_hash() -> None:
    no_lock = build_policy_failures(context(solution=inspection(lockfile=None)))
    no_hash = build_policy_failures(
        context(
            solution=inspection(
                lockfile=InspectedLockfile(
                    location=location("Cargo.lock"),
                    content_hash=digest("lock"),
                    expected_content_hash=None,
                    matches_vendored_snapshot=True,
                )
            )
        )
    )

    assert {failure.code for failure in no_lock} == {"missing-cargo-lock"}
    assert "missing-cargo-lock-hash" in {failure.code for failure in no_hash}
