from __future__ import annotations

from uuid import uuid4

from scbench.core import Hash, MutationKind, content_hash
from scbench.corpus.models import ConfigurationVersionReference
from scbench.run.models import (
    ExecutionPlan,
    ExecutionStage,
    MountPlan,
    MutationReference,
    RunKind,
    RunRecordReference,
)
from scbench.run.settings import resolve_assigned_settings
from tests.run_helpers import configuration_hash, request, run_configuration


def href(seed: str) -> Hash:
    return Hash.from_hex(content_hash("run-model-test-v1", seed.encode()))


def test_execution_plan_hash_covers_platform_manifest_stages_mounts_cpuset_and_tracer() -> None:
    values = {
        "request_id": uuid4(),
        "worker_execution_id": uuid4(),
        "assigned_worker_identity": "spiffe://scbench/worker/test",
        "configuration": ConfigurationVersionReference(
            version="study-1", content_hash=configuration_hash()
        ),
        "platform": "linux/amd64",
        "image_manifest_digest": href("manifest"),
        "stages": (
            ExecutionStage(
                stage_id="translate",
                argv=("tool", "--translate"),
                mounts=(MountPlan(source="source", target="/src", read_only=True),),
            ),
        ),
        "cpuset": frozenset({2, 3}),
        "tracer": "exec-observer",
    }

    first = ExecutionPlan.create(**values)
    second = ExecutionPlan.create(**values)
    changed = ExecutionPlan.create(**(values | {"tracer": "other-observer"}))

    assert first.plan_hash == second.plan_hash
    assert first.plan_hash != changed.plan_hash


def test_normal_settings_include_pinned_undeclared_switch_defaults_and_sources() -> None:
    result = resolve_assigned_settings(request(), run_configuration())

    assert result.errors == ()
    assert result.settings is not None
    assert result.settings.prover_settings.proof_affecting_switch_values == {
        "overflow-checks": True
    }
    source = result.settings.value_sources[
        "prover_settings.proof_affecting_switch_values.overflow-checks"
    ]
    assert source.kind.value == "pinned-default"
    assert result.settings.controlled_strategy_mode is None
    assert result.settings.controlled_strategy_fixture_hash is None
    assert result.settings.verify_hash()


def test_missing_settings_entry_is_diagnosed() -> None:
    configuration = run_configuration().model_copy(update={"task_settings": {}})

    result = resolve_assigned_settings(request(), configuration)

    assert result.settings is None
    assert {error.code for error in result.errors} == {"missing-settings-entry"}


def test_reproduction_uses_corrected_original_values_not_current_defaults() -> None:
    configuration = run_configuration()
    original = resolve_assigned_settings(request(), configuration).settings
    assert original is not None
    changed_policies = configuration.proof_policies.model_copy(
        update={
            "affecting_switches": {
                **configuration.proof_policies.affecting_switches,
                # Existing original value must remain authoritative.
            }
        }
    )
    changed = configuration.model_copy(update={"proof_policies": changed_policies})
    reproduction = request(
        run_kind=RunKind.REPRODUCTION,
        reproduction=RunRecordReference(record_id=uuid4(), content_hash=href("original")),
    )

    result = resolve_assigned_settings(
        reproduction, changed, corrected_original_run=original
    )

    assert result.errors == ()
    assert result.settings is not None
    assert result.settings.prover_settings == original.prover_settings
    assert result.settings.proof_certificate_mode == original.proof_certificate_mode
    assert {source.kind.value for source in result.settings.value_sources.values()} == {
        "corrected-original-run"
    }


def test_source_mutation_cannot_change_settings_and_seed_mutation_changes_only_switch() -> None:
    configuration = run_configuration()
    base = resolve_assigned_settings(request(), configuration).settings
    assert base is not None
    base_ref = RunRecordReference(record_id=uuid4(), content_hash=href("base"))
    forbidden = request(
        run_kind=RunKind.MUTATION,
        base_run=base_ref,
        mutation=MutationReference(
            mutation_id="m1",
            kind=MutationKind.SOURCE_IDENTIFIER_RENAMING.value,
            settings_changes={"proof_affecting_switch_values.seed": 4},
        ),
    )
    seed = forbidden.model_copy(
        update={
            "mutation": MutationReference(
                mutation_id="m2",
                kind=MutationKind.SOLVER_SEED_CHANGE.value,
                settings_changes={"proof_affecting_switch_values.seed": 4},
            )
        }
    )

    denied = resolve_assigned_settings(forbidden, configuration, base_run=base)
    allowed = resolve_assigned_settings(seed, configuration, base_run=base)

    assert {error.code for error in denied.errors} == {"mutation-settings-overreach"}
    assert allowed.settings is not None
    assert allowed.settings.prover_settings.proof_affecting_switch_values["seed"] == 4
    assert allowed.settings.prover_settings.solvers == base.prover_settings.solvers
