"""Deterministic, record-driven Execution Worker selection for macOS reproduction."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import Field

from scbench.core import Hash, StrictModel, WorkerComparability
from scbench.reproduce.planner import ReproductionPlan
from scbench.run.models import HostAttributeDifference, RunRecord
from scbench.worker.comparability import WorkerTimingIdentity, timing_pairing
from scbench.worker.models import WORKER_PROTOCOL_VERSION
from scbench.worker.provider import LocalWorkerProvider


_REQUIRED_SCIENTIFIC_CAPABILITIES = frozenset({
    "scientific-process-launch",
    "solver-identity-observation",
    "proof-cache-observation",
    "hardware-observation",
    "resource-limit-observation",
    "gate-observation",
})


def _architecture_from_platform(platform: str) -> str:
    try:
        operating_system, architecture, *_ = platform.split("/")
    except ValueError as error:
        raise ValueError(f"invalid recorded image platform {platform!r}") from error
    if operating_system != "linux":
        raise ValueError("reproduction image platform must be Linux")
    return {"amd64": "x86_64", "arm64": "arm64"}.get(architecture, architecture)


class SolverClosureRequirement(StrictModel):
    solver: str = Field(min_length=1)
    executable_hash: Hash
    runtime_closure_hash: Hash


class ReproductionWorkerRequirements(StrictModel):
    linux_architecture: str = Field(min_length=1)
    image_platform: str = Field(min_length=1)
    image_manifest_digest: Hash
    solver_closures: tuple[SolverClosureRequirement, ...]
    resource_controls: frozenset[str]
    protocol_version: str = Field(min_length=1)
    capabilities: frozenset[str]
    assigned_settings_hash: Hash
    tool: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    task_version: str = Field(min_length=1)
    condition: str = Field(min_length=1)
    property_level: str = Field(min_length=1)
    solver_sweep: bool


class ReproductionWorkerCandidate(StrictModel):
    worker_identity: str = Field(min_length=1)
    endpoint_id: str = Field(min_length=1)
    authenticated_identity: str | None = None
    authorized: bool
    available: bool = True
    operating_system: str = "Linux"
    architecture: str = Field(min_length=1)
    image_platforms: frozenset[str] = Field(default_factory=frozenset)
    image_manifest_digests: frozenset[str] = Field(default_factory=frozenset)
    solver_closures: Mapping[str, tuple[str, str]] = Field(default_factory=dict)
    resource_controls: frozenset[str] = Field(default_factory=frozenset)
    protocol_versions: frozenset[str] = Field(default_factory=frozenset)
    capabilities: frozenset[str] = Field(default_factory=frozenset)
    hardware_class_id: str | None = None
    virtualization_mode: str | None = None
    emulation_mode: str | None = None
    comparability: WorkerComparability = WorkerComparability.UNKNOWN
    provisioned_local: bool = False


class WorkerCapabilityEvaluation(StrictModel):
    worker_identity: str = Field(min_length=1)
    endpoint_id: str = Field(min_length=1)
    compatible: bool
    missing_capabilities: tuple[str, ...] = ()


class ReproductionWorkerSelection(StrictModel):
    requirements: ReproductionWorkerRequirements
    selected_worker: ReproductionWorkerCandidate | None = None
    evaluations: tuple[WorkerCapabilityEvaluation, ...]
    worker_differences: tuple[HostAttributeDifference, ...] = ()
    timing_comparable: bool = False
    timing_not_comparable_reasons: tuple[str, ...] = ()
    no_process_started: bool

    @property
    def refused(self) -> bool:
        return self.selected_worker is None


class ReproductionLocalProvisioner(Protocol):
    def provision(
        self, requirements: ReproductionWorkerRequirements, *, operation_id: str
    ) -> ReproductionWorkerCandidate: ...
    def claim(self, candidate: ReproductionWorkerCandidate, *, operation_id: str) -> None: ...
    def cleanup_if_unclaimed(
        self, candidate: ReproductionWorkerCandidate, *, operation_id: str
    ) -> bool: ...


@dataclass(slots=True)
class LocalProviderProvisioner:
    """Small adapter for an approved ``LocalWorkerProvider`` lifecycle."""

    provider: LocalWorkerProvider
    candidate_factory: Callable[[object, object, ReproductionWorkerRequirements], ReproductionWorkerCandidate]
    machine_name_prefix: str = "scbench-reproduction"
    cpus: int = 2
    memory_bytes: int = 4 * 1024 * 1024 * 1024

    def provision(
        self, requirements: ReproductionWorkerRequirements, *, operation_id: str
    ) -> ReproductionWorkerCandidate:
        machine_name = f"{self.machine_name_prefix}-{operation_id[:12]}"
        self.provider.create(
            machine_name,
            operation_id=operation_id,
            cpus=self.cpus,
            memory_bytes=self.memory_bytes,
        )
        inspection = self.provider.start(machine_name)
        connection = self.provider.connect(
            machine_name, worker_identity=f"local:{machine_name}"
        )
        candidate = self.candidate_factory(inspection, connection, requirements)
        return candidate.model_copy(update={"provisioned_local": True})

    def claim(self, candidate: ReproductionWorkerCandidate, *, operation_id: str) -> None:
        machine_name = candidate.endpoint_id.removeprefix("podman-machine:")
        self.provider.claim(machine_name, operation_id=operation_id)

    def cleanup_if_unclaimed(
        self, candidate: ReproductionWorkerCandidate, *, operation_id: str
    ) -> bool:
        machine_name = candidate.endpoint_id.removeprefix("podman-machine:")
        return self.provider.delete_if_unclaimed(machine_name, operation_id=operation_id)


def derive_worker_requirements(
    plan: ReproductionPlan,
    corrected_original: RunRecord,
) -> ReproductionWorkerRequirements:
    """Derive every scientific and capability value from the corrected record."""

    tool_pin = plan.configuration.tools[corrected_original.tool]
    image_matches = tuple(
        image
        for image in tool_pin.images
        if image.manifest_digest == plan.image_manifest_digest
    )
    if len(image_matches) != 1:
        raise ValueError("recorded image digest does not identify one recorded platform")
    image = image_matches[0]
    settings = plan.assigned_settings.prover_settings
    controls = {"run-wall-clock-budget", "process-cgroup-isolation"}
    controls.update(
        f"solver-resource:{item.solver}:{item.units}" for item in settings.resource_limits
    )
    closures = tuple(
        SolverClosureRequirement(
            solver=name,
            executable_hash=identity.executable_hash,
            runtime_closure_hash=identity.runtime_closure_hash,
        )
        for name, identity in sorted(plan.assigned_settings.solver_identities.items())
    )
    return ReproductionWorkerRequirements(
        linux_architecture=_architecture_from_platform(image.platform),
        image_platform=image.platform,
        image_manifest_digest=image.manifest_digest,
        solver_closures=closures,
        resource_controls=frozenset(controls),
        protocol_version=WORKER_PROTOCOL_VERSION,
        capabilities=_REQUIRED_SCIENTIFIC_CAPABILITIES,
        assigned_settings_hash=plan.assigned_settings.settings_hash,
        tool=corrected_original.tool.value,
        task_id=corrected_original.task_version.task_id,
        task_version=corrected_original.task_version.version,
        condition=corrected_original.experimental_condition.value,
        property_level=corrected_original.property_level.value,
        solver_sweep=corrected_original.is_solver_sweep,
    )


def evaluate_worker(
    worker: ReproductionWorkerCandidate,
    requirements: ReproductionWorkerRequirements,
) -> WorkerCapabilityEvaluation:
    missing: list[str] = []
    if not worker.available:
        missing.append("worker:available")
    if not worker.authorized:
        missing.append("worker:authorized")
    if worker.authenticated_identity != worker.worker_identity:
        missing.append("worker:authenticated-identity")
    if worker.operating_system != "Linux":
        missing.append("operating-system:Linux")
    if worker.architecture != requirements.linux_architecture:
        missing.append(f"architecture:{requirements.linux_architecture}")
    if requirements.image_platform not in worker.image_platforms:
        missing.append(f"image-platform:{requirements.image_platform}")
    if requirements.image_manifest_digest.hex not in worker.image_manifest_digests:
        missing.append(f"image-digest:{requirements.image_manifest_digest.hex}")
    for closure in requirements.solver_closures:
        expected = (closure.executable_hash.hex, closure.runtime_closure_hash.hex)
        if worker.solver_closures.get(closure.solver) != expected:
            missing.append(
                f"solver-closure:{closure.solver}:{closure.executable_hash.hex}:"
                f"{closure.runtime_closure_hash.hex}"
            )
    missing.extend(
        f"resource-control:{item}"
        for item in sorted(requirements.resource_controls - worker.resource_controls)
    )
    if requirements.protocol_version not in worker.protocol_versions:
        missing.append(f"protocol:{requirements.protocol_version}")
    missing.extend(
        f"capability:{item}"
        for item in sorted(requirements.capabilities - worker.capabilities)
    )
    return WorkerCapabilityEvaluation(
        worker_identity=worker.worker_identity,
        endpoint_id=worker.endpoint_id,
        compatible=not missing,
        missing_capabilities=tuple(sorted(missing)),
    )


def _plain(value: object) -> object:
    return getattr(value, "value", None) if getattr(value, "state", None) == "value" else None


def _differences(
    original: RunRecord, selected: ReproductionWorkerCandidate
) -> tuple[HostAttributeDifference, ...]:
    old = original.worker
    values = {
        "worker_identity": (_plain(old.authenticated_identity), selected.worker_identity),
        "hardware_class": (old.hardware_class_id, selected.hardware_class_id),
        "architecture": (_plain(old.architecture), selected.architecture),
        "virtualization_mode": (old.virtualization_mode, selected.virtualization_mode),
        "emulation_mode": (old.emulation_mode, selected.emulation_mode),
        "worker_comparability": (old.comparability.value, selected.comparability.value),
    }
    return tuple(
        HostAttributeDifference(attribute=name, recorded=left, measured=right)
        for name, (left, right) in values.items()
        if left != right
    )


class ReproductionWorkerSelector:
    """Evaluate all workers and select one by a stable, location-neutral order."""

    def select(
        self,
        plan: ReproductionPlan,
        corrected_original: RunRecord,
        workers: Sequence[ReproductionWorkerCandidate],
        *,
        provisioner: ReproductionLocalProvisioner | None = None,
        operation_id: str | None = None,
        equivalent_worker_groups: Sequence[frozenset[str]] = (),
    ) -> ReproductionWorkerSelection:
        requirements = derive_worker_requirements(plan, corrected_original)
        candidates = list(workers)
        evaluations = [evaluate_worker(item, requirements) for item in candidates]
        provisioned: ReproductionWorkerCandidate | None = None
        operation = operation_id or str(uuid4())
        if not any(item.compatible for item in evaluations) and provisioner is not None:
            try:
                provisioned = provisioner.provision(requirements, operation_id=operation)
                candidates.append(provisioned)
                evaluations.append(evaluate_worker(provisioned, requirements))
            except Exception as error:
                evaluations.append(WorkerCapabilityEvaluation(
                    worker_identity="provisioned-local-worker",
                    endpoint_id="local-provider",
                    compatible=False,
                    missing_capabilities=(f"provisioning:{type(error).__name__}:{error}",),
                ))
        compatible = [
            worker
            for worker, evaluation in zip(candidates, evaluations, strict=False)
            if evaluation.compatible
        ]
        compatible.sort(
            key=lambda item: (item.provisioned_local, item.worker_identity, item.endpoint_id)
        )
        if not compatible:
            if provisioned is not None:
                provisioner.cleanup_if_unclaimed(provisioned, operation_id=operation)
            return ReproductionWorkerSelection(
                requirements=requirements,
                evaluations=tuple(sorted(
                    evaluations, key=lambda item: (item.worker_identity, item.endpoint_id)
                )),
                no_process_started=True,
            )
        selected = compatible[0]
        if selected.provisioned_local and provisioner is not None:
            provisioner.claim(selected, operation_id=operation)
        original_identity = str(_plain(corrected_original.worker.authenticated_identity) or "unknown")
        original_architecture = str(_plain(corrected_original.worker.architecture) or "unknown")
        pairing = timing_pairing(
            WorkerTimingIdentity(
                worker_identity=original_identity,
                hardware_class_id=corrected_original.worker.hardware_class_id,
                architecture=original_architecture,
                comparability=corrected_original.worker.comparability,
            ),
            WorkerTimingIdentity(
                worker_identity=selected.worker_identity,
                hardware_class_id=selected.hardware_class_id,
                architecture=selected.architecture,
                comparability=selected.comparability,
            ),
            equivalent_worker_groups=equivalent_worker_groups,
        )
        return ReproductionWorkerSelection(
            requirements=requirements,
            selected_worker=selected,
            evaluations=tuple(sorted(
                evaluations, key=lambda item: (item.worker_identity, item.endpoint_id)
            )),
            worker_differences=_differences(corrected_original, selected),
            timing_comparable=pairing.comparable,
            timing_not_comparable_reasons=pairing.differences,
            no_process_started=False,
        )
