"""Staged OCI execution with a rootless Podman and deterministic fake backend."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Protocol

from pydantic import Field

from scbench.core import Hash, StrictModel, UtcInstant, WallClockTimeMs, canonical_payload_bytes
from scbench.run.models import ExecutionPlan, ExecutionStage, MountPlan


class ExecutionError(RuntimeError):
    """Raised when isolation or runtime prerequisites cannot be enforced."""


def utc_now_ms() -> UtcInstant:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    return UtcInstant(now.replace(microsecond=(now.microsecond // 1_000) * 1_000))


class MaterializedSource(StrictModel):
    commit_hash: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    tree_hash: Hash
    path: str
    file_count: int = Field(ge=0)
    verified: bool


class RuntimeStageRequest(StrictModel):
    execution_id: str = Field(min_length=1)
    stage: ExecutionStage
    image_manifest_digest: Hash
    platform: str = Field(min_length=1)
    cpuset: frozenset[int] | None = None
    network_allowed: bool = False
    environment_allowlist: frozenset[str] = frozenset()
    timeout_ms: int = Field(ge=0)
    working_directory: str


class StageExecutionResult(StrictModel):
    stage_id: str
    started_at: UtcInstant
    ended_at: UtcInstant
    wall_time: WallClockTimeMs
    exit_status: int | None = None
    signal: int | None = None
    timed_out: bool = False
    stdout: bytes = b""
    stderr: bytes = b""
    runtime_id: str | None = None

    @property
    def normal_exit(self) -> bool:
        return not self.timed_out and self.signal is None and self.exit_status == 0


class ExecutionResult(StrictModel):
    execution_id: str
    source: MaterializedSource
    stages: tuple[StageExecutionResult, ...]
    started_at: UtcInstant
    ended_at: UtcInstant
    wall_time: WallClockTimeMs
    timed_out: bool
    abnormal_exit: bool
    staging_root: str
    translation_root: str
    proof_root: str
    test_root: str


class ContainerRuntime(Protocol):
    def ensure_image(self, digest: Hash, target_platform: str) -> None: ...
    def run_stage(self, request: RuntimeStageRequest) -> StageExecutionResult: ...
    def stop_execution(self, execution_id: str) -> None: ...


def _git_object_hash(data: bytes, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    digest.update(f"blob {len(data)}\0".encode("ascii"))
    digest.update(data)
    return digest.hexdigest()


def _tree_digest(root: Path) -> tuple[Hash, int]:
    entries: list[dict[str, object]] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            entries.append({"path": relative, "kind": "symlink", "target": os.readlink(path)})
        elif path.is_file():
            content = path.read_bytes()
            entries.append({
                "path": relative,
                "kind": "file",
                "executable": bool(path.stat().st_mode & 0o111),
                "sha256": hashlib.sha256(content).hexdigest(),
            })
    return Hash.from_hex(hashlib.sha256(canonical_payload_bytes(entries)).hexdigest()), len(entries)


def materialize_commit(repository: str | Path, commit: str, destination_parent: str | Path) -> MaterializedSource:
    """Extract and verify exactly one Git commit, then make the tree read-only."""

    repo = Path(repository).resolve(strict=True)
    full_commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{commit}^{{commit}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    object_format = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--show-object-format"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    listing = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "-z", full_commit],
        check=True,
        capture_output=True,
    ).stdout
    expected: dict[str, tuple[str, str]] = {}
    for item in listing.split(b"\0"):
        if not item:
            continue
        metadata, raw_path = item.split(b"\t", 1)
        mode, kind, object_id = metadata.decode("ascii").split()
        if kind != "blob":
            raise ExecutionError(f"unsupported Git tree entry {kind!r}")
        expected[raw_path.decode("utf-8")] = (mode, object_id)

    parent = Path(destination_parent)
    parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="source-", dir=parent))
    try:
        archive = subprocess.Popen(
            ["git", "-C", str(repo), "archive", "--format=tar", full_commit],
            stdout=subprocess.PIPE,
        )
        assert archive.stdout is not None
        with tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
            for member in tar:
                logical = PurePosixPath(member.name)
                if logical.is_absolute() or ".." in logical.parts:
                    raise ExecutionError("Git archive contains an unsafe path")
                tar.extract(member, temporary, filter="data")
        if archive.wait() != 0:
            raise ExecutionError("git archive failed")

        actual_paths: set[str] = set()
        for relative, (mode, object_id) in expected.items():
            path = temporary.joinpath(*PurePosixPath(relative).parts)
            actual_paths.add(relative)
            if mode == "120000":
                if not path.is_symlink():
                    raise ExecutionError(f"materialized entry is not the committed symlink: {relative}")
                target = os.readlink(path)
                resolved = (path.parent / target).resolve(strict=False)
                try:
                    resolved.relative_to(temporary.resolve())
                except ValueError as error:
                    raise ExecutionError(f"source symlink escapes committed tree: {relative}") from error
                data = target.encode("utf-8")
            else:
                if not path.is_file() or path.is_symlink():
                    raise ExecutionError(f"materialized entry is not the committed file: {relative}")
                data = path.read_bytes()
            if _git_object_hash(data, object_format) != object_id:
                raise ExecutionError(f"materialized file differs from commit: {relative}")
        observed = {
            path.relative_to(temporary).as_posix()
            for path in temporary.rglob("*")
            if path.is_file() or path.is_symlink()
        }
        if observed != actual_paths:
            raise ExecutionError("materialized tree contains added or missing files")

        tree_hash, count = _tree_digest(temporary)
        final = parent / tree_hash.hex
        if final.exists():
            shutil.rmtree(temporary)
        else:
            os.replace(temporary, final)
            for path in sorted(final.rglob("*"), reverse=True):
                if path.is_symlink():
                    continue
                path.chmod(0o555 if path.is_dir() or (path.stat().st_mode & 0o111) else 0o444)
            final.chmod(0o555)
        return MaterializedSource(
            commit_hash=full_commit,
            tree_hash=tree_hash,
            path=str(final),
            file_count=count,
            verified=True,
        )
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def validate_stage_isolation(stages: Sequence[ExecutionStage]) -> None:
    """Reject mount layouts that let non-proving stages write proof evidence."""

    proof_writers = 0
    for stage in stages:
        stage_name = stage.stage_id.lower()
        for mount in stage.mounts:
            target = mount.target.lower()
            proof_target = "proof" in target or "session" in target or "certificate" in target or "solver-input" in target
            if proof_target and not mount.read_only:
                if "prove" not in stage_name:
                    raise ExecutionError(
                        f"stage {stage.stage_id!r} may not write proof evidence mount {mount.target!r}"
                    )
                proof_writers += 1
            if "source" in target and not mount.read_only:
                raise ExecutionError(f"source mount must be read-only in stage {stage.stage_id!r}")
    if any("prove" in stage.stage_id.lower() for stage in stages) and proof_writers == 0:
        raise ExecutionError("proving stage must be the sole writer of a proof evidence mount")


class PodmanRuntime:
    """Rootless Podman backend.  It never invokes a shell or inherits arbitrary env."""

    def __init__(self, podman: str = "podman", *, host_environment: Mapping[str, str] | None = None) -> None:
        self.podman = podman
        self.host_environment = dict(host_environment or os.environ)
        self._containers: dict[str, set[str]] = {}

    def _base_environment(self) -> dict[str, str]:
        return {key: self.host_environment[key] for key in ("PATH", "HOME", "XDG_RUNTIME_DIR") if key in self.host_environment}

    def ensure_rootless(self) -> None:
        result = subprocess.run(
            [self.podman, "info", "--format", "{{.Host.Security.Rootless}}"],
            env=self._base_environment(), capture_output=True, text=True, check=False,
        )
        if result.returncode != 0 or result.stdout.strip().lower() != "true":
            raise ExecutionError("Podman backend requires a functioning rootless runtime")

    def ensure_image(self, digest: Hash, target_platform: str) -> None:
        self.ensure_rootless()
        reference = f"sha256:{digest.hex}"
        inspect = subprocess.run(
            [self.podman, "image", "inspect", reference, "--format", "{{.Digest}}"],
            env=self._base_environment(), capture_output=True, text=True, check=False,
        )
        if inspect.returncode != 0:
            pull = subprocess.run(
                [self.podman, "pull", "--platform", target_platform, reference],
                env=self._base_environment(), capture_output=True, text=True, check=False,
            )
            if pull.returncode != 0:
                raise ExecutionError(f"platform image {reference} is unavailable: {pull.stderr.strip()}")
            inspect = subprocess.run(
                [self.podman, "image", "inspect", reference, "--format", "{{.Digest}}"],
                env=self._base_environment(), capture_output=True, text=True, check=False,
            )
        reported = inspect.stdout.strip()
        if digest.hex not in reported:
            raise ExecutionError(f"image digest mismatch: expected {digest.hex}, reported {reported or 'missing'}")

    def run_stage(self, request: RuntimeStageRequest) -> StageExecutionResult:
        allowed = request.environment_allowlist
        if set(request.stage.environment) - allowed:
            raise ExecutionError(
                f"stage environment contains non-allowlisted names: {sorted(set(request.stage.environment) - allowed)}"
            )
        name = f"scbench-{request.execution_id}-{request.stage.stage_id}".replace("_", "-")
        command = [self.podman, "run", "--rm", "--name", name, "--network", "none" if not request.network_allowed else "slirp4netns"]
        if request.cpuset:
            command.extend(("--cpuset-cpus", ",".join(str(cpu) for cpu in sorted(request.cpuset))))
        for mount in request.stage.mounts:
            option = f"type=bind,src={mount.source},dst={mount.target}"
            if mount.read_only:
                option += ",ro=true"
            command.extend(("--mount", option))
        for key in sorted(request.stage.environment):
            command.extend(("--env", f"{key}={request.stage.environment[key]}"))
        command.extend(("--workdir", request.working_directory, f"sha256:{request.image_manifest_digest.hex}"))
        command.extend(request.stage.argv)
        started_at = utc_now_ms()
        started_ns = time.monotonic_ns()
        process = subprocess.Popen(
            command,
            env=self._base_environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        self._containers.setdefault(request.execution_id, set()).add(name)
        timed_out = False
        try:
            stdout, stderr = process.communicate(timeout=request.timeout_ms / 1_000)
        except subprocess.TimeoutExpired:
            timed_out = True
            self.stop_execution(request.execution_id)
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                stdout, stderr = process.communicate()
        finally:
            self._containers.get(request.execution_id, set()).discard(name)
        ended_ns = time.monotonic_ns()
        return StageExecutionResult(
            stage_id=request.stage.stage_id,
            started_at=started_at,
            ended_at=utc_now_ms(),
            wall_time=WallClockTimeMs(root=(ended_ns - started_ns) // 1_000_000),
            exit_status=process.returncode if process.returncode is not None and process.returncode >= 0 else None,
            signal=-process.returncode if process.returncode is not None and process.returncode < 0 else None,
            timed_out=timed_out,
            stdout=stdout,
            stderr=stderr,
            runtime_id=name,
        )

    def stop_execution(self, execution_id: str) -> None:
        for name in tuple(self._containers.get(execution_id, ())):
            subprocess.run(
                [self.podman, "kill", "--signal", "KILL", name],
                env=self._base_environment(), capture_output=True, check=False,
            )


@dataclass(frozen=True)
class FakeStageBehavior:
    exit_status: int | None = 0
    signal: int | None = None
    duration_ms: int = 0
    stdout: bytes = b""
    stderr: bytes = b""
    artifacts: Mapping[str, bytes] = field(default_factory=dict)
    callback: Callable[[RuntimeStageRequest], None] | None = None


class FakeContainerRuntime:
    """Deterministic runtime that enforces the same stage/mount contract."""

    def __init__(self, behaviors: Mapping[str, FakeStageBehavior] | None = None, *, available_images: Sequence[Hash] = ()) -> None:
        self.behaviors = dict(behaviors or {})
        self.available_images = {item.hex for item in available_images}
        self.requests: list[RuntimeStageRequest] = []
        self.stopped_executions: list[str] = []

    def ensure_image(self, digest: Hash, target_platform: str) -> None:
        del target_platform
        if self.available_images and digest.hex not in self.available_images:
            raise ExecutionError(f"fake image sha256:{digest.hex} is unavailable")

    def run_stage(self, request: RuntimeStageRequest) -> StageExecutionResult:
        if set(request.stage.environment) - request.environment_allowlist:
            raise ExecutionError("fake runtime rejected non-allowlisted environment")
        self.requests.append(request)
        behavior = self.behaviors.get(request.stage.stage_id, FakeStageBehavior())
        started = utc_now_ms()
        effective_ms = min(behavior.duration_ms, request.timeout_ms)
        for mount in request.stage.mounts:
            if mount.read_only:
                continue
            root = Path(mount.source)
            root.mkdir(parents=True, exist_ok=True)
            for relative, content in behavior.artifacts.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        if behavior.callback is not None:
            behavior.callback(request)
        timed_out = behavior.duration_ms > request.timeout_ms
        if timed_out:
            self.stop_execution(request.execution_id)
        return StageExecutionResult(
            stage_id=request.stage.stage_id,
            started_at=started,
            ended_at=utc_now_ms(),
            wall_time=WallClockTimeMs(root=effective_ms),
            exit_status=None if timed_out or behavior.signal is not None else behavior.exit_status,
            signal=9 if timed_out else behavior.signal,
            timed_out=timed_out,
            stdout=behavior.stdout,
            stderr=behavior.stderr,
            runtime_id=f"fake:{request.stage.stage_id}",
        )

    def stop_execution(self, execution_id: str) -> None:
        self.stopped_executions.append(execution_id)


class ExecutionEngine:
    def __init__(self, runtime: ContainerRuntime) -> None:
        self.runtime = runtime

    def execute(
        self,
        plan: ExecutionPlan,
        *,
        execution_id: str,
        repository: str | Path,
        commit: str,
        workspace: str | Path,
        budget_ms: int,
        network_allowed: bool = False,
        environment_allowlist: frozenset[str] = frozenset(),
        normal_exit_statuses: frozenset[int] = frozenset({0}),
    ) -> ExecutionResult:
        validate_stage_isolation(plan.stages)
        work = Path(workspace)
        work.mkdir(parents=True, exist_ok=True)
        source = materialize_commit(repository, commit, work / "sources")
        staging = work / execution_id
        translation = staging / "translation"
        proof = staging / "proof"
        test = staging / "test"
        home = staging / "home"
        xdg = staging / "xdg"
        cache = staging / "cache"
        for path in (translation, proof, test, home, xdg, cache):
            path.mkdir(parents=True, exist_ok=True)
        self.runtime.ensure_image(plan.image_manifest_digest, plan.platform)

        # Replace symbolic plan mount sources with the execution's isolated roots.
        roots = {
            "source": Path(source.path), "translation": translation, "proof": proof,
            "test": test, "home": home, "xdg": xdg, "cache": cache,
        }
        resolved_stages: list[ExecutionStage] = []
        for stage in plan.stages:
            mounts: list[MountPlan] = []
            for mount in stage.mounts:
                source_path = roots.get(mount.source, Path(mount.source))
                mounts.append(mount.model_copy(update={"source": str(source_path)}))
            resolved_stages.append(stage.model_copy(update={"mounts": tuple(mounts)}))
        validate_stage_isolation(resolved_stages)

        started_at = utc_now_ms()
        started_ns = time.monotonic_ns()
        results: list[StageExecutionResult] = []
        timed_out = False
        abnormal = False
        for stage in resolved_stages:
            elapsed_ms = (time.monotonic_ns() - started_ns) // 1_000_000
            remaining = max(0, budget_ms - elapsed_ms)
            if remaining == 0:
                timed_out = True
                self.runtime.stop_execution(execution_id)
                break
            result = self.runtime.run_stage(RuntimeStageRequest(
                execution_id=execution_id,
                stage=stage,
                image_manifest_digest=plan.image_manifest_digest,
                platform=plan.platform,
                cpuset=plan.cpuset,
                network_allowed=network_allowed,
                environment_allowlist=environment_allowlist,
                timeout_ms=remaining,
                working_directory="/work",
            ))
            results.append(result)
            telemetry = staging / "telemetry"
            telemetry.mkdir(parents=True, exist_ok=True)
            (telemetry / f"{stage.stage_id}.stdout").write_bytes(result.stdout)
            (telemetry / f"{stage.stage_id}.stderr").write_bytes(result.stderr)
            if result.timed_out:
                timed_out = True
                self.runtime.stop_execution(execution_id)
                break
            if result.signal is not None or result.exit_status not in normal_exit_statuses:
                abnormal = True
                self.runtime.stop_execution(execution_id)
                break
        ended_ns = time.monotonic_ns()
        return ExecutionResult(
            execution_id=execution_id,
            source=source,
            stages=tuple(results),
            started_at=started_at,
            ended_at=utc_now_ms(),
            wall_time=WallClockTimeMs(root=(ended_ns - started_ns) // 1_000_000),
            timed_out=timed_out,
            abnormal_exit=abnormal,
            staging_root=str(staging),
            translation_root=str(translation),
            proof_root=str(proof),
            test_root=str(test),
        )
