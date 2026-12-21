"""Controller host bootstrap diagnostics with complete structured findings."""

from __future__ import annotations

import platform
import re
import subprocess
from enum import StrEnum
from typing import Literal, Protocol, Self

from pydantic import Field, model_validator

from scbench.config import ApprovalRunKind, check_configuration_approval
from scbench.config.models import (
    ControllerDependency,
    ExperimentConfiguration,
    MacOSSupportPair,
    ServiceEndpointDescriptor,
    WorkerDiagnosticDescriptor,
)
from scbench.core import StrictModel


class DiagnosticStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"


class DiagnosticCategory(StrEnum):
    APPROVAL = "approval"
    HOST = "host"
    DEPENDENCY = "dependency"
    DATA_SERVICE = "data-service"
    WORKER = "worker"


class DiagnosticFinding(StrictModel):
    category: DiagnosticCategory
    check_id: str = Field(min_length=1)
    status: DiagnosticStatus
    message: str = Field(min_length=1)
    correction: str | None = None
    observed: dict[str, object] = Field(default_factory=dict)
    expected: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def failure_has_one_correction(self) -> Self:
        if self.status == DiagnosticStatus.FAILED and not self.correction:
            raise ValueError("each failed diagnostic needs one actionable correction")
        if self.status == DiagnosticStatus.PASSED and self.correction is not None:
            raise ValueError("a passed diagnostic cannot carry a correction")
        return self


class ControllerHostPair(StrictModel):
    operating_system: str = Field(min_length=1)
    macos_release: str = Field(min_length=1)
    architecture: str = Field(min_length=1)


class ControllerDiagnosticResult(StrictModel):
    detected_host: ControllerHostPair
    supported_pairs: tuple[MacOSSupportPair, ...]
    findings: tuple[DiagnosticFinding, ...]
    no_run_started: Literal[True] = True

    @property
    def passed(self) -> bool:
        return all(item.status == DiagnosticStatus.PASSED for item in self.findings)


class DependencyObservation(StrictModel):
    present: bool
    version_output: str | None = None
    detail: str | None = None


class EndpointObservation(StrictModel):
    reachable: bool
    authenticated_peer_identity: str | None = None
    detail: str | None = None


class WorkerObservation(StrictModel):
    available: bool
    authenticated_peer_identity: str | None = None
    protocol_version: str | None = None
    operating_system: str | None = None
    architecture: str | None = None
    image_platforms: frozenset[str] = frozenset()
    capabilities: frozenset[str] = frozenset()
    detail: str | None = None


class HostProbe(Protocol):
    def __call__(self) -> ControllerHostPair: ...


class DependencyProbe(Protocol):
    def __call__(self, dependency: ControllerDependency) -> DependencyObservation: ...


class EndpointProbe(Protocol):
    def __call__(self, endpoint: ServiceEndpointDescriptor) -> EndpointObservation: ...


class WorkerProbe(Protocol):
    def __call__(self, worker: WorkerDiagnosticDescriptor) -> WorkerObservation: ...


def detect_controller_host() -> ControllerHostPair:
    operating_system = platform.system() or "unknown"
    release = platform.mac_ver()[0] if operating_system == "Darwin" else platform.release()
    architecture = platform.machine() or "unknown"
    return ControllerHostPair(
        operating_system=operating_system,
        macos_release=release or "unknown",
        architecture=architecture,
    )


