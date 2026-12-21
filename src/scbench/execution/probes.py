"""Image, component, host, and overlap probes for Environment Records."""

from __future__ import annotations

import hashlib
import os
import platform
import socket
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Protocol

from pydantic import Field

from scbench.config.models import HardwareClass, ToolPin
from scbench.core import Hash, StrictModel, Tool, Unavailable
from scbench.run.models import (
    AssignedSettings,
    CheckFailure,
    EnvironmentRecord,
    SolverEnvironment,
)
from scbench.store.client import RecordType, ResultsStore


class ImageProbe(Protocol):
    def image_available(self, digest: Hash, target_platform: str) -> bool: ...
    def image_manifest_digest(self, digest: Hash, target_platform: str) -> Hash | None: ...
    def component_versions(self, digest: Hash, target_platform: str) -> Mapping[str, str]: ...


class HostProbeResult(StrictModel):
    hardware_id: str = Field(min_length=1)
    operating_system: str
    attributes: dict[str, str | int | bool]
    podman_machine_vm: bool = False
    emulated_architecture: bool = False


class ImageProbeResult(StrictModel):
    available: bool
    expected_digest: Hash
    reported_digest: Unavailable[Hash]
    component_versions: dict[str, Unavailable[str]]


class ConcurrencyCounts(StrictModel):
    overlapping_runs: int = Field(ge=0)
    overlapping_performance_records: int = Field(ge=0)
    peak_concurrency: int = Field(ge=0)


