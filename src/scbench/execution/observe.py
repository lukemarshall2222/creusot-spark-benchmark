"""Cgroup-v2 accounting and complete process launch observation."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import Field

from scbench.core import CpuTimeMs, Hash, StrictModel, UtcInstant, Unavailable, WallClockTimeMs


class ObservationError(RuntimeError):
    """Raised when configured process observation cannot be guaranteed."""


class TracerKind(StrEnum):
    EVENT = "event-tracer"
    LAUNCH_SHIM = "launch-shim"
    PTRACE = "ptrace"


class ProcessEventKind(StrEnum):
    LAUNCH = "launch"
    EXIT = "exit"


class ProcessEvent(StrictModel):
    kind: ProcessEventKind
    process_id: str = Field(min_length=1)
    monotonic_ns: int = Field(ge=0)
    executable_path: str | None = None
    executable_hash: Hash | None = None
    argv: tuple[str, ...] = ()
    exit_status: int | None = None
    signal: int | None = None


class ParallelismEvidence(StrictModel):
    maximum_parallel_processes: int = Field(ge=0)
    source: str = Field(min_length=1)
    events_observed: int = Field(ge=0)


class CgroupTotals(StrictModel):
    cpu_time: Unavailable[CpuTimeMs]
    peak_memory_bytes: Unavailable[int]
    source: str = "cgroup-v2"


class TracerMetadata(StrictModel):
    kind: TracerKind
    version: str = Field(min_length=1)
    privileges: frozenset[str] = frozenset()
    calibration_passed: bool
    calibration_overhead_ns: int = Field(ge=0)
    timing_reported: bool = True


class ProcessObservation(StrictModel):
    events: tuple[ProcessEvent, ...]
    parallelism: ParallelismEvidence
    cgroup_totals: CgroupTotals
    tracer: TracerMetadata


def read_cgroup_v2_totals(cgroup_path: str | Path) -> CgroupTotals:
    """Read aggregate CPU and peak memory from one delegated cgroup-v2 subtree."""

    root = Path(cgroup_path)
    if not (root / "cgroup.controllers").exists() and not (root / "cpu.stat").exists():
        raise ObservationError(f"delegated cgroup v2 is unavailable at {root}")
    try:
        cpu_values = {}
        for line in (root / "cpu.stat").read_text(encoding="ascii").splitlines():
            key, value = line.split()
            cpu_values[key] = int(value)
        usec = cpu_values.get("usage_usec")
        if usec is None:
            cpu = Unavailable.unavailable("cgroup-cpu-usage-missing")
        else:
            cpu = Unavailable.with_value(CpuTimeMs(root=usec // 1_000))
    except (OSError, ValueError):
        cpu = Unavailable.unavailable("cgroup-cpu-read-failed")

    peak_path = root / "memory.peak"
    if not peak_path.exists():
        peak_path = root / "memory.current"
    try:
        peak = Unavailable.with_value(int(peak_path.read_text(encoding="ascii").strip()))
    except (OSError, ValueError):
        peak = Unavailable.unavailable("cgroup-memory-read-failed")
    return CgroupTotals(cpu_time=cpu, peak_memory_bytes=peak)


def derive_effective_parallelism(events: Sequence[ProcessEvent]) -> ParallelismEvidence:
    """Derive maximum live Solver processes with exits ordered before launches on ties."""

    ordered = sorted(
        events,
        key=lambda event: (
            event.monotonic_ns,
            0 if event.kind == ProcessEventKind.EXIT else 1,
            event.process_id,
        ),
    )
    live: set[str] = set()
    maximum = 0
    for event in ordered:
        if event.kind == ProcessEventKind.LAUNCH:
            live.add(event.process_id)
            maximum = max(maximum, len(live))
        else:
            live.discard(event.process_id)
    return ParallelismEvidence(
        maximum_parallel_processes=maximum,
        source="tracer launch/exit event sweep",
        events_observed=len(ordered),
    )


class EventSource(Protocol):
    version: str
    privileges: frozenset[str]

    def available(self) -> bool: ...
    def events(self) -> Sequence[ProcessEvent]: ...


class EventTracer:
    """Configured kernel-event tracer inside the container PID namespace."""

    kind = TracerKind.EVENT

    def __init__(self, source: EventSource, *, approved_privileges: frozenset[str]) -> None:
        self.source = source
        self.approved_privileges = approved_privileges

    def validate(self) -> None:
        if not self.source.available():
            raise ObservationError("configured event tracer is unavailable")
        unapproved = self.source.privileges - self.approved_privileges
        if unapproved:
            raise ObservationError(f"event tracer requires unapproved privileges: {sorted(unapproved)}")

    def calibrate(self, maximum_overhead_ns: int) -> TracerMetadata:
        self.validate()
        started = time.monotonic_ns()
        tuple(self.source.events())
        elapsed = time.monotonic_ns() - started
        if elapsed > maximum_overhead_ns:
            raise ObservationError(
                f"event tracer overhead fixture exceeded {maximum_overhead_ns} ns: {elapsed} ns"
            )
        return TracerMetadata(
            kind=self.kind,
            version=self.source.version,
            privileges=self.source.privileges,
            calibration_passed=True,
            calibration_overhead_ns=elapsed,
        )

    def snapshot(self) -> tuple[ProcessEvent, ...]:
        self.validate()
        return tuple(self.source.events())


class ShimLaunchRecord(StrictModel):
    argv: tuple[str, ...]
    environment: dict[str, str]
    working_directory: str
    exit_status: int | None
    signal: int | None
    shim_hash: Hash
    final_executable_hash: Hash
    started_at: UtcInstant
    ended_at: UtcInstant
    wall_time: WallClockTimeMs
    stdout: bytes
    stderr: bytes


def _sha256_path(path: Path) -> Hash:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return Hash.from_hex(digest.hexdigest())


def _utc_ms() -> UtcInstant:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    return UtcInstant(now.replace(microsecond=(now.microsecond // 1_000) * 1_000))


class PinnedLaunchShim:
    """Hash-check and execute the selected Solver without changing its process contract.

    ``exec_checked_solver`` is the actual shim entry point and calls ``execve``
    directly.  ``launch`` is the supervisory test/runner path; it invokes the
    same checked executable with exactly the supplied argv, environment, cwd,
    limits and inherited file-descriptor policy.
    """

    kind = TracerKind.LAUNCH_SHIM

    def __init__(self, expected_executable_hash: Hash, *, shim_path: str | Path | None = None) -> None:
        self.expected_executable_hash = expected_executable_hash
        self.shim_path = Path(shim_path) if shim_path is not None else Path(__file__)
        self.shim_hash = _sha256_path(self.shim_path)
        self.records: list[ShimLaunchRecord] = []

    def checked_executable(self, argv: Sequence[str]) -> tuple[Path, Hash]:
        if not argv or any(not argument for argument in argv):
            raise ValueError("Solver argv must contain nonempty arguments")
        executable = Path(argv[0]).resolve(strict=True)
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise ObservationError(f"Solver is not an executable regular file: {executable}")
        actual = _sha256_path(executable)
        if actual != self.expected_executable_hash:
            raise ObservationError(
                f"Solver executable hash mismatch: expected {self.expected_executable_hash.hex}, got {actual.hex}"
            )
        return executable, actual

    def exec_checked_solver(
        self,
        argv: Sequence[str],
        environment: Mapping[str, str],
    ) -> None:
        executable, _ = self.checked_executable(argv)
        os.execve(str(executable), list(argv), dict(environment))
        raise AssertionError("execve returned")

    def launch(
        self,
        argv: Sequence[str],
        *,
        environment: Mapping[str, str],
        cwd: str | Path,
        timeout_ms: int,
    ) -> ShimLaunchRecord:
        executable, final_hash = self.checked_executable(argv)
        supplied_environment = dict(environment)
        working_directory = str(Path(cwd))
        started_at = _utc_ms()
        started_ns = time.monotonic_ns()
        try:
            completed = subprocess.run(
                list(argv),
                executable=str(executable),
                cwd=working_directory,
                env=supplied_environment,
                close_fds=False,
                capture_output=True,
                check=False,
                timeout=timeout_ms / 1_000,
            )
            status = completed.returncode if completed.returncode >= 0 else None
            signal = -completed.returncode if completed.returncode < 0 else None
            stdout, stderr = completed.stdout, completed.stderr
        except subprocess.TimeoutExpired as error:
            status, signal = None, 9
            stdout = error.stdout or b""
            stderr = error.stderr or b""
        ended_ns = time.monotonic_ns()
        ended_at = _utc_ms()
        record = ShimLaunchRecord(
            argv=tuple(argv),
            environment=supplied_environment,
            working_directory=working_directory,
            exit_status=status,
            signal=signal,
            shim_hash=self.shim_hash,
            final_executable_hash=final_hash,
            started_at=started_at,
            ended_at=ended_at,
            wall_time=WallClockTimeMs(root=(ended_ns - started_ns) // 1_000_000),
            stdout=stdout,
            stderr=stderr,
        )
        self.records.append(record)
        return record


def validate_observation_capabilities(
    *,
    tracer_kind: TracerKind,
    tracer_available: bool,
    required_privileges: frozenset[str],
    approved_privileges: frozenset[str],
    cgroup_controllers: frozenset[str],
    timing_reported: bool,
) -> tuple[str, ...]:
    failures: list[str] = []
    if not tracer_available:
        failures.append("configured tracer is unavailable")
    if required_privileges - approved_privileges:
        failures.append("configured tracer requires unapproved privileges")
    if not {"cpu", "memory"}.issubset(cgroup_controllers):
        failures.append("delegated cgroup v2 cpu and memory controllers are required")
    if tracer_kind == TracerKind.PTRACE and timing_reported:
        failures.append("ptrace is permitted only when Run timing is not reported")
    return tuple(failures)


def register_observation_check(registry: object) -> None:
    """Register capability refusal for the configured tracer and cgroup."""

    @registry.check("process-observation", depends_on=("request-fields", "pinned-environment"))
    def process_observation(context: object) -> tuple[object, ...]:
        values = context.state.get("observation_capabilities")
        if values is None:
            return ()
        from scbench.run.models import CheckFailure

        return tuple(
            CheckFailure(code="process-observation-unavailable", message=message)
            for message in validate_observation_capabilities(**values)
        )