def probe_local_dependency(dependency: ControllerDependency) -> DependencyObservation:
    try:
        result = subprocess.run(
            [dependency.executable, *dependency.version_arguments],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        return DependencyObservation(present=False, detail="executable was not found")
    except (OSError, subprocess.SubprocessError) as error:
        return DependencyObservation(present=False, detail=str(error))
    output = (result.stdout or result.stderr).strip()
    return DependencyObservation(
        present=result.returncode == 0,
        version_output=output or None,
        detail=None if result.returncode == 0 else f"version command exited {result.returncode}",
    )


def _unconfigured_endpoint_probe(endpoint: ServiceEndpointDescriptor) -> EndpointObservation:
    return EndpointObservation(
        reachable=False,
        detail=f"no reachability probe is configured for transport {endpoint.transport!r}",
    )


def _unconfigured_worker_probe(worker: WorkerDiagnosticDescriptor) -> WorkerObservation:
    return WorkerObservation(
        available=False,
        detail="worker capability transport is not configured (Task 32)",
    )


class ControllerDiagnosticService:
    """Evaluate every independent bootstrap check and never launch a Run."""

    def __init__(
        self,
        *,
        host_probe: HostProbe = detect_controller_host,
        dependency_probe: DependencyProbe = probe_local_dependency,
        endpoint_probe: EndpointProbe = _unconfigured_endpoint_probe,
        worker_probe: WorkerProbe = _unconfigured_worker_probe,
    ) -> None:
        self.host_probe = host_probe
        self.dependency_probe = dependency_probe
        self.endpoint_probe = endpoint_probe
        self.worker_probe = worker_probe

    def check(
        self,
        configuration: ExperimentConfiguration,
        *,
        study_operation: bool = True,
    ) -> ControllerDiagnosticResult:
        host = self.host_probe()
        controller = configuration.controller
        findings: list[DiagnosticFinding] = []

        if study_operation:
            approval = check_configuration_approval(
                configuration,
                ApprovalRunKind.STUDY,
                (
                    "controller.macos_support_pairs",
                    "controller.local_worker_providers",
                    "controller.virtualized_timing_hardware_classes",
                    "controller.local_worker_platforms",
                    "controller.default_data_services",
                ),
            )
            for path in approval.proposed_fields:
                findings.append(DiagnosticFinding(
                    category=DiagnosticCategory.APPROVAL,
                    check_id=f"controller-approval:{path}",
                    status=DiagnosticStatus.FAILED,
                    message=f"{path} remains proposed",
                    correction=f"approve {path} in a new Experiment Configuration before study operations",
                ))

        supported = tuple(controller.macos_support_pairs.value)
        pair_supported = (
            host.operating_system == "Darwin"
            and any(
                pair.macos_release == host.macos_release
                and pair.architecture.value == host.architecture
                for pair in supported
            )
        )
        findings.append(DiagnosticFinding(
            category=DiagnosticCategory.HOST,
            check_id="controller-host-pair",
            status=DiagnosticStatus.PASSED if pair_supported else DiagnosticStatus.FAILED,
            message=(
                f"detected supported macOS pair {host.macos_release}/{host.architecture}"
                if pair_supported
                else f"detected unsupported host pair {host.operating_system} {host.macos_release}/{host.architecture}"
            ),
            correction=None if pair_supported else "use a configured supported macOS release/architecture pair or approve this pair in a new configuration",
            observed=host.model_dump(mode="json"),
            expected={
                "supported_pairs": [
                    {"macos_release": item.macos_release, "architecture": item.architecture.value}
                    for item in supported
                ]
            },
        ))

        for dependency in controller.dependencies:
            try:
                observation = self.dependency_probe(dependency)
            except Exception as error:
                observation = DependencyObservation(present=False, detail=str(error))
            compatible = bool(
                observation.present
                and observation.version_output
                and re.search(dependency.supported_version_pattern, observation.version_output)
            )
            findings.append(DiagnosticFinding(
                category=DiagnosticCategory.DEPENDENCY,
                check_id=f"controller-dependency:{dependency.dependency_id}",
                status=DiagnosticStatus.PASSED if compatible else DiagnosticStatus.FAILED,
                message=(
                    f"dependency {dependency.dependency_id} is present and compatible"
                    if compatible
                    else f"dependency {dependency.dependency_id} is missing or incompatible"
                ),
                correction=None if compatible else f"install {dependency.executable} with a version matching {dependency.supported_version_pattern!r}",
                observed=observation.model_dump(mode="json"),
                expected={"version_pattern": dependency.supported_version_pattern},
            ))

        defaults = controller.default_data_services.value
        required_ids = (
            defaults.results_store_endpoint_id,
            defaults.raw_artifact_archive_endpoint_id,
        )
        endpoints = {item.endpoint_id: item for item in controller.service_endpoints}
        for endpoint_id in required_ids:
            endpoint = endpoints[endpoint_id]
            try:
                observation = self.endpoint_probe(endpoint)
            except Exception as error:
                observation = EndpointObservation(reachable=False, detail=str(error))
            compatible = (
                observation.reachable
                and observation.authenticated_peer_identity == endpoint.authenticated_peer_identity
            )
            findings.append(DiagnosticFinding(
                category=DiagnosticCategory.DATA_SERVICE,
                check_id=f"data-service:{endpoint.endpoint_id}",
                status=DiagnosticStatus.PASSED if compatible else DiagnosticStatus.FAILED,
                message=(
                    f"{endpoint.service_type.value} endpoint {endpoint.endpoint_id} is reachable with the expected peer"
                    if compatible
                    else f"{endpoint.service_type.value} endpoint {endpoint.endpoint_id} is unreachable or authenticated as the wrong peer"
                ),
                correction=None if compatible else f"restore {endpoint.endpoint_id} reachability and authenticate peer {endpoint.authenticated_peer_identity!r}",
                observed=observation.model_dump(mode="json"),
                expected={"authenticated_peer_identity": endpoint.authenticated_peer_identity},
            ))

        compatible_workers = 0
        for worker in controller.workers:
            try:
                observation = self.worker_probe(worker)
            except Exception as error:
                observation = WorkerObservation(available=False, detail=str(error))
            reasons: list[str] = []
            if not observation.available:
                reasons.append("unavailable")
            if observation.authenticated_peer_identity != worker.authenticated_peer_identity:
                reasons.append("authenticated peer mismatch")
            if observation.protocol_version not in worker.supported_protocol_versions:
                reasons.append("unsupported protocol")
            if observation.operating_system != "Linux":
                reasons.append("worker is not Linux")
            if observation.architecture != worker.linux_architecture:
                reasons.append("architecture mismatch")
            missing_platforms = worker.required_image_platforms - observation.image_platforms
            missing_capabilities = worker.required_capabilities - observation.capabilities
            if missing_platforms:
                reasons.append(f"missing image platforms {sorted(missing_platforms)}")
            if missing_capabilities:
                reasons.append(f"missing capabilities {sorted(missing_capabilities)}")
            compatible = not reasons
            compatible_workers += int(compatible)
            findings.append(DiagnosticFinding(
                category=DiagnosticCategory.WORKER,
                check_id=f"worker:{worker.worker_id}",
                status=DiagnosticStatus.PASSED if compatible else DiagnosticStatus.FAILED,
                message=(
                    f"worker {worker.worker_id} is compatible"
                    if compatible
                    else f"worker {worker.worker_id} is incompatible: {', '.join(reasons)}"
                ),
                correction=None if compatible else f"restore worker {worker.worker_id} with its configured identity, Linux architecture, protocol, image platforms, and capabilities",
                observed=observation.model_dump(mode="json"),
                expected=worker.model_dump(mode="json"),
            ))

        if compatible_workers == 0:
            findings.append(DiagnosticFinding(
                category=DiagnosticCategory.WORKER,
                check_id="compatible-worker-available",
                status=DiagnosticStatus.FAILED,
                message="no compatible Execution Worker is available",
                correction="start or configure at least one authenticated compatible Linux Execution Worker",
                expected={"minimum_compatible_workers": 1},
            ))
        else:
            findings.append(DiagnosticFinding(
                category=DiagnosticCategory.WORKER,
                check_id="compatible-worker-available",
                status=DiagnosticStatus.PASSED,
                message=f"{compatible_workers} compatible Execution Worker(s) available",
                observed={"compatible_workers": compatible_workers},
            ))

        return ControllerDiagnosticResult(
            detected_host=host,
            supported_pairs=supported,
            findings=tuple(findings),
        )
