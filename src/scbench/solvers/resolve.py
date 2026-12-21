"""Controlled Solver binary and runtime-closure resolution.

Adapters resolve prover aliases inside their image.  This module supplies the
fail-closed filesystem primitive used by concrete adapters and validates the
runtime closure returned through the adapter protocol.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from pydantic import Field

from scbench.adapters.evidence import RuntimeClosure, RuntimeClosureEntry
from scbench.config.models import LauncherPolicy
from scbench.core import Hash, StrictModel, canonical_payload_bytes, content_hash

RUNTIME_CLOSURE_HASH_DOMAIN = "solver-runtime-closure-v1"


class BinaryResolutionReason(StrEnum):
    NOT_CONFIGURED = "not-configured"
    FILE_MISSING = "file-missing"
    NOT_EXECUTABLE = "not-executable"
    NO_VERSION_STRING = "no-version-string"
    PATH_ESCAPES_NAMESPACE = "path-escapes-container-namespace"
    VERSION_QUERY_TIMEOUT = "version-query-timeout"
    VERSION_QUERY_FAILED = "version-query-failed"


class BinaryResolutionError(RuntimeError):
    """A typed probe failure suitable for pre-start refusal evidence."""

    def __init__(
        self,
        reason: BinaryResolutionReason,
        configured_path: str | None,
        detail: str,
    ) -> None:
        super().__init__(detail)
        self.reason = reason
        self.configured_path = configured_path
        self.detail = detail


class ResolvedBinary(StrictModel):
    configured_path: str = Field(min_length=1)
    resolved_path: str = Field(min_length=1)
    reported_version: str = Field(min_length=1)
    executable_hash: Hash
    version_probe_stdout: str
    version_probe_stderr: str


@dataclass(frozen=True, slots=True)
class VersionQueryResult:
    returncode: int
    stdout: bytes
    stderr: bytes


VersionRunner = Callable[[Sequence[str], int], VersionQueryResult]


def _run_version_query(argv: Sequence[str], timeout_ms: int) -> VersionQueryResult:
    result = subprocess.run(
        list(argv),
        check=False,
        capture_output=True,
        timeout=timeout_ms / 1000,
    )
    return VersionQueryResult(result.returncode, result.stdout, result.stderr)


def _hash_file(path: Path) -> Hash:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return Hash.from_hex(digest.hexdigest())


def _container_path(namespace_root: Path, configured_path: str) -> tuple[Path, str]:
    pure = PurePosixPath(configured_path)
    relative = Path(*pure.parts[1:]) if pure.is_absolute() else Path(*pure.parts)
    candidate = namespace_root / relative
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as error:
        raise BinaryResolutionError(
            BinaryResolutionReason.FILE_MISSING,
            configured_path,
            f"configured Solver path {configured_path!r} does not exist",
        ) from error
    root = namespace_root.resolve(strict=True)
    try:
        inside = resolved.relative_to(root)
    except ValueError as error:
        raise BinaryResolutionError(
            BinaryResolutionReason.PATH_ESCAPES_NAMESPACE,
            configured_path,
            f"configured Solver path {configured_path!r} resolves outside the container namespace",
        ) from error
    return resolved, "/" + inside.as_posix()


def resolve_binary_in_namespace(
    *,
    namespace_root: str | Path,
    configured_path: str | None,
    version_probe: Sequence[str],
    timeout_ms: int,
    runner: VersionRunner = _run_version_query,
) -> ResolvedBinary:
    """Follow in-namespace links, query a Solver, and hash its executable bytes."""

    if not configured_path:
        raise BinaryResolutionError(
            BinaryResolutionReason.NOT_CONFIGURED,
            None,
            "no binary is configured for the Solver",
        )
    host_path, resolved_path = _container_path(Path(namespace_root), configured_path)
    mode = host_path.stat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o111 == 0:
        raise BinaryResolutionError(
            BinaryResolutionReason.NOT_EXECUTABLE,
            configured_path,
            f"configured Solver path {configured_path!r} is not an executable regular file",
        )
    if not version_probe:
        raise BinaryResolutionError(
            BinaryResolutionReason.NO_VERSION_STRING,
            configured_path,
            "the Solver has no configured version query",
        )
    argv = (os.fspath(host_path), *tuple(version_probe)[1:])
    try:
        query = runner(argv, timeout_ms)
    except subprocess.TimeoutExpired as error:
        raise BinaryResolutionError(
            BinaryResolutionReason.VERSION_QUERY_TIMEOUT,
            configured_path,
            f"Solver version query exceeded {timeout_ms} ms",
        ) from error
    except OSError as error:
        raise BinaryResolutionError(
            BinaryResolutionReason.VERSION_QUERY_FAILED,
            configured_path,
            f"Solver version query could not execute: {error}",
        ) from error
    stdout = query.stdout.decode("utf-8", errors="replace")
    stderr = query.stderr.decode("utf-8", errors="replace")
    if query.returncode != 0:
        raise BinaryResolutionError(
            BinaryResolutionReason.VERSION_QUERY_FAILED,
            configured_path,
            f"Solver version query exited with status {query.returncode}",
        )
    version = stdout.strip() or stderr.strip()
    if not version:
        raise BinaryResolutionError(
            BinaryResolutionReason.NO_VERSION_STRING,
            configured_path,
            f"Solver at {configured_path!r} reported no version string",
        )
    return ResolvedBinary(
        configured_path=configured_path,
        resolved_path=resolved_path,
        reported_version=version,
        executable_hash=_hash_file(host_path),
        version_probe_stdout=stdout,
        version_probe_stderr=stderr,
    )


def runtime_closure_hash(entries: Sequence[RuntimeClosureEntry]) -> Hash:
    """Hash closure membership, roles, paths, and bytes deterministically."""

    normalized = [
        {
            "path": entry.path,
            "role": entry.role,
            "content_hash": entry.content_hash,
        }
        for entry in sorted(entries, key=lambda value: (value.path, value.role))
    ]
    return Hash.from_hex(
        content_hash(RUNTIME_CLOSURE_HASH_DOMAIN, canonical_payload_bytes(normalized))
    )


def validate_runtime_closure(
    closure: RuntimeClosure,
    *,
    executable_path: str,
    executable_hash: Hash,
    launcher_policy: LauncherPolicy,
) -> tuple[RuntimeClosure, tuple[str, ...]]:
    """Validate completeness/policy and return a canonically hashed closure."""

    errors: list[str] = []
    executable_entries = [
        entry
        for entry in closure.entries
        if entry.role == "executable" and entry.path == executable_path
    ]
    if len(executable_entries) != 1:
        errors.append("runtime closure must contain the resolved executable exactly once")
    elif executable_entries[0].content_hash != executable_hash:
        errors.append("runtime closure executable hash differs from the resolved executable hash")

    launchers = [entry for entry in closure.entries if entry.role == "launcher"]
    interpreters = [entry for entry in closure.entries if entry.role == "interpreter"]
    if launchers and not launcher_policy.allow_launchers:
        errors.append("launcher-based Solvers are prohibited by the configured launcher policy")
    if launchers and launcher_policy.require_complete_interpreter_chain and not interpreters:
        errors.append("launcher runtime closure omits the interpreter chain")
    if launchers and launcher_policy.allowed_launcher_hashes:
        disallowed = [
            entry.path
            for entry in launchers
            if entry.content_hash.hex not in launcher_policy.allowed_launcher_hashes
        ]
        if disallowed:
            errors.append("launcher hashes are not allowlisted: " + ", ".join(sorted(disallowed)))

    digest = runtime_closure_hash(closure.entries)
    return closure.model_copy(update={"closure_hash": digest}), tuple(errors)
