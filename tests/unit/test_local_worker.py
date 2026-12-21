from __future__ import annotations

import json

import pytest

from scbench.config import (
    Approvable,
    ApprovalStatus,
    EmulatedPlatformPair,
    LocalWorkerPlatformPolicy,
    MacArchitecture,
)
from scbench.core import WorkerComparability
from scbench.worker import (
    CommandResult,
    LocalMachineInspection,
    LocalPreflightKind,
    LocalPreflightRequest,
    LocalWorkerPreflightService,
    LocalWorkerProviderError,
    PlatformSelectionError,
    PodmanMachineProvider,
    ProbeOutcome,
    select_local_worker_platform,
)


class ScriptedRunner:
    def __init__(self, responses: list[tuple[int, str, str]]) -> None:
        self.responses = list(responses)
        self.argv: list[tuple[str, ...]] = []

    def __call__(self, argv):
        values = tuple(argv)
        self.argv.append(values)
        if not self.responses:
            raise AssertionError(f"unexpected command: {values}")
        returncode, stdout, stderr = self.responses.pop(0)
        return CommandResult(argv=values, returncode=returncode, stdout=stdout, stderr=stderr)


def machine_json(*, state: str = "stopped") -> str:
    return json.dumps([
        {
            "Name": "bench",
            "State": state,
            "Resources": {"CPUs": 4, "Memory": 4096},
            "VMType": "applehv",
            "Mounts": ["/Users"],
            "Created": "generation-1",
            "Rosetta": True,
        }
    ])


def version_json() -> str:
    return json.dumps({"Client": {"Version": "5.4.0"}})


def test_podman_provider_uses_argv_and_deletes_only_its_unclaimed_machine() -> None:
    runner = ScriptedRunner([
        (125, "", "missing"),
        (0, "", ""),
        (0, machine_json(), ""),
        (0, version_json(), ""),
        (0, "", ""),
    ])
    provider = PodmanMachineProvider(runner)
    created = provider.create(
        "bench", operation_id="operation-1", cpus=4, memory_bytes=4 * 1024**3
    )
    assert created.operation_id == "operation-1"
    inspected = provider.inspect("bench")
    assert inspected.provider_version == "5.4.0"
    assert provider.delete_if_unclaimed("bench", operation_id="other-operation") is False
    assert provider.delete_if_unclaimed("bench", operation_id="operation-1") is True
    assert all(isinstance(command, tuple) for command in runner.argv)
    assert runner.argv[1] == (
        "podman", "machine", "init", "--cpus", "4", "--memory", "4096", "bench"
    )
    assert runner.argv[-1] == ("podman", "machine", "rm", "--force", "bench")


def test_podman_provider_fails_closed_on_malformed_machine_json() -> None:
    provider = PodmanMachineProvider(ScriptedRunner([(0, "{}", "")]))
    with pytest.raises(LocalWorkerProviderError, match="one-item JSON array"):
        provider.inspect("bench")


def test_claimed_or_unproven_machine_is_never_cleaned_up() -> None:
    runner = ScriptedRunner([(125, "", "missing"), (0, "", "")])
    provider = PodmanMachineProvider(runner)
    provider.create("bench", operation_id="operation-1", cpus=2, memory_bytes=1024**3)
    provider.claim("bench", operation_id="operation-1")
    assert provider.delete_if_unclaimed("bench", operation_id="operation-1") is False
    assert not any(command[1:4] == ("machine", "rm", "--force") for command in runner.argv)


class FakePreflightBackend:
    def __init__(self, outcomes: dict[LocalPreflightKind, ProbeOutcome] | None = None) -> None:
        self.outcomes = outcomes or {}
        self.calls: list[LocalPreflightKind] = []

    def probe(self, kind, request):
        self.calls.append(kind)
        return self.outcomes.get(
            kind,
            ProbeOutcome(functional_passed=True, timing_passed=True, observed={"kind": kind.value}),
        )


