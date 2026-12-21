"""GNATprove prover-alias and runtime-closure probes."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Mapping, Sequence

from scbench.adapters.evidence import ResolvedSolver, RuntimeClosure, RuntimeClosureEntry
from scbench.adapters.gnatprove.common import provenance
from scbench.core import Hash, Unavailable
from scbench.solvers.resolve import ResolvedBinary, resolve_binary_in_namespace, runtime_closure_hash


class ProverAliasError(ValueError):
    """A prover alias cannot be resolved without guessing."""


@dataclass(frozen=True, slots=True)
class ProverDefinition:
    alias: str
    executable_path: str
    version_probe: tuple[str, ...]
    driver_name: str | None = None
    builtin: bool = False
    runtime_paths: tuple[tuple[str, str], ...] = ()


def _first_command_word(command: str) -> str:
    match = re.match(r'\s*(?:"(?P<quoted>[^"]+)"|(?P<plain>[^\s]+))', command)
    if not match:
        raise ProverAliasError("configured prover command is empty")
    return match.group("quoted") or match.group("plain")


def configured_aliases_from_why3_conf(payload: str) -> dict[str, ProverDefinition]:
    """Read prover aliases from an explicitly supplied Why3 configuration.

    Why3 permits repeated ``[prover]`` sections, so ``configparser`` is not used.
    Only fields needed for identity resolution are interpreted.
    """

    aliases: dict[str, ProverDefinition] = {}
    chunks = re.split(r"(?m)^\s*\[prover\]\s*$", payload)[1:]
    for index, chunk in enumerate(chunks):
        fields: dict[str, str] = {}
        for line in chunk.splitlines():
            if re.match(r"\s*\[", line):
                break
            match = re.match(r'\s*(name|command|driver)\s*=\s*"?(.*?)"?\s*$', line)
            if match:
                fields[match.group(1)] = match.group(2).rstrip('"')
        name = fields.get("name")
        command = fields.get("command")
        if not name or not command:
            raise ProverAliasError(f"prover section {index + 1} lacks name or command")
        executable = _first_command_word(command)
        if not PurePosixPath(executable).is_absolute():
            raise ProverAliasError(f"configured prover alias {name!r} does not use an absolute executable path")
        if name in aliases:
            raise ProverAliasError(f"configured prover alias {name!r} is duplicated")
        aliases[name] = ProverDefinition(
            alias=name,
            executable_path=executable,
            version_probe=(executable, "--version"),
            driver_name=fields.get("driver"),
            builtin=False,
        )
    return aliases


def resolve_prover_definition(
    alias: str,
    *,
    builtins: Mapping[str, ProverDefinition],
    configured: Mapping[str, ProverDefinition],
) -> ProverDefinition:
    """Resolve names with GNATprove's built-in precedence.

    A configured alias cannot replace a built-in alias.  Controlled conditions
    should therefore use a dedicated, non-colliding alias and prove its target
    in the pinned image fixture.
    """

    if alias in builtins:
        return builtins[alias]
    if alias in configured:
        return configured[alias]
    raise ProverAliasError(f"prover alias {alias!r} is not a built-in and is absent from the explicit Why3 configuration")


def reject_home_why3_configuration(path: str) -> None:
    pure = PurePosixPath(path)
    text = pure.as_posix()
    if not pure.is_absolute():
        raise ProverAliasError("--why3-conf must use an explicit absolute path inside the container")
    if text.startswith("/home/") or text in {"~/.why3.conf", "/root/.why3.conf"} or "/.config/why3" in text:
        raise ProverAliasError("home-directory Why3 configuration is forbidden")


def _host_path(namespace_root: Path, container_path: str) -> Path:
    pure = PurePosixPath(container_path)
    relative = Path(*pure.parts[1:]) if pure.is_absolute() else Path(*pure.parts)
    candidate = (namespace_root / relative).resolve(strict=True)
    root = namespace_root.resolve(strict=True)
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise ProverAliasError(f"runtime closure path {container_path!r} escapes the container namespace") from error
    return candidate


def _hash_file(path: Path) -> Hash:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return Hash.from_hex(digest.hexdigest())


def resolve_alias_binary(
    definition: ProverDefinition,
    *,
    namespace_root: str | Path,
    timeout_ms: int,
) -> ResolvedBinary:
    return resolve_binary_in_namespace(
        namespace_root=namespace_root,
        configured_path=definition.executable_path,
        version_probe=definition.version_probe,
        timeout_ms=timeout_ms,
    )


def resolve_runtime_closure(
    definition: ProverDefinition,
    binary: ResolvedBinary,
    *,
    namespace_root: str | Path,
    evidence_path: str = "probes/gnatprove-runtime-closure.json",
) -> RuntimeClosure:
    entries: list[RuntimeClosureEntry] = [
        RuntimeClosureEntry(
            path=binary.resolved_path,
            content_hash=binary.executable_hash,
            role="executable",
            **provenance(evidence_path, "solver-runtime-closure"),
        )
    ]
    for path, role in definition.runtime_paths:
        if role not in {"launcher", "interpreter", "library", "runtime", "package-file"}:
            raise ProverAliasError(f"unsupported runtime closure role {role!r}")
        entries.append(RuntimeClosureEntry(
            path=path,
            content_hash=_hash_file(_host_path(Path(namespace_root), path)),
            role=role,  # type: ignore[arg-type]
            **provenance(evidence_path, "solver-runtime-closure"),
        ))
    return RuntimeClosure(
        entries=tuple(entries),
        closure_hash=runtime_closure_hash(entries),
        **provenance(evidence_path, "solver-runtime-closure"),
    )


def probe_solver_alias(
    definition: ProverDefinition,
    *,
    namespace_root: str | Path,
    image_manifest_digest: Hash,
    timeout_ms: int = 5_000,
) -> ResolvedSolver:
    binary = resolve_alias_binary(definition, namespace_root=namespace_root, timeout_ms=timeout_ms)
    closure = resolve_runtime_closure(definition, binary, namespace_root=namespace_root)
    return ResolvedSolver(
        name=definition.alias,
        reported_version=binary.reported_version,
        executable_path=binary.resolved_path,
        executable_hash=binary.executable_hash,
        platform_image_manifest_digest=image_manifest_digest,
        runtime_closure=closure,
        driver=Unavailable.unavailable("driver-bundle-not-supplied", definition.driver_name or "no driver declared"),
        version_probe_stdout=binary.version_probe_stdout,
        version_probe_stderr=binary.version_probe_stderr,
        **provenance("probes/gnatprove-solver.json", "solver-alias-probe"),
    )


def validate_controlled_alias_target(
    resolved: ResolvedSolver,
    *,
    intended_path: str,
    intended_hash: Hash,
) -> tuple[str, ...]:
    failures: list[str] = []
    if resolved.executable_path != intended_path:
        failures.append(f"resolved path {resolved.executable_path!r} differs from intended path {intended_path!r}")
    if resolved.executable_hash != intended_hash:
        failures.append("resolved executable hash differs from intended controlled binary hash")
    return tuple(failures)
