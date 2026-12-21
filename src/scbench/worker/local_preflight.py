"""First-availability/restart preflight for Mac-managed Linux workers."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Protocol

from pydantic import Field, field_validator

from scbench.core import StrictModel, UtcInstant
from scbench.run.models import CheckFailure
from scbench.worker.provider import CommandRunner, LocalMachineInspection, LocalWorkerProviderError


class LocalPreflightKind(StrEnum):
    PATH_ROUND_TRIP = "path-round-trip"
    BIND_MOUNT_ROUND_TRIP = "bind-mount-round-trip"
    FILE_BYTES_AND_EXECUTABLE = "file-bytes-and-executable"
    UNICODE_AND_CASE = "unicode-and-case"
    CLOCK = "clock-and-monotonic"
    PROCESS_CGROUP_ISOLATION = "process-cgroup-isolation"
    RESOURCE_CONTROLS = "resource-controls"
    IMAGE_PLATFORM = "image-platform"


_SECRET_FRAGMENTS = ("password", "token", "private_key", "private-key", "credential", "secret")


def _contains_secret_key(value: Any) -> bool:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).lower()
            if any(fragment in normalized for fragment in _SECRET_FRAGMENTS):
                return True
            if _contains_secret_key(nested):
                return True
    if isinstance(value, (list, tuple)):
        return any(_contains_secret_key(item) for item in value)
    return False


class ProbeOutcome(StrictModel):
    functional_passed: bool
    timing_passed: bool | None = None
    observed: dict[str, Any] = Field(default_factory=dict)
    detail: str | None = None

    @field_validator("observed")
    @classmethod
    def no_secret_material(cls, value: dict[str, Any]) -> dict[str, Any]:
        if _contains_secret_key(value):
            raise ValueError("local worker observations cannot contain secret material")
        return value


class LocalPreflightResult(StrictModel):
    kind: LocalPreflightKind
    worker_identity: str = Field(min_length=1)
    checked_at: UtcInstant
    functional_required: bool
    outcome: ProbeOutcome


class LocalWorkerPreflightDecision(StrictModel):
    worker_identity: str = Field(min_length=1)
    availability_token: str = Field(min_length=1)
    requested_image_platform: str = Field(min_length=1)
    results: tuple[LocalPreflightResult, ...]
    functional_eligible: bool
    timing_constraints_satisfied: bool

    def refusal_failures(self) -> tuple[CheckFailure, ...]:
        return tuple(
            CheckFailure(
                code=f"local-worker-{result.kind.value}-missing",
                message=(result.outcome.detail or f"required {result.kind.value} capability is absent"),
                details={
                    "worker_identity": self.worker_identity,
                    "checked_at": result.checked_at.model_dump(mode="json"),
                    "observed": result.outcome.observed,
                },
            )
            for result in self.results
            if result.functional_required and not result.outcome.functional_passed
        )


class LocalPreflightRequest(StrictModel):
    machine_name: str = Field(min_length=1)
    worker_identity: str = Field(min_length=1)
    requested_image_platform: str = Field(min_length=1)
    image_reference: str = Field(min_length=1)
    shared_host_path: str = Field(min_length=1)
    expected_cpu_count: int = Field(ge=1)
    expected_memory_bytes: int = Field(ge=1)


class LocalPreflightBackend(Protocol):
    def probe(self, kind: LocalPreflightKind, request: LocalPreflightRequest) -> ProbeOutcome: ...


class PodmanMachinePreflightBackend:
    """Invoke the versioned worker-side probe helper through argv-only Podman SSH.

    The helper performs the host-share, bind mount, bytes/mode, Unicode/case,
    clock, namespace/cgroup, resource-controller, and OCI-platform checks and
    emits one strict JSON object. Keeping these checks worker-side ensures the
    observations describe the scientific execution environment.
    """

    def __init__(
        self,
        runner: CommandRunner,
        *,
        podman_executable: str = "podman",
        helper_executable: str = "scbench-worker-probe",
    ) -> None:
        self.runner = runner
        self.podman_executable = podman_executable
        self.helper_executable = helper_executable

    def probe(self, kind: LocalPreflightKind, request: LocalPreflightRequest) -> ProbeOutcome:
        argv = (
            self.podman_executable,
            "machine",
            "ssh",
            request.machine_name,
            self.helper_executable,
            kind.value,
            "--image",
            request.image_reference,
            "--platform",
            request.requested_image_platform,
            "--shared-host-path",
            request.shared_host_path,
            "--cpus",
            str(request.expected_cpu_count),
            "--memory-bytes",
            str(request.expected_memory_bytes),
        )
        result = self.runner(argv)
        if result.returncode != 0:
            return ProbeOutcome(
                functional_passed=False,
                observed={"returncode": result.returncode},
                detail=result.stderr.strip() or "worker-side preflight probe failed",
            )
        try:
            payload = json.loads(result.stdout)
            return ProbeOutcome.model_validate(payload)
        except (ValueError, TypeError) as error:
            raise LocalWorkerProviderError(
                f"malformed worker-side {kind.value} probe JSON"
            ) from error


_FUNCTIONAL_REQUIRED = frozenset(
    {
        LocalPreflightKind.PATH_ROUND_TRIP,
        LocalPreflightKind.BIND_MOUNT_ROUND_TRIP,
        LocalPreflightKind.FILE_BYTES_AND_EXECUTABLE,
        LocalPreflightKind.UNICODE_AND_CASE,
        LocalPreflightKind.PROCESS_CGROUP_ISOLATION,
        LocalPreflightKind.RESOURCE_CONTROLS,
        LocalPreflightKind.IMAGE_PLATFORM,
    }
)


def _instant(timestamp: float) -> UtcInstant:
    value = datetime.fromtimestamp(timestamp, timezone.utc)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1_000) * 1_000))


class LocalWorkerPreflightService:
    """Evaluate every probe once per availability generation and image platform."""

    def __init__(
        self,
        backend: LocalPreflightBackend,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.backend = backend
        self.clock = clock
        self._cache: dict[tuple[str, str, str], LocalWorkerPreflightDecision] = {}

    def ensure(
        self,
        inspection: LocalMachineInspection,
        request: LocalPreflightRequest,
    ) -> LocalWorkerPreflightDecision:
        key = (
            request.worker_identity,
            inspection.availability_token,
            request.requested_image_platform,
        )
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        results: list[LocalPreflightResult] = []
        for kind in LocalPreflightKind:
            try:
                outcome = self.backend.probe(kind, request)
            except Exception as error:
                outcome = ProbeOutcome(
                    functional_passed=False,
                    timing_passed=False,
                    observed={"error_type": type(error).__name__},
                    detail=str(error),
                )
            results.append(
                LocalPreflightResult(
                    kind=kind,
                    worker_identity=request.worker_identity,
                    checked_at=_instant(self.clock()),
                    functional_required=kind in _FUNCTIONAL_REQUIRED,
                    outcome=outcome,
                )
            )
        functional = all(
            not result.functional_required or result.outcome.functional_passed
            for result in results
        )
        timing = all(
            result.outcome.timing_passed is not False
            for result in results
        )
        decision = LocalWorkerPreflightDecision(
            worker_identity=request.worker_identity,
            availability_token=inspection.availability_token,
            requested_image_platform=request.requested_image_platform,
            results=tuple(results),
            functional_eligible=functional,
            timing_constraints_satisfied=timing,
        )
        self._cache[key] = decision
        return decision


def register_local_worker_preflight_check(registry: Any) -> None:
    """Bridge complete preflight evidence into the existing refusal engine."""

    @registry.check("local-worker-preflight")
    def local_worker_preflight(context: Any) -> tuple[CheckFailure, ...]:
        decision = context.state.get("local_worker_preflight_decision")
        if decision is None:
            return ()
        typed = LocalWorkerPreflightDecision.model_validate(decision)
        return typed.refusal_failures()
