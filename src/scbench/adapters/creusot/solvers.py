"""Creusot Why3 configuration Solver resolution and independent sweep plans."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Mapping, Sequence

from scbench.adapters.creusot.common import provenance
from scbench.adapters.creusot.strategy import ControlledCreusotSettings, plan_controlled_strategy
from scbench.adapters.evidence import ResolvedSolver, RuntimeClosure, RuntimeClosureEntry
from scbench.adapters.protocol import CapabilityReport, ControlledStrategyModeKind, ProcessPlan
from scbench.core import Hash, Unavailable
from scbench.solvers.resolve import resolve_binary_in_namespace, runtime_closure_hash


class SolverConfigurationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Why3SolverDefinition:
    name: str
    executable_path: str
    driver: str | None
    version_probe: tuple[str, ...]
    runtime_paths: tuple[tuple[str, str], ...] = ()


def parse_why3_configuration(payload: str) -> dict[str, Why3SolverDefinition]:
    result: dict[str, Why3SolverDefinition] = {}
    for number, chunk in enumerate(re.split(r"(?m)^\s*\[prover\]\s*$", payload)[1:], 1):
        fields: dict[str, str] = {}
        for line in chunk.splitlines():
            if re.match(r"\s*\[", line):
                break
            match = re.match(r'\s*(name|command|driver)\s*=\s*"?(.*?)"?\s*$', line)
            if match:
                fields[match.group(1)] = match.group(2).rstrip('"')
        if not fields.get("name") or not fields.get("command"):
            raise SolverConfigurationError(f"prover section {number} lacks name or command")
        command = fields["command"]
        executable = re.match(r'\s*(?:"([^"]+)"|([^\s]+))', command)
        assert executable is not None
        path = executable.group(1) or executable.group(2)
        if not PurePosixPath(path).is_absolute():
            raise SolverConfigurationError(f"Solver {fields['name']!r} command is not an absolute path")
        if fields["name"] in result:
            raise SolverConfigurationError(f"duplicate Solver {fields['name']!r}")
        result[fields["name"]] = Why3SolverDefinition(
            fields["name"], path, fields.get("driver"), (path, "--version")
        )
    return result


def _host_path(root: Path, container_path: str) -> Path:
    pure = PurePosixPath(container_path)
    candidate = (root / Path(*pure.parts[1:])).resolve(strict=True)
    try:
        candidate.relative_to(root.resolve(strict=True))
    except ValueError as error:
        raise SolverConfigurationError(f"runtime path {container_path!r} escapes image namespace") from error
    return candidate


def _hash(path: Path) -> Hash:
    return Hash.from_hex(hashlib.sha256(path.read_bytes()).hexdigest())


def probe_solver(
    definition: Why3SolverDefinition,
    *,
    namespace_root: str | Path,
    image_manifest_digest: Hash,
    timeout_ms: int = 5_000,
) -> ResolvedSolver:
    binary = resolve_binary_in_namespace(
        namespace_root=namespace_root,
        configured_path=definition.executable_path,
        version_probe=definition.version_probe,
        timeout_ms=timeout_ms,
    )
    entries = [RuntimeClosureEntry(
        path=binary.resolved_path, content_hash=binary.executable_hash, role="executable",
        **provenance("probes/creusot-solvers.json", "runtime-closure"),
    )]
    for path, role in definition.runtime_paths:
        if role not in {"launcher", "interpreter", "library", "runtime", "package-file"}:
            raise SolverConfigurationError(f"unsupported closure role {role!r}")
        entries.append(RuntimeClosureEntry(
            path=path, content_hash=_hash(_host_path(Path(namespace_root), path)), role=role,
            **provenance("probes/creusot-solvers.json", "runtime-closure"),
        ))
    closure = RuntimeClosure(
        entries=tuple(entries), closure_hash=runtime_closure_hash(entries),
        **provenance("probes/creusot-solvers.json", "runtime-closure"),
    )
    return ResolvedSolver(
        name=definition.name, reported_version=binary.reported_version,
        executable_path=binary.resolved_path, executable_hash=binary.executable_hash,
        platform_image_manifest_digest=image_manifest_digest, runtime_closure=closure,
        driver=Unavailable.unavailable("driver-bundle-not-supplied", definition.driver or "no driver declared"),
        version_probe_stdout=binary.version_probe_stdout,
        version_probe_stderr=binary.version_probe_stderr,
        **provenance("probes/creusot-solvers.json", "solver-probe"),
    )


def probe_configured_solvers(
    names: Sequence[str],
    configuration: Mapping[str, Why3SolverDefinition],
    *,
    namespace_root: str | Path,
    image_manifest_digest: Hash,
) -> tuple[ResolvedSolver, ...]:
    missing = [name for name in names if name not in configuration]
    if missing:
        raise SolverConfigurationError(f"Solvers absent from Creusot Why3 configuration: {', '.join(missing)}")
    return tuple(
        probe_solver(configuration[name], namespace_root=namespace_root, image_manifest_digest=image_manifest_digest)
        for name in names
    )


def plan_solver_sweep(
    solvers: Sequence[str],
    *,
    mode: ControlledStrategyModeKind,
    time_seconds,
    capabilities: CapabilityReport,
    pilot_run: bool = False,
) -> tuple[ProcessPlan, ...]:
    if not solvers:
        raise ValueError("Solver sweep requires at least one Solver")
    plans: list[ProcessPlan] = []
    for index, solver in enumerate(solvers):
        controlled = plan_controlled_strategy(
            mode, ControlledCreusotSettings(solver=solver, time_seconds=time_seconds),
            capabilities, pilot_run=pilot_run,
        )
        plans.append(controlled.model_copy(update={"plan_id": f"creusot-sweep-{index:03d}-{solver}"}))
    return tuple(plans)
