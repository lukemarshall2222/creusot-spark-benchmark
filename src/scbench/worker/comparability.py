"""Worker timing comparability classification and pairing projections."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Literal

from pydantic import Field

from scbench.config.models import (
    Approvable,
    ApprovalStatus,
    HardwareClass,
    TimingHardwareClassApproval,
)
from scbench.core import StrictModel, WorkerComparability


class WorkerHardwareObservation(StrictModel):
    """Observed Hardware_Class dimensions; ``None`` means undetermined."""

    cpu_architecture: str | None = None
    cpu_model: str | None = None
    physical_cores: int | None = Field(default=None, ge=1)
    logical_cores: int | None = Field(default=None, ge=1)
    memory_bytes: int | None = Field(default=None, ge=1)
    kernel: str | None = None
    oci_runtime: str | None = None
    machine_type: Literal["bare-metal", "virtual-machine"] | None = None
    frequency_governor: str | None = None
    turbo_boost: Literal["enabled", "disabled"] | None = None
    smt: Literal["enabled", "disabled"] | None = None
    cpuset: frozenset[int] | None = None


class ControllerHostObservation(StrictModel):
    macos_release: str = Field(min_length=1)
    architecture: Literal["arm64", "x86_64"]


class WorkerObservation(StrictModel):
    """Secret-free Controller/provider/guest observations for one worker."""

    worker_identity: str = Field(min_length=1)
    controller_host: ControllerHostObservation | None = None
    provider_name: str | None = None
    provider_version: str | None = None
    linux_kernel: str | None = None
    architecture: str | None = None
    virtualization_mode: str | None = None
    emulation_mode: str | None = None
    allocated_cpu_count: int | None = Field(default=None, ge=1)
    allocated_memory_bytes: int | None = Field(default=None, ge=1)
    shared_filesystem_mode: str | None = None
    supported_image_platforms: frozenset[str] = Field(default_factory=frozenset)
    native_architecture: str | None = None
    image_architecture: str | None = None
    hardware_class_id: str | None = None
    hardware: WorkerHardwareObservation = Field(default_factory=WorkerHardwareObservation)
    timing_constraints_satisfied: bool | None = None


class ComparabilityResult(StrictModel):
    value: WorkerComparability
    hardware_class_id: str | None = None
    undetermined_facts: tuple[str, ...] = ()
    mismatched_facts: tuple[str, ...] = ()


class WorkerTimingIdentity(StrictModel):
    worker_identity: str = Field(min_length=1)
    hardware_class_id: str | None = None
    architecture: str = Field(min_length=1)
    comparability: WorkerComparability


class WorkerTimingPairing(StrictModel):
    comparable: bool
    differences: tuple[str, ...] = ()


_HARDWARE_FIELDS = tuple(HardwareClass.model_fields)


def _mode_absent(value: str | None) -> bool:
    return value is not None and value.strip().lower() in {"none", "native", "absent", "disabled"}


def _mode_present(value: str | None) -> bool:
    return value is not None and not _mode_absent(value)


def _match_hardware(
    observation: WorkerObservation,
    expected: HardwareClass,
) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
    actual = observation.hardware.model_dump(mode="python")
    # Architecture and kernel are also first-class worker observations. Prefer
    # the Hardware_Class probe, but accept the identical worker-level fact.
    reported_cpu_architecture = actual["cpu_architecture"]
    if observation.architecture is not None:
        actual["cpu_architecture"] = observation.architecture
    if actual["kernel"] is None:
        actual["kernel"] = observation.linux_kernel
    expected_values = expected.model_dump(mode="python")
    undetermined = tuple(
        f"hardware.{name}"
        for name in _HARDWARE_FIELDS
        if actual.get(name) is None and expected_values[name] is not None
    )
    mismatched = tuple(
        f"hardware.{name}"
        for name in _HARDWARE_FIELDS
        if actual.get(name) is not None and actual.get(name) != expected_values[name]
    )
    if (
        reported_cpu_architecture is not None
        and observation.architecture is not None
        and reported_cpu_architecture != observation.architecture
    ):
        mismatched = (*mismatched, "hardware.reported_cpu_architecture")
    return not undetermined and not mismatched, undetermined, mismatched


def _candidate_classes(
    hardware_classes: Mapping[str, HardwareClass],
    class_ids: Collection[str],
) -> tuple[tuple[str, HardwareClass], ...]:
    return tuple(
        (class_id, hardware_classes[class_id])
        for class_id in class_ids
        if class_id in hardware_classes
    )


def classify_worker_comparability(
    observation: WorkerObservation,
    *,
    hardware_classes: Mapping[str, HardwareClass],
    approved_native_class_ids: Collection[str] = (),
    virtualized_approvals: Approvable[list[TimingHardwareClassApproval]] | None = None,
) -> ComparabilityResult:
    """Apply Requirement 52's exact precedence without optimistic inference."""

    if _mode_present(observation.emulation_mode):
        return ComparabilityResult(value=WorkerComparability.EMULATED_NOT_COMPARABLE)

    undetermined_modes: list[str] = []
    if observation.emulation_mode is None:
        undetermined_modes.append("emulation_mode")
    if observation.virtualization_mode is None:
        undetermined_modes.append("virtualization_mode")
    if observation.architecture is None:
        undetermined_modes.append("architecture")
    if undetermined_modes:
        unresolved = set(undetermined_modes)
        relevant_ids = set(approved_native_class_ids)
        if (
            virtualized_approvals is not None
            and virtualized_approvals.status == ApprovalStatus.APPROVED
        ):
            relevant_ids.update(item.hardware_class_id for item in virtualized_approvals.value)
        for _, hardware_class in _candidate_classes(hardware_classes, relevant_ids):
            _, missing, _ = _match_hardware(observation, hardware_class)
            unresolved.update(missing)
        return ComparabilityResult(
            value=WorkerComparability.UNKNOWN,
            undetermined_facts=tuple(sorted(unresolved)),
        )

    if _mode_present(observation.virtualization_mode):
        approved = ()
        if (
            virtualized_approvals is not None
            and virtualized_approvals.status == ApprovalStatus.APPROVED
        ):
            approved = _candidate_classes(
                hardware_classes,
                tuple(item.hardware_class_id for item in virtualized_approvals.value),
            )
        unresolved: set[str] = set()
        mismatched: set[str] = set()
        for class_id, hardware_class in approved:
            matches, missing, differences = _match_hardware(observation, hardware_class)
            if matches and observation.timing_constraints_satisfied is True:
                return ComparabilityResult(
                    value=WorkerComparability.APPROVED_VIRTUALIZED_COMPARABLE,
                    hardware_class_id=class_id,
                )
            unresolved.update(missing)
            mismatched.update(differences)
        if observation.timing_constraints_satisfied is None and approved:
            unresolved.add("timing_constraints_satisfied")
        elif observation.timing_constraints_satisfied is False and approved:
            mismatched.add("timing_constraints_satisfied")
        if unresolved:
            return ComparabilityResult(
                value=WorkerComparability.UNKNOWN,
                undetermined_facts=tuple(sorted(unresolved)),
                mismatched_facts=tuple(sorted(mismatched)),
            )
        return ComparabilityResult(
            value=WorkerComparability.VIRTUALIZED_NOT_COMPARABLE,
            mismatched_facts=tuple(sorted(mismatched)),
        )

    if not _mode_absent(observation.virtualization_mode) or not _mode_absent(
        observation.emulation_mode
    ):
        return ComparabilityResult(
            value=WorkerComparability.UNKNOWN,
            undetermined_facts=("virtualization_or_emulation_mode",),
        )

    unresolved: set[str] = set()
    mismatched: set[str] = set()
    for class_id, hardware_class in _candidate_classes(
        hardware_classes, approved_native_class_ids
    ):
        matches, missing, differences = _match_hardware(observation, hardware_class)
        if matches and observation.timing_constraints_satisfied is True:
            return ComparabilityResult(
                value=WorkerComparability.NATIVE_LINUX_COMPARABLE,
                hardware_class_id=class_id,
            )
        unresolved.update(missing)
        mismatched.update(differences)
    if observation.timing_constraints_satisfied is None and approved_native_class_ids:
        unresolved.add("timing_constraints_satisfied")
    elif observation.timing_constraints_satisfied is False and approved_native_class_ids:
        mismatched.add("timing_constraints_satisfied")
    if not approved_native_class_ids:
        unresolved.add("approved_native_hardware_class")
    return ComparabilityResult(
        value=WorkerComparability.UNKNOWN,
        undetermined_facts=tuple(sorted(unresolved)),
        mismatched_facts=tuple(sorted(mismatched)),
    )


def timing_pairing(
    left: WorkerTimingIdentity,
    right: WorkerTimingIdentity,
    *,
    equivalent_worker_groups: Collection[Collection[str]] = (),
) -> WorkerTimingPairing:
    """Require one timing partition and the same or approved-equivalent worker."""

    differences: list[str] = []
    if not left.comparability.timing_comparable or not right.comparability.timing_comparable:
        differences.append("worker-comparability-not-timing-comparable")
    if left.comparability != right.comparability:
        differences.append("worker-comparability")
    if left.architecture != right.architecture:
        differences.append("worker-architecture")
    if left.hardware_class_id != right.hardware_class_id:
        differences.append("hardware-class")
    same_worker = left.worker_identity == right.worker_identity
    equivalent = any(
        {left.worker_identity, right.worker_identity} <= set(group)
        for group in equivalent_worker_groups
    )
    if not same_worker and not equivalent:
        differences.append("worker-identity")
    return WorkerTimingPairing(
        comparable=not differences,
        differences=tuple(dict.fromkeys(differences)),
    )