def inspection(token: str = "generation-1") -> LocalMachineInspection:
    return LocalMachineInspection(
        machine_name="bench",
        state="running",
        provider_name="podman-machine",
        provider_version="5.4.0",
        virtualization_mode="applehv",
        allocated_cpu_count=4,
        allocated_memory_bytes=4 * 1024**3,
        guest_kernel="Linux 6.12",
        guest_architecture="aarch64",
        shared_filesystem_mode="virtiofs",
        supported_image_platforms=frozenset({"linux/arm64", "linux/amd64"}),
        availability_token=token,
    )


def preflight_request() -> LocalPreflightRequest:
    return LocalPreflightRequest(
        machine_name="bench",
        worker_identity="spiffe://worker/local",
        requested_image_platform="linux/arm64",
        image_reference="example.invalid/tool@sha256:" + "a" * 64,
        shared_host_path="/Users/test/scbench-probe",
        expected_cpu_count=4,
        expected_memory_bytes=4 * 1024**3,
    )


def test_preflight_collects_all_functional_failures_and_reruns_after_restart() -> None:
    backend = FakePreflightBackend(
        {
            LocalPreflightKind.PATH_ROUND_TRIP: ProbeOutcome(
                functional_passed=False, observed={"round_trip": False}, detail="path unavailable"
            ),
            LocalPreflightKind.RESOURCE_CONTROLS: ProbeOutcome(
                functional_passed=False, observed={"memory_controller": False}, detail="controller absent"
            ),
        }
    )
    service = LocalWorkerPreflightService(backend, clock=lambda: 1_735_689_600.0)
    first = service.ensure(inspection(), preflight_request())
    assert not first.functional_eligible
    assert {failure.code for failure in first.refusal_failures()} == {
        "local-worker-path-round-trip-missing",
        "local-worker-resource-controls-missing",
    }
    assert len(backend.calls) == len(LocalPreflightKind)
    assert service.ensure(inspection(), preflight_request()) is first
    assert len(backend.calls) == len(LocalPreflightKind)
    service.ensure(inspection("generation-2"), preflight_request())
    assert len(backend.calls) == 2 * len(LocalPreflightKind)


def test_timing_only_preflight_failure_preserves_functional_eligibility() -> None:
    backend = FakePreflightBackend(
        {
            LocalPreflightKind.CLOCK: ProbeOutcome(
                functional_passed=True,
                timing_passed=False,
                observed={"clocksource": "unknown", "monotonic": True},
            )
        }
    )
    decision = LocalWorkerPreflightService(backend).ensure(inspection(), preflight_request())
    assert decision.functional_eligible
    assert not decision.timing_constraints_satisfied
    assert decision.refusal_failures() == ()


def platform_policy(*, approved: bool = True) -> Approvable[LocalWorkerPlatformPolicy]:
    return Approvable(
        status=ApprovalStatus.APPROVED if approved else ApprovalStatus.PROPOSED,
        value=LocalWorkerPlatformPolicy(
            native_image_platforms=frozenset({"linux/arm64"}),
            emulated_platform_pairs=(
                EmulatedPlatformPair(
                    controller_architecture=MacArchitecture.ARM64,
                    worker_architecture="arm64",
                    image_architecture="amd64",
                    emulation_mode="rosetta",
                ),
            ),
        ),
    )


def test_apple_silicon_amd64_requires_exact_approved_pair_and_is_always_emulated() -> None:
    selected = select_local_worker_platform(
        controller_architecture=MacArchitecture.ARM64,
        worker_architecture="arm64",
        requested_platform="linux/amd64",
        supported_platforms=frozenset({"linux/arm64", "linux/amd64"}),
        policy=platform_policy(),
    )
    assert selected.native_architecture == "arm64"
    assert selected.image_architecture == "amd64"
    assert selected.emulation_mode == "rosetta"
    assert selected.comparability == WorkerComparability.EMULATED_NOT_COMPARABLE

    with pytest.raises(PlatformSelectionError, match="not approved"):
        select_local_worker_platform(
            controller_architecture=MacArchitecture.ARM64,
            worker_architecture="arm64",
            requested_platform="linux/amd64",
            supported_platforms=frozenset({"linux/amd64"}),
            policy=platform_policy(approved=False),
        )
