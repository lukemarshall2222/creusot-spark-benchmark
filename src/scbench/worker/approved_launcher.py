"""Fail-closed OCI launcher for pre-approved immutable scientific plans."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import urllib.parse
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, canonical_payload_bytes
from scbench.run.models import ExecutionPlan, MountPlan
from scbench.worker.models import OutputObject, WorkerObservationEvidence, WorkerStatus
from scbench.worker.service import WorkerLaunchResult


class ApprovedStage(StrictModel):
    stage_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str] = Field(default_factory=dict)
    mounts: tuple[MountPlan, ...] = ()


class ApprovedPlan(StrictModel):
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_manifest_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_reference: str = Field(pattern=r"^.+@sha256:[0-9a-f]{64}$")
    platform: Literal["linux/arm64"] = "linux/arm64"
    stages: tuple[ApprovedStage, ...] = Field(min_length=1)
    timeout_seconds: int = Field(default=300, ge=1, le=3600)

    @model_validator(mode="after")
    def image_reference_matches(self) -> Self:
        if not self.image_reference.endswith(f"@sha256:{self.image_manifest_digest}"):
            raise ValueError("approved image reference and manifest digest differ")
        return self


class ApprovedLaunchPolicy(StrictModel):
    schema_version: Literal["worker-approved-launch-policy-v1"] = "worker-approved-launch-policy-v1"
    plans: tuple[ApprovedPlan, ...] = Field(min_length=1)
    policy_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def verify_identity(self) -> Self:
        hashes = [item.plan_hash for item in self.plans]
        if len(hashes) != len(set(hashes)):
            raise ValueError("approved plan hashes must be unique")
        payload = canonical_payload_bytes(self.model_dump(mode="json", exclude={"policy_sha256"}))
        expected = hashlib.sha256(payload).hexdigest()
        if self.policy_sha256 is not None and self.policy_sha256 != expected:
            raise ValueError("approved launch policy hash mismatch")
        object.__setattr__(self, "policy_sha256", expected)
        return self

    def plan(self, plan_hash: str) -> ApprovedPlan | None:
        return next((item for item in self.plans if item.plan_hash == plan_hash), None)


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, *, timeout: float) -> None:
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def connect(self) -> None:
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(self.timeout)
        connection.connect(self.socket_path)
        self.sock = connection


class PodmanAPIClient:
    """Small Docker-compatible Podman client used by the containerized worker."""

    def __init__(self, socket_path: str, *, timeout_seconds: int) -> None:
        self.socket_path = socket_path
        self.timeout_seconds = timeout_seconds

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> bytes:
        connection = _UnixHTTPConnection(
            self.socket_path,
            timeout=self.timeout_seconds if timeout is None else timeout,
        )
        body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json"} if body is not None else {}
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            result = response.read()
        finally:
            connection.close()
        if response.status >= 400:
            detail = result.decode("utf-8", errors="replace")[:1000]
            raise RuntimeError(f"Podman API {method} {path} failed ({response.status}): {detail}")
        return result

    def inspect_digest(self, image_reference: str) -> Hash:
        encoded = urllib.parse.quote(image_reference, safe="")
        payload = json.loads(self._request("GET", f"/v1.44/images/{encoded}/json"))
        expected = image_reference.rsplit("@sha256:", 1)[-1]
        repo_digests = tuple(str(item) for item in payload.get("RepoDigests", ()))
        if not any(item.endswith(f"@sha256:{expected}") for item in repo_digests):
            raise ValueError("Podman image inspection did not return the approved manifest digest")
        return Hash.from_hex(expected)

    def run(
        self,
        *,
        image: str,
        argv: tuple[str, ...],
        environment: dict[str, str],
        workspace: Path,
        platform: str,
        plan_hash: str,
        stage_id: str,
    ) -> tuple[int | None, bool, bytes, bytes]:
        name = f"scbench-{plan_hash[:12]}-{hashlib.sha256(stage_id.encode()).hexdigest()[:8]}"
        encoded_name = urllib.parse.quote(name, safe="")
        create = {
            "Image": image,
            "Entrypoint": [argv[0]],
            "Cmd": list(argv[1:]),
            "WorkingDir": "/work",
            "Env": [f"{key}={value}" for key, value in sorted(environment.items())],
            "Labels": {"org.scbench.execution-plan": plan_hash, "org.scbench.stage": stage_id},
            "HostConfig": {
                "NetworkMode": "none",
                "ReadonlyRootfs": True,
                "SecurityOpt": ["no-new-privileges"],
                "Binds": [f"{workspace}:/work:rw,rprivate,rbind"],
            },
        }
        query = urllib.parse.urlencode({"name": name, "platform": platform})
        identifier = ""
        timed_out = False
        try:
            created = json.loads(self._request("POST", f"/v1.44/containers/create?{query}", payload=create))
            identifier = str(created["Id"])
            try:
                self._request("POST", f"/v1.44/containers/{identifier}/start")
            except RuntimeError as error:
                return 127, False, b"", str(error).encode("utf-8", errors="replace")
            try:
                waited = json.loads(
                    self._request(
                        "POST",
                        f"/v1.44/containers/{identifier}/wait?condition=not-running",
                        timeout=float(self.timeout_seconds),
                    )
                )
                returncode: int | None = int(waited["StatusCode"])
            except TimeoutError:
                timed_out = True
                returncode = None
                self._request("POST", f"/v1.44/containers/{identifier}/kill?signal=KILL")
            stdout = self._logs(identifier, stdout=True)
            stderr = self._logs(identifier, stdout=False)
            return returncode, timed_out, stdout, stderr
        finally:
            if identifier:
                try:
                    self._request("DELETE", f"/v1.44/containers/{identifier}?force=true&v=true")
                except RuntimeError:
                    pass
            else:
                try:
                    self._request("DELETE", f"/v1.44/containers/{encoded_name}?force=true&v=true")
                except RuntimeError:
                    pass

    def _logs(self, identifier: str, *, stdout: bool) -> bytes:
        query = urllib.parse.urlencode(
            {"stdout": str(stdout).lower(), "stderr": str(not stdout).lower(), "timestamps": "false"}
        )
        payload = self._request("GET", f"/v1.44/containers/{identifier}/logs?{query}")
        return _decode_multiplexed_stream(payload)


def _decode_multiplexed_stream(payload: bytes) -> bytes:
    """Decode Docker's eight-byte stream frames, or return Podman's plain logs."""

    position = 0
    decoded = bytearray()
    while position + 8 <= len(payload) and payload[position] in {0, 1, 2, 3}:
        size = int.from_bytes(payload[position + 4 : position + 8], "big")
        end = position + 8 + size
        if end > len(payload):
            return payload
        decoded.extend(payload[position + 8 : end])
        position = end
    return bytes(decoded) if position == len(payload) and position else payload


def inspect_oci_image_digest(runtime: str, image_reference: str) -> Hash:
    if runtime.startswith("podman-api://"):
        socket_path = runtime.removeprefix("podman-api://")
        return PodmanAPIClient(socket_path, timeout_seconds=30).inspect_digest(image_reference)
    completed = subprocess.run(
        [runtime, "image", "inspect", image_reference, "--format", "{{.Digest}}"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    observed = completed.stdout.strip()
    if completed.returncode != 0 or not observed.startswith("sha256:"):
        return Hash.from_hex("0" * 64)
    return Hash.from_hex(observed.removeprefix("sha256:"))


class ApprovedOCILauncher:
    """Run exact pre-approved stages in exact immutable OCI images.

    The launcher verifies content-addressed inputs, copies them to a fresh
    per-plan workspace, disables networking, and archives process output plus
    workspace artifacts in the worker object store.
    """

    def __init__(
        self,
        *,
        policy: ApprovedLaunchPolicy,
        object_root: Path,
        runtime: str = "podman",
        timeout_seconds: int = 300,
    ) -> None:
        self.policy = policy
        self.object_root = object_root
        self.runtime = runtime
        self.timeout_seconds = timeout_seconds

    def __call__(self, plan: ExecutionPlan) -> WorkerLaunchResult:
        if not plan.verify_hash():
            raise ValueError("launcher rejected invalid Execution Plan hash")
        approved = self.policy.plan(plan.plan_hash.hex)
        if approved is None:
            raise ValueError("launcher rejected plan hash absent from immutable allowlist")
        if plan.network_allowed:
            raise ValueError("real-tool capability plans must be network isolated")
        if plan.platform != approved.platform or plan.image_manifest_digest.hex != approved.image_manifest_digest:
            raise ValueError("launcher rejected image/platform identity mismatch")
        observed = tuple(
            ApprovedStage(
                stage_id=item.stage_id,
                argv=item.argv,
                environment=item.environment,
                mounts=item.mounts,
            )
            for item in plan.stages
        )
        if observed != approved.stages:
            raise ValueError("launcher rejected stage command, environment, or mount mismatch")
        undeclared_environment = {
            name for stage in plan.stages for name in stage.environment
            if name not in plan.environment_allowlist
        }
        if undeclared_environment:
            raise ValueError("launcher rejected environment keys absent from the plan allowlist")

        workspace = self._prepare_workspace(plan)
        output_objects: list[OutputObject] = []
        stage_observations: list[dict[str, object]] = []
        terminal = WorkerStatus.SUCCEEDED
        timeout = min(self.timeout_seconds, approved.timeout_seconds)
        api = (
            PodmanAPIClient(self.runtime.removeprefix("podman-api://"), timeout_seconds=timeout)
            if self.runtime.startswith("podman-api://")
            else None
        )
        for stage in plan.stages:
            environment = dict(stage.environment)
            if api is not None:
                returncode, timed_out, stdout, stderr = api.run(
                    image=approved.image_reference,
                    argv=stage.argv,
                    environment=environment,
                    workspace=workspace,
                    platform=plan.platform,
                    plan_hash=plan.plan_hash.hex,
                    stage_id=stage.stage_id,
                )
            else:
                command = [
                    self.runtime,
                    "run",
                    "--rm",
                    "--network=none",
                    "--read-only",
                    "--security-opt=no-new-privileges",
                    "--platform",
                    plan.platform,
                    "--workdir",
                    "/work",
                    "--volume",
                    f"{workspace}:/work:rw",
                ]
                for name, value in sorted(environment.items()):
                    command.extend(("--env", f"{name}={value}"))
                command.extend(("--entrypoint", stage.argv[0], approved.image_reference, *stage.argv[1:]))
                try:
                    completed = subprocess.run(
                        command,
                        check=False,
                        capture_output=True,
                        timeout=timeout,
                        env={"PATH": os.environ.get("PATH", "")},
                    )
                    stdout = completed.stdout
                    stderr = completed.stderr
                    returncode = completed.returncode
                    timed_out = False
                except subprocess.TimeoutExpired as error:
                    stdout = error.stdout or b""
                    stderr = error.stderr or b""
                    returncode = None
                    timed_out = True
            if timed_out or returncode != 0:
                terminal = WorkerStatus.FAILED
            stdout_object = self._store(f"{stage.stage_id}-stdout", "process-stdout", stdout)
            stderr_object = self._store(f"{stage.stage_id}-stderr", "process-stderr", stderr)
            output_objects.extend((stdout_object, stderr_object))
            stage_observations.append(
                {
                    "stage_id": stage.stage_id,
                    "argv": list(stage.argv),
                    "returncode": returncode,
                    "timed_out": timed_out,
                    "stdout_sha256": stdout_object.content_hash.hex,
                    "stderr_sha256": stderr_object.content_hash.hex,
                }
            )
            if terminal == WorkerStatus.FAILED:
                break
        output_objects.extend(self._archive_workspace(workspace))
        return WorkerLaunchResult(
            status=terminal,
            output_objects=tuple(output_objects),
            observations=WorkerObservationEvidence(
                hardware={"platform": plan.platform, "runtime": self.runtime},
                resource_limits={"launcher_timeout_seconds": timeout},
                gates=tuple(stage_observations),
            ),
        )

    def _prepare_workspace(self, plan: ExecutionPlan) -> Path:
        input_refs = {item.object_id: item for item in plan.input_objects}
        workspace = self.object_root / "executions" / plan.plan_hash.hex
        if workspace.exists():
            shutil.rmtree(workspace)
        workspace.mkdir(parents=True)
        targets: dict[str, str] = {}
        for stage in plan.stages:
            for mount in stage.mounts:
                if not mount.read_only or mount.source not in input_refs:
                    raise ValueError("launcher rejected mount not backed by a declared read-only input")
                target = PurePosixPath(mount.target)
                if not target.is_absolute() or target.parts[:2] != ("/", "work") or ".." in target.parts:
                    raise ValueError("launcher accepts input targets only below /work")
                relative = Path(*target.parts[2:])
                if not relative.parts:
                    raise ValueError("launcher cannot replace the workspace root with an input")
                previous = targets.get(relative.as_posix())
                if previous is not None and previous != mount.source:
                    raise ValueError("launcher rejected conflicting input targets")
                targets[relative.as_posix()] = mount.source
        for relative, object_id in sorted(targets.items()):
            source = self.object_root / "inputs" / object_id
            if not source.is_file():
                raise ValueError(f"launcher input object is unavailable: {object_id}")
            reference = input_refs[object_id]
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            if digest != reference.content_hash.hex:
                raise ValueError(f"launcher input object hash changed after preflight: {object_id}")
            destination = workspace / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        return workspace

    def _archive_workspace(self, workspace: Path) -> tuple[OutputObject, ...]:
        values = []
        for path in sorted(item for item in workspace.rglob("*") if item.is_file()):
            relative = path.relative_to(workspace).as_posix()
            if relative.startswith((
                "target/",
                "vendor/creusot-std/src/",
                "vendor/creusot-std-proc/src/",
                "vendor/pearlite-syn/src/",
            )):
                continue
            values.append(self._store(f"workspace-{hashlib.sha256(relative.encode()).hexdigest()[:16]}", f"workspace-artifact:{relative}", path.read_bytes()))
        return tuple(values)

    def _store(self, object_id: str, role: str, payload: bytes) -> OutputObject:
        digest = hashlib.sha256(payload).hexdigest()
        destination = self.object_root / "sha256" / digest
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise ValueError("worker object cache content mismatch")
        if not destination.exists():
            temporary = destination.with_name(f".{digest}.tmp")
            temporary.write_bytes(payload)
            os.replace(temporary, destination)
        return OutputObject(
            object_id=object_id,
            role=role,
            content_hash=Hash.from_hex(digest),
            byte_size=len(payload),
        )


def load_approved_launch_policy(path: Path) -> ApprovedLaunchPolicy:
    payload = path.read_bytes()
    decoded = json.loads(payload)
    if canonical_payload_bytes(decoded) != payload:
        raise ValueError("approved launch policy must be canonical JSON")
    return ApprovedLaunchPolicy.model_validate(decoded)
