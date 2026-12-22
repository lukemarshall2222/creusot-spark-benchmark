from __future__ import annotations

import subprocess
from uuid import uuid4

import pytest

from scbench.core import Hash
from scbench.corpus.models import ConfigurationVersionReference
from scbench.run.models import ExecutionPlan, ExecutionStage, WorkerExecutionId
from scbench.worker.approved_launcher import (
    ApprovedLaunchPolicy,
    ApprovedOCILauncher,
    ApprovedPlan,
    ApprovedStage,
)
from scbench.worker.models import WorkerStatus

IMAGE_DIGEST = "a" * 64


def plan(argv: tuple[str, ...] = ("gnatprove", "--version")) -> ExecutionPlan:
    return ExecutionPlan.create(
        request_id=uuid4(),
        worker_execution_id=WorkerExecutionId(uuid4()),
        assigned_worker_identity="spiffe://scbench/worker",
        configuration=ConfigurationVersionReference(
            version="task4", content_hash=Hash.from_hex("b" * 64)
        ),
        platform="linux/arm64",
        image_manifest_digest=Hash.from_hex(IMAGE_DIGEST),
        stages=(ExecutionStage(stage_id="probe", argv=argv),),
        tracer="none",
        network_allowed=False,
    )


def policy(value: ExecutionPlan) -> ApprovedLaunchPolicy:
    return ApprovedLaunchPolicy(
        plans=(
            ApprovedPlan(
                plan_hash=value.plan_hash.hex,
                image_manifest_digest=IMAGE_DIGEST,
                image_reference=f"localhost/scbench-gnatprove@sha256:{IMAGE_DIGEST}",
                stages=(ApprovedStage(stage_id="probe", argv=("gnatprove", "--version")),),
            ),
        )
    )


def test_launcher_rejects_command_change_even_with_approved_image(tmp_path) -> None:
    approved = plan()
    changed = plan(("gnatprove", "--help"))
    launcher = ApprovedOCILauncher(policy=policy(approved), object_root=tmp_path)

    with pytest.raises(ValueError, match="plan hash absent"):
        launcher(changed)


def test_launcher_uses_no_shell_network_or_privilege_and_hashes_output(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    approved = plan()
    observed: list[str] = []

    def run(argv, **kwargs):
        observed.extend(argv)
        assert kwargs["check"] is False
        assert kwargs["capture_output"] is True
        return subprocess.CompletedProcess(argv, 0, b"FSF 16.2.0\n", b"")

    monkeypatch.setattr(subprocess, "run", run)
    result = ApprovedOCILauncher(policy=policy(approved), object_root=tmp_path)(approved)

    assert result.status == WorkerStatus.SUCCEEDED
    assert "--network=none" in observed
    assert "--read-only" in observed
    assert "--security-opt=no-new-privileges" in observed
    entrypoint = observed.index("--entrypoint")
    assert observed[entrypoint + 1] == "gnatprove"
    assert observed[-1] == "--version"
    assert observed[-2].endswith(f"@sha256:{IMAGE_DIGEST}")
    assert {item.role for item in result.output_objects} == {"process-stdout", "process-stderr"}
