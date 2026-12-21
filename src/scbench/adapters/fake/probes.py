"""Deterministic fake environment, Solver, and launch probes."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

from scbench.adapters.evidence import (
    DriverIdentity,
    ResolvedSolver,
    RuntimeClosure,
    RuntimeClosureEntry,
)
from scbench.adapters.fake.common import fake_hash, provenance
from scbench.adapters.protocol import EnvironmentProbe
from scbench.core import Unavailable
from scbench.solvers.resolve import runtime_closure_hash

FAKE_IMAGE_DIGEST = fake_hash("fake-image-manifest-v1")
FAKE_SOLVER_PATH = "/opt/fake/bin/fake-solver"


@dataclass(frozen=True)
class FakeProbeConfiguration:
    tool_version: str = "1.0"
    why3_version: str = "1.8.2-fake"
    compiler_version: str = "fake-compiler-1"
    solver_version: str = "4.2-fake"
    host_attributes: Mapping[str, str | int | bool] = field(
        default_factory=lambda: {
            "cpu_architecture": "fake64",
            "cpu_model": "deterministic-fake-cpu",
            "logical_cores": 4,
            "memory_bytes": 8_589_934_592,
            "kernel": "fake-kernel-1",
            "virtual_machine": True,
        }
    )


def probe_environment(
    image: str, configuration: FakeProbeConfiguration = FakeProbeConfiguration()
) -> EnvironmentProbe:
    return EnvironmentProbe(
        image_manifest_digest=FAKE_IMAGE_DIGEST,
        component_versions={
            "tool": configuration.tool_version,
            "why3": configuration.why3_version,
            "compiler": configuration.compiler_version,
        },
        host_attributes=dict(configuration.host_attributes),
        evidence=(f"fake-image:{image}", "fake-version-probe", "fake-host-probe"),
    )


def resolve_runtime_closure(image: str, executable: str) -> RuntimeClosure:
    executable_hash = fake_hash(f"{executable}:bytes")
    library_hash = fake_hash("/opt/fake/lib/libsolver.so:bytes")
    entries = (
        RuntimeClosureEntry(
            path=executable,
            content_hash=executable_hash,
            role="executable",
            **provenance("probes/runtime-closure.json", "fake-runtime-closure-probe"),
        ),
        RuntimeClosureEntry(
            path="/opt/fake/lib/libsolver.so",
            content_hash=library_hash,
            role="library",
            **provenance("probes/runtime-closure.json", "fake-runtime-closure-probe"),
        ),
    )
    return RuntimeClosure(
        entries=entries,
        closure_hash=runtime_closure_hash(entries),
        **provenance("probes/runtime-closure.json", "fake-runtime-closure-probe"),
    )


def probe_solver(
    image: str,
    configuration: FakeProbeConfiguration = FakeProbeConfiguration(),
) -> ResolvedSolver:
    closure = resolve_runtime_closure(image, FAKE_SOLVER_PATH)
    return ResolvedSolver(
        name="fake-solver",
        reported_version=configuration.solver_version,
        executable_path=FAKE_SOLVER_PATH,
        executable_hash=closure.entries[0].content_hash,
        platform_image_manifest_digest=FAKE_IMAGE_DIGEST,
        runtime_closure=closure,
        driver=Unavailable.with_value(
            DriverIdentity(
                name="fake-smt2-driver",
                bundle_hash=fake_hash("fake-smt2-driver-v1"),
                **provenance("probes/driver.json", "fake-driver-probe"),
            )
        ),
        version_probe_stdout=f"fake-solver {configuration.solver_version}\n",
        version_probe_stderr="",
        **provenance("probes/solver.json", "fake-solver-probe"),
    )


@dataclass(frozen=True)
class FakeLaunchRecord:
    argv: tuple[str, ...]
    cwd: str | None
    exit_status: int
    stdout: bytes
    stderr: bytes


class FakeLaunchShim:
    """An argv-preserving launch shim that records each child result."""

    def __init__(self) -> None:
        self.records: list[FakeLaunchRecord] = []

    def launch(
        self,
        argv: Sequence[str],
        *,
        cwd: str | Path | None = None,
        environment: Mapping[str, str] | None = None,
        timeout_seconds: float = 5,
    ) -> FakeLaunchRecord:
        if not argv or any(not argument for argument in argv):
            raise ValueError("launch argv must contain nonempty arguments")
        result = subprocess.run(
            list(argv),
            cwd=cwd,
            env=dict(environment) if environment is not None else None,
            timeout=timeout_seconds,
            check=False,
            capture_output=True,
        )
        record = FakeLaunchRecord(
            argv=tuple(argv),
            cwd=str(cwd) if cwd is not None else None,
            exit_status=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
        )
        self.records.append(record)
        return record
