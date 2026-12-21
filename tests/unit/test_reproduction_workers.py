from __future__ import annotations

from dataclasses import dataclass

from scbench.core import Unavailable, WorkerComparability
from scbench.reproduce import (
    ReproductionPlan,
    ReproductionWorkerCandidate,
    ReproductionWorkerSelector,
    derive_worker_requirements,
)
from scbench.run import RunKind
from tests.gate_helpers import digest, gate_run, gate_task
from tests.run_helpers import run_configuration


def reproduction_plan_and_record():
    task = gate_task()
    record = gate_run(task)
    configuration = run_configuration()
    image = configuration.tools[record.tool].images[0]
    request = record.request.model_copy(update={"run_kind": RunKind.REPRODUCTION})
    adapter_id = configuration.tools[record.tool].adapter_id
    adapter = configuration.adapters[adapter_id]
    plan = ReproductionPlan.create(
        original_run_record_id=record.execution_id,
        applied_correction_ids=(),
        request=request,
        task=task,
        configuration=configuration,
        configuration_lock_hash=digest("configuration-lock"),
        source_snapshot=(),
        image_manifest_digest=image.manifest_digest,
        image_index_digest=image.index_digest,
        solver_drivers=(),
        assigned_settings=record.assigned_settings,
        adapter_id=adapter_id,
        adapter_version=adapter.adapter_version,
        adapter_package_hash=adapter.package_hash,
        cold_run=True,
        expected_pre_start_values={"record-driven": True},
    )
    worker = record.worker.model_copy(update={
        "authenticated_identity": Unavailable.with_value("worker-original"),
        "architecture": Unavailable.with_value(
            "x86_64" if image.platform.endswith("amd64") else "arm64"
        ),
        "hardware_class_id": "class-a",
        "virtualization_mode": "none",
        "emulation_mode": "none",
        "comparability": WorkerComparability.NATIVE_LINUX_COMPARABLE,
        "undetermined_comparability_facts": (),
    })
    return plan, record.model_copy(update={"worker": worker})


def candidate(identity: str, requirements, *, compatible: bool = True):
    capabilities = requirements.capabilities
    if not compatible:
        capabilities = frozenset(set(capabilities) - {sorted(capabilities)[0]})
    return ReproductionWorkerCandidate(
        worker_identity=identity,
        endpoint_id=f"endpoint:{identity}",
        authenticated_identity=identity,
        authorized=True,
        architecture=requirements.linux_architecture,
        image_platforms=frozenset({requirements.image_platform}),
        image_manifest_digests=frozenset({requirements.image_manifest_digest.hex}),
        solver_closures={
            item.solver: (item.executable_hash.hex, item.runtime_closure_hash.hex)
            for item in requirements.solver_closures
        },
        resource_controls=requirements.resource_controls,
        protocol_versions=frozenset({requirements.protocol_version}),
        capabilities=capabilities,
        hardware_class_id="class-a",
        virtualization_mode="none",
        emulation_mode="none",
        comparability=WorkerComparability.NATIVE_LINUX_COMPARABLE,
    )


def test_selector_evaluates_every_worker_and_uses_deterministic_tie_break() -> None:
    plan, original = reproduction_plan_and_record()
    requirements = derive_worker_requirements(plan, original)
    workers = (
        candidate("worker-z", requirements),
        candidate("worker-incompatible", requirements, compatible=False),
        candidate("worker-a", requirements),
    )

    selected = ReproductionWorkerSelector().select(plan, original, workers)

    assert selected.selected_worker is not None
    assert selected.selected_worker.worker_identity == "worker-a"
    assert [item.worker_identity for item in selected.evaluations] == [
        "worker-a", "worker-incompatible", "worker-z"
    ]
    assert selected.requirements.assigned_settings_hash == plan.assigned_settings.settings_hash
    assert selected.requirements.tool == original.tool.value
    assert selected.requirements.condition == original.experimental_condition.value
    assert selected.requirements.property_level == original.property_level.value
    assert selected.requirements.solver_sweep == original.is_solver_sweep
    assert selected.worker_differences
    assert not selected.timing_comparable
    assert "worker-identity" in selected.timing_not_comparable_reasons


@dataclass
class FakeProvisioner:
    provisioned: ReproductionWorkerCandidate
    claimed: int = 0
    cleaned: int = 0

    def provision(self, requirements, *, operation_id):
        return self.provisioned

    def claim(self, candidate, *, operation_id):
        self.claimed += 1

    def cleanup_if_unclaimed(self, candidate, *, operation_id):
        self.cleaned += 1
        return True


def test_refusal_is_complete_and_failed_provision_is_cleaned_if_unclaimed() -> None:
    plan, original = reproduction_plan_and_record()
    requirements = derive_worker_requirements(plan, original)
    existing = candidate("worker-existing", requirements, compatible=False)
    provisioned = candidate("worker-provisioned", requirements, compatible=False).model_copy(
        update={"provisioned_local": True}
    )
    provider = FakeProvisioner(provisioned)

    refusal = ReproductionWorkerSelector().select(
        plan,
        original,
        (existing,),
        provisioner=provider,
        operation_id="selection-1",
    )

    assert refusal.refused and refusal.no_process_started
    assert {item.worker_identity for item in refusal.evaluations} == {
        "worker-existing", "worker-provisioned"
    }
    assert all(item.missing_capabilities for item in refusal.evaluations)
    assert provider.claimed == 0
    assert provider.cleaned == 1
