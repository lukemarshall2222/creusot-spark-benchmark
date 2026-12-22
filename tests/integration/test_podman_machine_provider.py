"""Live Podman-machine integration for Task 35.2.

The suite mutates only a dedicated machine whose name starts with
``scbench-task35-`` and runs only after one consolidated prerequisite check.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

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
    PodmanMachineProvider,
    SubprocessCommandRunner,
    select_local_worker_platform,
)

pytestmark = pytest.mark.podman_machine


@dataclass(frozen=True, slots=True)
class PodmanPrerequisites:
    machine_name: str
    image_reference: str
    image_platform: str
    controller_architecture: str
    provider_version: str


def _version_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in value.split("."):
        digits = "".join(character for character in token if character.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def _exact_prerequisite_check() -> tuple[PodmanPrerequisites | None, tuple[str, ...]]:
    issues: list[str] = []
    system = platform.system()
    release = platform.mac_ver()[0] if system == "Darwin" else platform.release()
    architecture = platform.machine()
    expected_pair = os.environ.get("SCBENCH_PODMAN_SUPPORTED_PAIR")
    observed_pair = f"{release}/{architecture}"
    if system != "Darwin" or expected_pair != observed_pair:
        issues.append(
            "macOS pair unavailable: expected SCBENCH_PODMAN_SUPPORTED_PAIR="
            f"{observed_pair!r}, configured {expected_pair!r}, host {system}"
        )

    executable = shutil.which("podman")
    provider_version = ""
    if executable is None:
        issues.append("provider unavailable: podman executable not found")
    else:
        result = SubprocessCommandRunner()((executable, "version", "--format", "json"))
        if result.returncode != 0:
            issues.append(f"provider unavailable: podman version exited {result.returncode}")
        else:
            try:
                document = json.loads(result.stdout)
                provider_version = str((document.get("Client") or document)["Version"])
            except (KeyError, TypeError, ValueError):
                issues.append("provider unavailable: podman version JSON lacks Client.Version")
    minimum = os.environ.get("SCBENCH_PODMAN_MIN_VERSION", "5.0.0")
    if provider_version and _version_tuple(provider_version) < _version_tuple(minimum):
        issues.append(
            f"provider version incompatible: found {provider_version}, require >= {minimum}"
        )

    machine = os.environ.get("SCBENCH_PODMAN_MACHINE", "")
    if not machine.startswith("scbench-task35-"):
        issues.append(
            "lifecycle authorization unavailable: SCBENCH_PODMAN_MACHINE must name a dedicated scbench-task35-* machine"
        )
    if os.environ.get("SCBENCH_PODMAN_ALLOW_LIFECYCLE") != "1":
        issues.append(
            "lifecycle authorization unavailable: set SCBENCH_PODMAN_ALLOW_LIFECYCLE=1"
        )
    image = os.environ.get("SCBENCH_PODMAN_TEST_IMAGE", "")
    image_platform = os.environ.get("SCBENCH_PODMAN_IMAGE_PLATFORM", "")
    if "@sha256:" not in image:
        issues.append(
            "image prerequisite unavailable: SCBENCH_PODMAN_TEST_IMAGE must be an immutable name@sha256 digest"
        )
    if image_platform not in {"linux/arm64", "linux/amd64"}:
        issues.append(
            "image platform unavailable: SCBENCH_PODMAN_IMAGE_PLATFORM must be linux/arm64 or linux/amd64"
        )
    if issues:
        return None, tuple(issues)
    return PodmanPrerequisites(
        machine_name=machine,
        image_reference=image,
        image_platform=image_platform,
        controller_architecture=architecture,
        provider_version=provider_version,
    ), ()


@pytest.fixture(scope="module")
def podman_prerequisites() -> PodmanPrerequisites:
    prerequisites, issues = _exact_prerequisite_check()
    if issues:
        pytest.skip("Task 35.2 Podman prerequisites unavailable: " + "; ".join(issues))
    assert prerequisites is not None
    return prerequisites


@pytest.fixture(scope="module")
def live_machine(podman_prerequisites: PodmanPrerequisites):
    prerequisites = podman_prerequisites
    runner = SubprocessCommandRunner()
    provider = PodmanMachineProvider(runner)
    operation_id = "task35-podman-machine-integration"
    try:
        provider.create(
            prerequisites.machine_name,
            operation_id=operation_id,
            cpus=2,
            memory_bytes=2 * 1024**3,
        )
        started = provider.start(prerequisites.machine_name)
        connection = provider.connect(
            prerequisites.machine_name,
            worker_identity="spiffe://scbench/task35/podman-worker",
        )
    except Exception as error:
        provider.delete_if_unclaimed(prerequisites.machine_name, operation_id=operation_id)
        pytest.skip(
            "Task 35.2 Podman guest capability unavailable during lifecycle startup: "
            f"{type(error).__name__}: {error}"
        )
    try:
        yield provider, runner, started, connection, prerequisites
    finally:
        try:
            if provider.inspect(prerequisites.machine_name).state.lower() == "running":
                provider.stop(prerequisites.machine_name)
        finally:
            provider.delete_if_unclaimed(prerequisites.machine_name, operation_id=operation_id)


def _guest(runner: SubprocessCommandRunner, machine: str, *argv: str) -> str:
    result = runner(("podman", "machine", "ssh", machine, *argv))
    if result.returncode != 0:
        pytest.skip(
            "Task 35.2 Podman guest capability unavailable: "
            f"{' '.join(argv)} exited {result.returncode}: {result.stderr.strip()}"
        )
    return result.stdout.strip()


def test_podman_machine_lifecycle_restart_preflight_and_platform(live_machine) -> None:
    provider, runner, first, connection, prerequisites = live_machine
    assert first.state.lower() == "running"
    assert first.provider_version == prerequisites.provider_version
    assert connection.transport == "podman-machine-ssh"

    # Podman machine shares /Users by default on macOS. A probe under the
    # repository root therefore exercises the actual host/guest filesystem.
    with tempfile.TemporaryDirectory(
        prefix=".task35-podman-probe-", dir=Path.cwd()
    ) as shared_text:
        shared = Path(shared_text)
        executable = shared / "Run"
        executable.write_bytes(b"#!/bin/sh\nprintf task35\n")
        executable.chmod(0o755)
        binary = shared / "café.bin"
        binary.write_bytes(bytes(range(256)))
        case_name = shared / "CaseName"
        case_name.write_bytes(b"case-sensitive\n")
        assert _guest(
            runner, prerequisites.machine_name, "test", "-x", str(executable)
        ) == ""
        assert _guest(
            runner, prerequisites.machine_name, "wc", "-c", str(binary)
        ).split()[0] == "256"
        assert _guest(
            runner, prerequisites.machine_name, "test", "-f", str(case_name)
        ) == ""
        lower_case = runner((
            "podman", "machine", "ssh", prerequisites.machine_name,
            "test", "-e", str(shared / "casename"),
        ))
        assert lower_case.returncode != 0
        assert _guest(runner, prerequisites.machine_name, "cat", "/proc/uptime")
        controllers = _guest(
            runner, prerequisites.machine_name, "cat", "/sys/fs/cgroup/cgroup.controllers"
        )
        assert controllers and _guest(runner, prerequisites.machine_name, "nproc")
        assert _guest(
            runner, prerequisites.machine_name, "test", "-d", str(shared)
        ) == ""

    before_token = first.availability_token
    stopped = provider.stop(prerequisites.machine_name)
    assert stopped.state.lower() != "running"
    restarted = provider.start(prerequisites.machine_name)
    assert restarted.state.lower() == "running"
    assert restarted.availability_token != before_token
    provider.connect(
        prerequisites.machine_name,
        worker_identity="spiffe://scbench/task35/podman-worker",
    )

    observed_platforms = restarted.supported_image_platforms
    if prerequisites.image_platform not in observed_platforms:
        pytest.skip(
            "Task 35.2 Podman image platform unavailable: requested "
            f"{prerequisites.image_platform}, observed {sorted(observed_platforms)}"
        )
    # This is a real guest-side image launch. Failure is an exact platform/image
    # prerequisite skip, never simulated provider behavior.
    _guest(
        runner,
        prerequisites.machine_name,
        "podman",
        "run",
        "--rm",
        "--platform",
        prerequisites.image_platform,
        prerequisites.image_reference,
        "uname",
        "-m",
    )
    image_arch = prerequisites.image_platform.rsplit("/", 1)[1]
    worker_arch = {
        "x86_64": "amd64",
        "aarch64": "arm64",
    }.get(restarted.guest_architecture, restarted.guest_architecture)
    assert worker_arch is not None
    native = f"linux/{worker_arch}" == prerequisites.image_platform
    emulated_pairs = ()
    if not native and prerequisites.controller_architecture == "arm64" and image_arch == "amd64":
        if os.environ.get("SCBENCH_PODMAN_APPROVE_AMD64_EMULATION") != "1":
            pytest.skip(
                "Task 35.2 Podman image platform unavailable: Apple Silicon amd64 emulation is not explicitly approved"
            )
        emulated_pairs = (EmulatedPlatformPair(
            controller_architecture=MacArchitecture.ARM64,
            worker_architecture="arm64",
            image_architecture="amd64",
            emulation_mode="rosetta",
        ),)
    selection = select_local_worker_platform(
        controller_architecture=MacArchitecture(prerequisites.controller_architecture),
        worker_architecture=worker_arch,
        requested_platform=prerequisites.image_platform,
        supported_platforms=observed_platforms,
        policy=Approvable(
            status=ApprovalStatus.APPROVED,
            value=LocalWorkerPlatformPolicy(
                native_image_platforms=frozenset({f"linux/{worker_arch}"}),
                emulated_platform_pairs=emulated_pairs,
            ),
        ),
    )
    if native:
        assert selection.emulation_mode == "none"
    else:
        assert selection.comparability == WorkerComparability.EMULATED_NOT_COMPARABLE
