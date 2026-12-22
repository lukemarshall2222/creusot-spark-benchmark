from __future__ import annotations

import os
from pathlib import Path

import pytest

from scbench.controller import (
    PathPortabilityService,
    PortableSourceFile,
    build_portable_snapshot,
    verify_portable_snapshot_round_trip,
)
from tests.task35_helpers import FakeAuthenticatedWorkerHarness
from tests.unit.test_config import configuration_data
from scbench.config import ExperimentConfiguration


def _rules():
    return ExperimentConfiguration.model_validate(
        configuration_data()
    ).controller.path_portability


def test_path_fixture_reports_every_collision_and_portability_violation() -> None:
    service = PathPortabilityService(_rules())
    decomposed = "src/cafe\u0301.rs"
    composed = "SRC/CAFÉ.RS"
    paths = (
        "src/Main.rs",
        "SRC/main.RS",
        decomposed,
        composed,
        "/absolute.rs",
        "a\\b.rs",
        "a/../escape.rs",
        "a//empty.rs",
        "lost+found/object",
    )

    result = service.validate(paths)

    assert not result.valid
    by_code = {violation.code for violation in result.violations}
    assert {
        "portable-path-collision",
        "path-absolute",
        "path-backslash",
        "path-traversal-segment",
        "path-empty-segment",
        "linux-incompatible-name",
    } <= by_code
    collisions = [item for item in result.violations if item.code == "portable-path-collision"]
    assert {item.path for item in collisions} == {
        "src/Main.rs", "SRC/main.RS", decomposed, composed
    }
    assert all(service.canonical_key(item.path) and item.counterparts for item in collisions)


def test_binary_unicode_executable_controller_filesystem_worker_round_trip(tmp_path: Path) -> None:
    files = (
        PortableSourceFile(
            original_path="src/cafe\u0301.bin",
            content=bytes(range(256)) + b"\x00\xff",
        ),
        PortableSourceFile(
            original_path="scripts/Run-Ünicode",
            content=b"#!/bin/sh\nprintf '\\303\\251'\n",
            executable=True,
        ),
    )
    snapshot = build_portable_snapshot(files, _rules())
    materialized = tmp_path / "controller-filesystem"
    for item in snapshot.files:
        destination = materialized / Path(item.original_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(item.content)
        destination.chmod(0o755 if item.executable else 0o644)

    returned = tuple(
        PortableSourceFile(
            original_path=entry.original_path,
            content=(materialized / Path(entry.original_path)).read_bytes(),
            executable=os.access(materialized / Path(entry.original_path), os.X_OK),
        )
        for entry in snapshot.manifest.entries
    )
    filesystem_result = verify_portable_snapshot_round_trip(
        snapshot.manifest, returned, _rules()
    )
    assert filesystem_result.valid

    transfer_bytes = snapshot.manifest.canonical_bytes() + b"\0" + b"".join(
        item.content for item in snapshot.files
    )
    worker = FakeAuthenticatedWorkerHarness(terminal=True, output=transfer_bytes)
    client, response = worker.dispatch()
    evidence = client.retrieve_and_verify_evidence(worker.execution_plan)

    assert response.status.value == "succeeded"
    assert evidence.accepted and evidence.accepted_object_ids == ("task35-output",)
    assert verify_portable_snapshot_round_trip(
        snapshot.manifest, returned, _rules()
    ).valid
    assert [entry.original_path for entry in snapshot.manifest.entries] == [
        "scripts/Run-Ünicode", "src/cafe\u0301.bin"
    ]
    assert next(item for item in returned if item.executable).content.startswith(b"#!")