def _read_text(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _cpu_model() -> str:
    if platform.system() == "Linux":
        text = _read_text("/proc/cpuinfo") or ""
        for line in text.splitlines():
            if line.lower().startswith(("model name", "hardware")) and ":" in line:
                return line.split(":", 1)[1].strip()
    return platform.processor() or "unknown"


def _effective_affinity() -> str:
    if hasattr(os, "sched_getaffinity"):
        return ",".join(str(cpu) for cpu in sorted(os.sched_getaffinity(0)))
    return "unavailable"


def _machine_type() -> str:
    product = (_read_text("/sys/class/dmi/id/product_name") or "").lower()
    virtual_markers = ("kvm", "qemu", "virtual", "vmware", "parallels", "podman")
    return "virtual-machine" if any(marker in product for marker in virtual_markers) else "bare-metal"


def _governor() -> str:
    values = {
        path.read_text(encoding="ascii").strip()
        for path in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_governor")
        if path.is_file()
    }
    return ",".join(sorted(values)) if values else "unavailable"


def _turbo_state() -> str:
    no_turbo = _read_text("/sys/devices/system/cpu/intel_pstate/no_turbo")
    if no_turbo is not None:
        return "disabled" if no_turbo == "1" else "enabled"
    boost = _read_text("/sys/devices/system/cpu/cpufreq/boost")
    if boost is not None:
        return "enabled" if boost == "1" else "disabled"
    return "unavailable"


def _smt_state() -> str:
    active = _read_text("/sys/devices/system/cpu/smt/active")
    if active is not None:
        return "enabled" if active == "1" else "disabled"
    return "unavailable"


def probe_host(*, podman_machine_vm: bool = False, emulated_architecture: bool = False) -> HostProbeResult:
    machine_id = _read_text("/etc/machine-id") or socket.gethostname()
    hardware_id = hashlib.sha256(
        f"hardware-id-v1\0{machine_id}\0{platform.machine()}".encode("utf-8")
    ).hexdigest()
    logical = os.cpu_count() or 1
    attributes: dict[str, str | int | bool] = {
        "cpu_architecture": platform.machine(),
        "cpu_model": _cpu_model(),
        "physical_cores": logical,  # portable fallback; scored probes should supply topology
        "logical_cores": logical,
        "memory_bytes": _memory_bytes(),
        "kernel": platform.release(),
        "oci_runtime": "podman",
        "machine_type": _machine_type(),
        "frequency_governor": _governor(),
        "turbo_boost": _turbo_state(),
        "smt": _smt_state(),
        "effective_cpu_affinity": _effective_affinity(),
    }
    return HostProbeResult(
        hardware_id=hardware_id,
        operating_system=platform.system(),
        attributes=attributes,
        podman_machine_vm=podman_machine_vm,
        emulated_architecture=emulated_architecture,
    )


def _memory_bytes() -> int:
    if hasattr(os, "sysconf"):
        try:
            return int(os.sysconf("SC_PHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))
        except (ValueError, OSError):
            pass
    return 0


def probe_image(
    probe: ImageProbe,
    *,
    digest: Hash,
    target_platform: str,
    component_names: Iterable[str],
) -> ImageProbeResult:
    available = probe.image_available(digest, target_platform)
    reported = probe.image_manifest_digest(digest, target_platform) if available else None
    versions = probe.component_versions(digest, target_platform) if available else {}
    return ImageProbeResult(
        available=available,
        expected_digest=digest,
        reported_digest=(
            Unavailable.with_value(reported)
            if reported is not None
            else Unavailable.unavailable("image-unavailable" if not available else "image-digest-missing")
        ),
        component_versions={
            name: Unavailable.with_value(versions[name]) if name in versions
            else Unavailable.unavailable("component-version-missing")
            for name in component_names
        },
    )


def environment_failures(
    *,
    image: ImageProbeResult,
    expected_versions: Mapping[str, str],
    host: HostProbeResult,
    hardware_class: HardwareClass,
    scored_run: bool,
    pilot_capability_run: bool,
    reproduction: bool = False,
) -> tuple[CheckFailure, ...]:
    failures: list[CheckFailure] = []
    if not image.available:
        failures.append(CheckFailure(code="image-unavailable", message=f"No image with digest {image.expected_digest.hex} is available"))
    elif image.reported_digest.state != "value" or image.reported_digest.value != image.expected_digest:
        failures.append(CheckFailure(
            code="image-digest-mismatch",
            message="Platform image manifest digest does not match the pinned digest",
            details={"expected": image.expected_digest.hex, "reported": str(image.reported_digest.value) if image.reported_digest.value else None},
        ))
    for name, expected in expected_versions.items():
        reported = image.component_versions.get(name, Unavailable.unavailable("component-version-missing"))
        if reported.state != "value" or reported.value != expected:
            failures.append(CheckFailure(
                code="component-version-mismatch",
                message=f"{name} version differs from the pinned environment",
                details={"component": name, "expected": expected, "reported": reported.value},
            ))
    if scored_run and not pilot_capability_run:
        if host.operating_system != "Linux":
            failures.append(CheckFailure(code="unsupported-scored-host", message="Scored Runs require a Linux host"))
        if host.podman_machine_vm:
            failures.append(CheckFailure(code="podman-machine-scored-host", message="Podman machine VMs are limited to Pilot capability Runs"))
        if host.emulated_architecture:
            failures.append(CheckFailure(code="emulated-scored-host", message="Architecture emulation is limited to Pilot capability Runs"))
    if not reproduction:
        expected_attributes: dict[str, Any] = {
            "cpu_architecture": hardware_class.cpu_architecture,
            "cpu_model": hardware_class.cpu_model,
            "physical_cores": hardware_class.physical_cores,
            "logical_cores": hardware_class.logical_cores,
            "memory_bytes": hardware_class.memory_bytes,
            "kernel": hardware_class.kernel,
            "oci_runtime": hardware_class.oci_runtime,
            "machine_type": hardware_class.machine_type,
            "frequency_governor": hardware_class.frequency_governor,
            "turbo_boost": hardware_class.turbo_boost,
            "smt": hardware_class.smt,
        }
        if hardware_class.cpuset is not None:
            expected_attributes["effective_cpu_affinity"] = ",".join(str(cpu) for cpu in sorted(hardware_class.cpuset))
        for name, expected in expected_attributes.items():
            measured = host.attributes.get(name)
            if measured != expected:
                failures.append(CheckFailure(
                    code="hardware-class-mismatch",
                    message=f"Host attribute {name} does not match the declared Hardware Class",
                    details={"attribute": name, "declared": expected, "measured": measured},
                ))
    return tuple(failures)


def build_environment_record(
    *,
    tool: Tool,
    tool_pin: ToolPin,
    image: ImageProbeResult,
    host: HostProbeResult,
    assigned_settings: AssignedSettings,
    solution_commit: str,
    system_version: str,
    corpus_version: str,
    configuration_version: str,
    solver_versions: Mapping[str, tuple[Unavailable[str], Unavailable[Hash]]],
) -> EnvironmentRecord:
    def component(name: str, *, applicable: bool = True) -> Unavailable[str]:
        if not applicable:
            return Unavailable.not_applicable("component-not-used-by-tool")
        return image.component_versions.get(name, Unavailable.unavailable("component-version-missing"))

    return EnvironmentRecord(
        tool_version=component("tool"),
        why3_version=component("why3"),
        why3find_version=component("why3find", applicable=tool == Tool.CREUSOT),
        gnat_compiler_version=component("compiler", applicable=tool == Tool.GNATPROVE),
        rust_toolchain_version=component("compiler", applicable=tool == Tool.CREUSOT),
        solvers=tuple(
            SolverEnvironment(name=name, reported_version=version, executable_hash=digest)
            for name, (version, digest) in sorted(solver_versions.items())
        ),
        image_manifest_digest=image.reported_digest,
        image_index_digest=(
            Unavailable.with_value(tool_pin.images[0].index_digest)
            if tool_pin.images and tool_pin.images[0].index_digest is not None
            else Unavailable.not_applicable("image-index-not-used")
        ),
        hardware_id=Unavailable.with_value(host.hardware_id),
        hardware_attributes={key: Unavailable.with_value(value) for key, value in host.attributes.items()},
        assigned_settings=assigned_settings,
        solution_commit=solution_commit,
        system_version=system_version,
        corpus_version=corpus_version,
        configuration_version=configuration_version,
    )


def count_overlapping_measurements(
    store: ResultsStore,
    *,
    hardware_id: str,
    start_ms: int,
    end_ms: int,
    exclude_execution_id: str | None = None,
) -> ConcurrencyCounts:
    intervals: list[tuple[int, int, str]] = []
    runs = 0
    performance = 0
    for kind in (RecordType.RUN, RecordType.PERFORMANCE):
        for envelope in store.records(kind):
            payload = envelope.decoded_payload()
            if exclude_execution_id is not None and str(payload.get("execution_id")) == exclude_execution_id:
                continue
            environment = payload.get("environment") or {}
            recorded_hardware = environment.get("hardware_id") or payload.get("hardware_id")
            if isinstance(recorded_hardware, dict):
                recorded_hardware = recorded_hardware.get("value")
            if recorded_hardware != hardware_id:
                continue
            evidence = payload.get("execution_evidence") or {}
            other_start = evidence.get("start_epoch_ms", payload.get("start_epoch_ms"))
            other_end = evidence.get("end_epoch_ms", payload.get("end_epoch_ms"))
            if other_start is None or other_end is None:
                continue
            if int(other_start) <= end_ms and int(other_end) >= start_ms:
                intervals.append((max(start_ms, int(other_start)), min(end_ms, int(other_end)), kind.value))
                if kind == RecordType.RUN:
                    runs += 1
                else:
                    performance += 1
    events: list[tuple[int, int]] = []
    for start, end, _ in intervals:
        events.extend(((start, 1), (end, -1)))
    current = peak = 0
    for _, delta in sorted(events, key=lambda event: (event[0], event[1])):
        current += delta
        peak = max(peak, current)
    return ConcurrencyCounts(
        overlapping_runs=runs,
        overlapping_performance_records=performance,
        peak_concurrency=peak,
    )


def register_environment_check(registry: Any) -> None:
    """Register the image/version/Hardware Class pre-start check.

    Probe inputs are supplied by a worker in ``context.state['environment_probe']``
    after it has queried the selected runtime. This keeps the check deterministic
    and makes the measured values available to finalization.
    """

    @registry.check("pinned-environment", depends_on=("request-fields", "task-and-settings"))
    def pinned_environment(context: Any) -> tuple[CheckFailure, ...]:
        values = context.state.get("environment_probe")
        if values is None:
            return ()
        failures = environment_failures(**values)
        if not failures:
            context.state["measured_host"] = values["host"]
            context.state["measured_image"] = values["image"]
        return failures
