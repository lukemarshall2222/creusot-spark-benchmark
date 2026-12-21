"""Opt-in smoke check; never creates or mutates a Podman machine."""

from __future__ import annotations

import os
import shutil

import pytest

from scbench.worker import PodmanMachineProvider, SubprocessCommandRunner


pytestmark = pytest.mark.containers


def test_configured_podman_machine_inspection() -> None:
    machine = os.environ.get("SCBENCH_PODMAN_MACHINE")
    if not machine or shutil.which("podman") is None:
        pytest.skip(
            "Podman-machine integration not configured: set SCBENCH_PODMAN_MACHINE and install podman"
        )
    inspection = PodmanMachineProvider(SubprocessCommandRunner()).inspect(machine)
    assert inspection.machine_name == machine
    assert inspection.provider_name == "podman-machine"
    assert inspection.provider_version
