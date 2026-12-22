"""Provider-neutral local Linux worker lifecycle and Podman machine adapter."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import Field

from scbench.core import StrictModel

_MACHINE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


class LocalWorkerProviderError(RuntimeError):
    pass


class CommandResult(StrictModel):
    argv: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""


class CommandRunner(Protocol):
    def __call__(self, argv: Sequence[str]) -> CommandResult: ...


class SubprocessCommandRunner:
    """Execute an argv array directly. No command is run at module import."""

    def __call__(self, argv: Sequence[str]) -> CommandResult:
        completed = subprocess.run(
            tuple(argv),
            check=False,
            capture_output=True,
            text=True,
            shell=False,
        )
        return CommandResult(
            argv=tuple(argv),
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )


class LocalMachineInspection(StrictModel):
    machine_name: str = Field(min_length=1)
    state: str = Field(min_length=1)
    provider_name: str = Field(min_length=1)
    provider_version: str = Field(min_length=1)
    virtualization_mode: str = Field(min_length=1)
    allocated_cpu_count: int = Field(ge=1)
    allocated_memory_bytes: int = Field(ge=1)
    guest_kernel: str | None = None
    guest_architecture: str | None = None
    shared_filesystem_mode: str = Field(min_length=1)
    supported_image_platforms: frozenset[str] = Field(default_factory=frozenset)
    availability_token: str = Field(min_length=1)


class LocalWorkerConnection(StrictModel):
    machine_name: str = Field(min_length=1)
    worker_identity: str = Field(min_length=1)
    endpoint_identity: str = Field(min_length=1)
    transport: str = Field(min_length=1)


class ProvisionedMachine(StrictModel):
    machine_name: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)


class LocalWorkerProvider(Protocol):
    def create(
        self,
        machine_name: str,
        *,
        operation_id: str,
        cpus: int,
        memory_bytes: int,
    ) -> ProvisionedMachine: ...
    def start(self, machine_name: str) -> LocalMachineInspection: ...
    def stop(self, machine_name: str) -> LocalMachineInspection: ...
    def inspect(self, machine_name: str) -> LocalMachineInspection: ...
    def connect(self, machine_name: str, *, worker_identity: str) -> LocalWorkerConnection: ...
    def claim(self, machine_name: str, *, operation_id: str) -> None: ...
    def delete_if_unclaimed(self, machine_name: str, *, operation_id: str) -> bool: ...


@dataclass(slots=True)
class PodmanMachineProvider:
    """Podman machine lifecycle with injected argv execution and fail-closed JSON."""

    runner: CommandRunner
    executable: str = "podman"
    _unclaimed: dict[str, str] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        # The proof is intentionally process-local. Losing it fails cleanup
        # closed rather than risking deletion of a machine another operation owns.
        self._unclaimed.clear()

    @staticmethod
    def _name(machine_name: str) -> str:
        if not _MACHINE_NAME.fullmatch(machine_name):
            raise LocalWorkerProviderError("invalid local worker machine name")
        return machine_name

    def _run(self, *argv: str, allow_failure: bool = False) -> CommandResult:
        result = self.runner((self.executable, *argv))
        if not allow_failure and result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "command failed"
            raise LocalWorkerProviderError(f"Podman command failed ({result.returncode}): {detail}")
        return result

    @staticmethod
    def _json(text: str, *, subject: str) -> Any:
        try:
            return json.loads(text)
        except (TypeError, ValueError) as error:
            raise LocalWorkerProviderError(f"malformed {subject} JSON") from error

    def _provider_version(self) -> str:
        payload = self._json(
            self._run("version", "--format", "json").stdout,
            subject="Podman version",
        )
        if not isinstance(payload, dict):
            raise LocalWorkerProviderError("malformed Podman version JSON")
        client = payload.get("Client") or payload.get("client")
        version = client.get("Version") if isinstance(client, dict) else payload.get("Version")
        if not isinstance(version, str) or not version.strip():
            raise LocalWorkerProviderError("Podman version JSON lacks Client.Version")
        return version

    def _inspection_payload(self, machine_name: str, *, allow_absent: bool = False) -> dict[str, Any] | None:
        result = self._run(
            "machine", "inspect", "--format", "json", machine_name,
            allow_failure=allow_absent,
        )
        if result.returncode != 0:
            return None
        payload = self._json(result.stdout, subject="Podman machine inspection")
        if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
            raise LocalWorkerProviderError("Podman machine inspection must be a one-item JSON array")
        return payload[0]

    @staticmethod
    def _required_int(container: dict[str, Any], name: str) -> int:
        value = container.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise LocalWorkerProviderError(f"Podman machine JSON lacks positive Resources.{name}")
        return value

    def inspect(self, machine_name: str) -> LocalMachineInspection:
        machine_name = self._name(machine_name)
        payload = self._inspection_payload(machine_name)
        assert payload is not None
        name = payload.get("Name")
        state = payload.get("State")
        resources = payload.get("Resources")
        if name != machine_name or not isinstance(state, str) or not isinstance(resources, dict):
            raise LocalWorkerProviderError("Podman machine JSON lacks exact Name, State, or Resources")
        cpus = self._required_int(resources, "CPUs")
        memory = self._required_int(resources, "Memory")
        # Podman reports machine memory in MiB. Some fixture/providers expose
        # an explicit byte value; preserve either without guessing from content.
        memory_bytes = memory if memory >= 1024 * 1024 else memory * 1024 * 1024
        vm_type = payload.get("VMType") or payload.get("VirtualizationProvider") or "podman-machine-vm"
        if not isinstance(vm_type, str) or not vm_type:
            raise LocalWorkerProviderError("Podman machine JSON has an invalid virtualization mode")
        mounts = payload.get("Mounts", ())
        if not isinstance(mounts, (list, tuple)):
            raise LocalWorkerProviderError("Podman machine JSON has invalid Mounts")
        shared_mode = "none" if not mounts else "podman-machine-mount"
        guest_kernel: str | None = None
        guest_architecture: str | None = None
        platforms: set[str] = set()
        if state.lower() == "running":
            guest = self._run("machine", "ssh", machine_name, "uname", "-sr")
            architecture = self._run("machine", "ssh", machine_name, "uname", "-m")
            guest_kernel = guest.stdout.strip()
            guest_architecture = architecture.stdout.strip()
            if not guest_kernel or not guest_architecture:
                raise LocalWorkerProviderError("running Podman machine did not report guest identity")
            normalized = {
                "x86_64": "amd64",
                "aarch64": "arm64",
            }.get(guest_architecture, guest_architecture)
            platforms.add(f"linux/{normalized}")
            rosetta = payload.get("Rosetta")
            if rosetta is True and normalized == "arm64":
                platforms.add("linux/amd64")
        token_parts = (
            str(payload.get("LastUp") or payload.get("Created") or "unknown"),
            state,
            str(payload.get("Starting") or ""),
        )
        return LocalMachineInspection(
            machine_name=machine_name,
            state=state,
            provider_name="podman-machine",
            provider_version=self._provider_version(),
            virtualization_mode=vm_type,
            allocated_cpu_count=cpus,
            allocated_memory_bytes=memory_bytes,
            guest_kernel=guest_kernel,
            guest_architecture=guest_architecture,
            shared_filesystem_mode=shared_mode,
            supported_image_platforms=frozenset(platforms),
            availability_token="|".join(token_parts),
        )

    def create(
        self,
        machine_name: str,
        *,
        operation_id: str,
        cpus: int,
        memory_bytes: int,
    ) -> ProvisionedMachine:
        machine_name = self._name(machine_name)
        if not operation_id.strip() or cpus < 1 or memory_bytes < 1:
            raise LocalWorkerProviderError("operation ID, CPU count, and memory must be valid")
        if self._inspection_payload(machine_name, allow_absent=True) is not None:
            raise LocalWorkerProviderError("refusing to create over an existing Podman machine")
        memory_mib = max(1, (memory_bytes + 1024 * 1024 - 1) // (1024 * 1024))
        self._run(
            "machine", "init", "--cpus", str(cpus), "--memory", str(memory_mib), machine_name
        )
        self._unclaimed[machine_name] = operation_id
        return ProvisionedMachine(machine_name=machine_name, operation_id=operation_id)

    def start(self, machine_name: str) -> LocalMachineInspection:
        machine_name = self._name(machine_name)
        self._run("machine", "start", machine_name)
        return self.inspect(machine_name)

    def stop(self, machine_name: str) -> LocalMachineInspection:
        machine_name = self._name(machine_name)
        self._run("machine", "stop", machine_name)
        return self.inspect(machine_name)

    def connect(self, machine_name: str, *, worker_identity: str) -> LocalWorkerConnection:
        machine_name = self._name(machine_name)
        inspection = self.inspect(machine_name)
        if inspection.state.lower() != "running":
            raise LocalWorkerProviderError("cannot connect to a stopped local worker")
        if not worker_identity.strip():
            raise LocalWorkerProviderError("worker identity is required")
        self._run("machine", "ssh", machine_name, "true")
        return LocalWorkerConnection(
            machine_name=machine_name,
            worker_identity=worker_identity,
            endpoint_identity=f"podman-machine:{machine_name}",
            transport="podman-machine-ssh",
        )

    def claim(self, machine_name: str, *, operation_id: str) -> None:
        machine_name = self._name(machine_name)
        if self._unclaimed.get(machine_name) != operation_id:
            raise LocalWorkerProviderError("operation did not create this unclaimed machine")
        del self._unclaimed[machine_name]

    def delete_if_unclaimed(self, machine_name: str, *, operation_id: str) -> bool:
        machine_name = self._name(machine_name)
        if self._unclaimed.get(machine_name) != operation_id:
            return False
        self._run("machine", "rm", "--force", machine_name)
        del self._unclaimed[machine_name]
        return True
