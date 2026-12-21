"""Projection of secret-free worker observations into immutable record models."""

from __future__ import annotations

from scbench.core import Unavailable
from scbench.run.models import EnvironmentRecord, WorkerExecutionId, WorkerRecord
from scbench.worker.comparability import ComparabilityResult, WorkerObservation
from scbench.worker.local_preflight import LocalWorkerPreflightDecision


def worker_record_from_observation(
    observation: WorkerObservation,
    classification: ComparabilityResult,
    *,
    worker_execution_id: WorkerExecutionId | None = None,
    assigned_identity: str | None = None,
    preflight: LocalWorkerPreflightDecision | None = None,
) -> WorkerRecord:
    """Copy observations, never credentials or mutable provider internals."""

    return WorkerRecord(
        worker_execution_id=worker_execution_id,
        authenticated_identity=Unavailable.with_value(observation.worker_identity),
        assigned_identity=(
            Unavailable.with_value(assigned_identity)
            if assigned_identity is not None
            else Unavailable[str].unavailable("not-recorded")
        ),
        architecture=(
            Unavailable.with_value(observation.architecture)
            if observation.architecture is not None
            else Unavailable[str].unavailable("undetermined")
        ),
        hardware_class_id=classification.hardware_class_id or observation.hardware_class_id,
        provider_name=observation.provider_name,
        provider_version=observation.provider_version,
        virtualization_mode=observation.virtualization_mode,
        emulation_mode=observation.emulation_mode,
        native_architecture=observation.native_architecture,
        image_architecture=observation.image_architecture,
        comparability=classification.value,
        undetermined_comparability_facts=classification.undetermined_facts,
        preflight_results=(
            tuple(item.model_dump(mode="json") for item in preflight.results)
            if preflight is not None
            else ()
        ),
    )


def environment_with_worker_observation(
    environment: EnvironmentRecord,
    observation: WorkerObservation,
    classification: ComparabilityResult,
) -> EnvironmentRecord:
    """Return a new EnvironmentRecord; the original evidence is unchanged."""

    local = observation.controller_host is not None
    return environment.model_copy(
        update={
            "controller_macos_release": (
                Unavailable.with_value(observation.controller_host.macos_release)
                if local
                else Unavailable[str].not_applicable("non-local-worker")
            ),
            "controller_architecture": (
                Unavailable.with_value(observation.controller_host.architecture)
                if local
                else Unavailable[str].not_applicable("non-local-worker")
            ),
            "authenticated_worker_identity": Unavailable.with_value(
                observation.worker_identity
            ),
            "worker_linux_kernel": (
                Unavailable.with_value(observation.linux_kernel)
                if observation.linux_kernel is not None
                else Unavailable[str].unavailable("undetermined")
            ),
            "worker_architecture": (
                Unavailable.with_value(observation.architecture)
                if observation.architecture is not None
                else Unavailable[str].unavailable("undetermined")
            ),
            "provider_name": (
                Unavailable.with_value(observation.provider_name)
                if observation.provider_name is not None
                else Unavailable[str].not_applicable("remote-worker")
            ),
            "provider_version": (
                Unavailable.with_value(observation.provider_version)
                if observation.provider_version is not None
                else Unavailable[str].not_applicable("remote-worker")
            ),
            "virtualization_mode": (
                Unavailable.with_value(observation.virtualization_mode)
                if observation.virtualization_mode is not None
                else Unavailable[str].unavailable("undetermined")
            ),
            "emulation_mode": (
                Unavailable.with_value(observation.emulation_mode)
                if observation.emulation_mode is not None
                else Unavailable[str].unavailable("undetermined")
            ),
            "allocated_cpu_count": (
                Unavailable.with_value(observation.allocated_cpu_count)
                if observation.allocated_cpu_count is not None
                else Unavailable[int].unavailable("undetermined")
            ),
            "allocated_memory_bytes": (
                Unavailable.with_value(observation.allocated_memory_bytes)
                if observation.allocated_memory_bytes is not None
                else Unavailable[int].unavailable("undetermined")
            ),
            "shared_filesystem_mode": (
                Unavailable.with_value(observation.shared_filesystem_mode)
                if observation.shared_filesystem_mode is not None
                else Unavailable[str].not_applicable("remote-worker")
            ),
            "supported_image_platforms": tuple(sorted(observation.supported_image_platforms)),
            "worker_comparability": classification.value,
            "undetermined_comparability_facts": classification.undetermined_facts,
        }
    )
