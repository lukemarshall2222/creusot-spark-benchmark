from __future__ import annotations

import os
from pathlib import Path

import pytest

from scbench.adapters import AdapterRegistry
from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.probes import probe_solver
from scbench.config import ExperimentConfiguration
from scbench.core import ExperimentalCondition, Hash, Tool
from scbench.run.prestart import PreStartContext
from scbench.solvers.identity import solver_identity_failures
from scbench.solvers.resolve import (
    BinaryResolutionError,
    BinaryResolutionReason,
    VersionQueryResult,
    resolve_binary_in_namespace,
)
from scbench.store import InMemoryResultsStore
from tests.run_helpers import configuration_hash, request, run_configuration


def _write_executable(path: Path, payload: bytes = b"solver-bytes") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    path.chmod(0o755)


def test_binary_resolution_follows_in_namespace_symlink_hashes_bytes_and_queries_version(
    tmp_path: Path,
) -> None:
    executable = tmp_path / "opt/solver/bin/real-solver"
    alias = tmp_path / "usr/bin/solver"
    _write_executable(executable)
    alias.parent.mkdir(parents=True)
    alias.symlink_to("../../opt/solver/bin/real-solver")
    calls: list[tuple[tuple[str, ...], int]] = []

    def runner(argv, timeout_ms):
        calls.append((tuple(argv), timeout_ms))
        return VersionQueryResult(0, b"solver 4.2\n", b"")

    resolved = resolve_binary_in_namespace(
        namespace_root=tmp_path,
        configured_path="/usr/bin/solver",
        version_probe=("solver", "--version"),
        timeout_ms=731,
        runner=runner,
    )

    assert resolved.configured_path == "/usr/bin/solver"
    assert resolved.resolved_path == "/opt/solver/bin/real-solver"
    assert resolved.reported_version == "solver 4.2"
    assert resolved.executable_hash.hex == __import__("hashlib").sha256(b"solver-bytes").hexdigest()
    assert calls == [((os.fspath(executable), "--version"), 731)]


@pytest.mark.parametrize(
    ("configured_path", "prepare", "runner", "reason"),
    [
        (None, lambda root: None, lambda argv, timeout: None, BinaryResolutionReason.NOT_CONFIGURED),
        ("/missing", lambda root: None, lambda argv, timeout: None, BinaryResolutionReason.FILE_MISSING),
        (
            "/solver",
            lambda root: (root / "solver").write_bytes(b"x"),
            lambda argv, timeout: None,
            BinaryResolutionReason.NOT_EXECUTABLE,
        ),
        (
            "/solver",
            lambda root: _write_executable(root / "solver"),
            lambda argv, timeout: VersionQueryResult(0, b"", b""),
            BinaryResolutionReason.NO_VERSION_STRING,
        ),
    ],
)
def test_binary_resolution_reports_concrete_failure_and_configured_path(
    tmp_path: Path, configured_path, prepare, runner, reason
) -> None:
    prepare(tmp_path)

    with pytest.raises(BinaryResolutionError) as captured:
        resolve_binary_in_namespace(
            namespace_root=tmp_path,
            configured_path=configured_path,
            version_probe=("solver", "--version"),
            timeout_ms=100,
            runner=runner,
        )

    assert captured.value.reason == reason
    assert captured.value.configured_path == configured_path


def _controlled_fake_configuration() -> ExperimentConfiguration:
    data = run_configuration().model_dump(mode="python")
    data["adapters"]["gnat.fake"] = {
        "tool": Tool.GNATPROVE,
        "tool_version": "1.0",
        "adapter_version": "1.0",
        "package_hash": data["adapters"]["scbench.fake"]["package_hash"],
        "fixture_suite_hash": data["adapters"]["scbench.fake"]["fixture_suite_hash"],
    }
    for entry in data["task_settings"]["task"]["entries"]:
        if entry["condition"] == ExperimentalCondition.CONTROLLED:
            entry["settings"]["solvers"] = ["fake-solver"]
    probed = probe_solver("any-image")
    data["solvers"]["shared_solver_set"]["value"] = [
        {
            "name": probed.name,
            "reported_version": probed.reported_version,
            "executable_hash": probed.executable_hash,
            "runtime_closure_hash": probed.runtime_closure.closure_hash,
            "runtime_closure": [],
            "version_probe": ["fake-solver", "--version"],
            "version_probe_timeout": 1000,
        }
    ]
    return ExperimentConfiguration.model_validate(data)


def _identity_context(configuration: ExperimentConfiguration) -> PreStartContext:
    adapters = AdapterRegistry()
    for tool, adapter_id in (
        (Tool.CREUSOT, "scbench.fake"),
        (Tool.GNATPROVE, "gnat.fake"),
    ):
        adapter = FakeToolAdapter(tool=tool, adapter_id=adapter_id)
        adapters.register(adapter.manifest, adapter)
    return PreStartContext(
        request=request(condition=ExperimentalCondition.CONTROLLED),
        configuration=configuration,
        configuration_hash=configuration_hash(),
        results_store=InMemoryResultsStore(),
        adapter_registry=adapters,
    )


def test_fake_adapters_resolve_both_tools_and_retain_complete_run_record_evidence() -> None:
    context = _identity_context(_controlled_fake_configuration())

    failures = solver_identity_failures(context)

    assert failures == ()
    evidence = context.state["solver_identity_evidence"]
    assert {(entry.tool, entry.solver) for entry in evidence.entries} == {
        (Tool.CREUSOT, "fake-solver"),
        (Tool.GNATPROVE, "fake-solver"),
    }
    for entry in evidence.entries:
        assert entry.resolved_path.value == "/opt/fake/bin/fake-solver"
        assert entry.reported_version.value == "4.2-fake"
        assert entry.executable_hash.state == "value"
        assert entry.closure_hash.state == "value"
        assert entry.driver.state == "value"
        assert entry.platform_image_manifest_digest == context.configuration.tools[entry.tool].images[0].manifest_digest


def test_identity_mismatch_refusal_lists_path_version_and_hashes_for_each_tool() -> None:
    configuration = _controlled_fake_configuration()
    context = _identity_context(configuration)
    gnat = context.adapter_registry.resolve_adapter(Tool.GNATPROVE, "1.0", "1.0")
    assert isinstance(gnat, FakeToolAdapter)
    gnat.probes = gnat.probes.__class__(solver_version="different-version")

    failures = solver_identity_failures(context)

    mismatch = [failure for failure in failures if failure.code == "cross-tool-solver-identity-mismatch"]
    assert mismatch
    tools = mismatch[0].details["tools"]
    assert set(tools) == {Tool.GNATPROVE.value, Tool.CREUSOT.value}
    assert all(item["path"] and item["version"] and item["executable_hash"] and item["closure_hash"] for item in tools.values())
