"""Fail-closed OCI launcher for pre-approved immutable scientific plans."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, canonical_payload_bytes
from scbench.run.models import ExecutionPlan
from scbench.worker.models import OutputObject, WorkerObservationEvidence, WorkerStatus
from scbench.worker.service import WorkerLaunchResult


class ApprovedStage(StrictModel):
    stage_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)


class ApprovedPlan(StrictModel):
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_manifest_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_reference: str = Field(pattern=r"^.+@sha256:[0-9a-f]{64}$")
    platform: Literal["linux/arm64"] = "linux/arm64"
    stages: tuple[ApprovedStage, ...] = Field(min_length=1)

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


class ApprovedOCILauncher:
    """Run only exact pre-approved stages in exact immutable OCI images.

    The launcher never invokes a shell, never enables networking, rejects plan
    mounts, and stores stdout/stderr as content-addressed worker objects.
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
        if any(stage.mounts for stage in plan.stages):
            raise ValueError("approved capability launcher rejects undeclared host mounts")
        observed = tuple(ApprovedStage(stage_id=item.stage_id, argv=item.argv) for item in plan.stages)
        if observed != approved.stages:
            raise ValueError("launcher rejected stage command mismatch")

        image = approved.image_reference
        output_objects: list[OutputObject] = []
        stage_observations: list[dict[str, object]] = []
        terminal = WorkerStatus.SUCCEEDED
        for stage in plan.stages:
            command = [
                self.runtime,
                "run",
                "--rm",
                "--network=none",
                "--read-only",
                "--security-opt=no-new-privileges",
                "--platform",
                plan.platform,
            ]
            for name, value in sorted(stage.environment.items()):
                if name not in plan.environment_allowlist:
                    raise ValueError(f"launcher rejected environment key {name!r}")
                command.extend(("--env", f"{name}={value}"))
            command.extend(("--entrypoint", stage.argv[0], image, *stage.argv[1:]))
            try:
                completed = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    timeout=self.timeout_seconds,
                    env={"PATH": os.environ.get("PATH", "")},
                )
                stdout = completed.stdout
                stderr = completed.stderr
                returncode: int | None = completed.returncode
                timed_out = False
                if completed.returncode != 0:
                    terminal = WorkerStatus.FAILED
            except subprocess.TimeoutExpired as error:
                stdout = error.stdout or b""
                stderr = error.stderr or b""
                returncode = None
                timed_out = True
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
        return WorkerLaunchResult(
            status=terminal,
            output_objects=tuple(output_objects),
            observations=WorkerObservationEvidence(
                hardware={"platform": plan.platform, "runtime": self.runtime},
                resource_limits={"launcher_timeout_seconds": self.timeout_seconds},
                gates=tuple(stage_observations),
            ),
        )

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
